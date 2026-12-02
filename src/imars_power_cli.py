"""JSON command line interface for the D300 digital power firmware."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import io
import json
import math
import struct
import sys
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import hid

from imars_enter_bootloader import main as enter_bootloader
from imars_flash import HidTransportError
from imars_pc import find_application
from imars_power_command import HOME_OPERATION, POWER_OPERATION, enter_power, set_output, ui_state
from imars_run_app import main as run_app
from imars_runtime_test import readback, request


@dataclass(frozen=True)
class ProgramStep:
    voltage: int
    current: int
    seconds: float


def parse_units(raw: str, minimum: int, maximum: int, label: str) -> int:
    try:
        value = Decimal(raw) * 10
    except InvalidOperation as error:
        raise ValueError(f"{label} must be a decimal number") from error
    if not value.is_finite() or value != value.to_integral_value():
        raise ValueError(f"{label} must be a multiple of 0.1")
    if not minimum <= value <= maximum:
        raise ValueError(f"{label} is outside the supported range")
    return int(value)


def load_program(path: Path, repeat: int) -> list[ProgramStep]:
    if not 1 <= repeat <= 100:
        raise ValueError("--repeat must be between 1 and 100")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise ValueError("Program must contain a steps array")
    if not 1 <= len(data["steps"]) <= 1000:
        raise ValueError("Program must contain 1 to 1000 steps")
    steps = []
    for index, item in enumerate(data["steps"], start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Step {index} must be an object")
        try:
            voltage = parse_units(str(item["voltage"]), 50, 290, f"step {index} voltage")
            current = parse_units(str(item["current"]), 1, 160, f"step {index} current")
            seconds = Decimal(str(item["seconds"]))
        except (KeyError, InvalidOperation) as error:
            raise ValueError(f"Step {index} lacks a valid voltage, current or seconds") from error
        if not seconds.is_finite() or not Decimal("0.5") <= seconds <= 3600:
            raise ValueError(f"Step {index} seconds must be between 0.5 and 3600")
        steps.append(ProgramStep(voltage, current, float(seconds)))
    if sum(step.seconds for step in steps) * repeat > 3600:
        raise ValueError("Total program duration must not exceed 3600 seconds")
    return steps


@contextlib.contextmanager
def exclusive_access():
    if sys.platform != "win32":
        raise RuntimeError("D300 USB CLI is supported on Windows only")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.CreateMutexW(None, False, "Local\\iMars_D300_Power_App")
    if not handle:
        raise OSError("Cannot create D300 USB lock")
    try:
        if ctypes.get_last_error() == 183:
            raise RuntimeError("Another D300 power app or CLI process is running")
        yield
    finally:
        kernel.CloseHandle(handle)


class Session:
    def __init__(self) -> None:
        self.device: hid.device | None = None
        self.start_command_sent = False

    def __enter__(self) -> Session:
        self.connect()
        return self

    def __exit__(self, _type, _value, _traceback) -> None:
        self.close()

    def connect(self) -> None:
        if self.device is not None:
            return
        path = find_application()["path"]
        device = hid.device()
        try:
            device.open_path(path)
        except OSError as error:
            device.close()
            raise HidTransportError("hid_open_failed", f"Unable to open the D300 HID interface: {error}") from error
        self.device = device

    def close(self) -> None:
        if self.device is not None:
            self.device.close()
            self.device = None

    def read(self, channel: int) -> tuple[int, ...]:
        self.connect()
        return readback(self.device, channel)

    def status(self) -> dict:
        self.connect()
        ui, _, _, _, selected = ui_state(self.device)
        channels = []
        for channel in (0, 1):
            measured_current, target_voltage, target_current, runtime_voltage, runtime_current, operation, measured_voltage = self.read(channel)
            channels.append({
                "channel": channel + 1,
                "measured_voltage_V": measured_voltage / 1000,
                "measured_current_A": measured_current / 1000,
                "target_voltage_V": target_voltage / 10,
                "current_limit_A": target_current / 1000,
                "runtime_voltage_V": runtime_voltage / 1000,
                "runtime_current_A": runtime_current / 1000,
                "operation_word": f"0x{operation:08X}",
                "voltage_present": measured_voltage >= 1500,
            })
        return {"ui": ui.hex(" "), "selected_channel": selected + 1, "channels": channels}

    def wait_low(self, timeout: float = 8) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if all(self.read(channel)[-1] < 1500 for channel in (0, 1)):
                return
            time.sleep(0.1)
        raise TimeoutError("Both channel voltages did not fall below 1.5 V")

    def enter(self, channel: int) -> None:
        self.connect()
        _, _, _, _, selected = ui_state(self.device)
        operations = [self.read(index)[5] for index in (0, 1)]
        if selected == channel and operations[channel] == POWER_OPERATION:
            return
        if operations != [HOME_OPERATION, HOME_OPERATION]:
            self.wait_low()
            self.close()
            enter_bootloader()
            run_app()
            self.connect()
            self.wait_low()
        enter_power(self.device, channel)

    def set_target(self, channel: int, voltage: int | None, current: int | None) -> None:
        if voltage is None and current is None:
            raise ValueError("Provide --voltage or --current")
        self.enter(channel)
        if self.read(channel)[5] != POWER_OPERATION:
            raise RuntimeError("Digital power mode is not ready")
        for kind, value in ((1, voltage), (2, current)):
            if value is None:
                continue
            data = self.read(channel)
            actual = data[3] if kind == 1 else data[2]
            if actual == value * 100:
                continue
            answer = request(self.device, struct.pack("<BBBBH", 0x70, channel, kind, 0, value))
            if answer != b"\x70":
                raise RuntimeError(f"Target command rejected: {answer.hex(' ')}")
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                data = self.read(channel)
                actual = data[3] if kind == 1 else data[2]
                if actual == value * 100:
                    break
                time.sleep(0.05)
            else:
                raise TimeoutError("Target readback did not match the requested value")

    def start(self, channel: int, voltage: int, current: int) -> None:
        self.start_command_sent = False
        self.enter(channel)
        if self.read(channel)[-1] >= 1500:
            raise RuntimeError("Voltage is already present; start was not repeated")
        set_output(self.device, channel, True, voltage_units=voltage,
                   current_units=current, wait=False)
        self.start_command_sent = True
        deadline = time.monotonic() + 12
        threshold = max(4500, voltage * 100 - 1000)
        while time.monotonic() < deadline:
            state = self.read(channel)
            if state[-1] >= threshold:
                if state[4] != current * 100:
                    raise RuntimeError(
                        f"Runtime current limit is {state[4] / 1000:g} A, expected {current / 10:g} A"
                    )
                return
            time.sleep(0.1)
        raise TimeoutError("Start was accepted, but output voltage was not confirmed")

    def stop(self, channel: int) -> None:
        data = self.read(channel)
        if data[5] == HOME_OPERATION and data[-1] < 1500:
            return
        set_output(self.device, channel, False, wait=False)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if self.read(channel)[-1] < 1500:
                return
            time.sleep(0.1)
        raise TimeoutError("Stop was accepted, but low voltage was not confirmed")

    def program(self, channel: int, steps: list[ProgramStep], repeat: int) -> None:
        self.start(channel, steps[0].voltage, steps[0].current)
        for cycle in range(repeat):
            for index, step in enumerate(steps):
                if cycle or index:
                    self.set_target(channel, step.voltage, step.current)
                deadline = time.monotonic() + step.seconds
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    time.sleep(min(0.2, remaining))


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="D300 digital power JSON CLI")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="read both channels")
    for name in ("enter", "set", "start", "stop", "cycle", "program"):
        command = commands.add_parser(name)
        command.add_argument("--channel", type=int, choices=(1, 2), required=True)
        if name in ("set", "start", "cycle"):
            command.add_argument("--voltage", help="volts, 5.0 to 29.0 in 0.1 steps")
            command.add_argument("--current", help="amps, 0.1 to 16.0 in 0.1 steps")
        if name == "cycle":
            command.add_argument("--seconds", type=float, required=True)
        if name == "program":
            command.add_argument("--file", type=Path, required=True)
            command.add_argument("--repeat", type=int, default=1)
    return parser


def run(arguments: argparse.Namespace) -> dict:
    channel = getattr(arguments, "channel", 1) - 1
    voltage = (parse_units(arguments.voltage, 50, 290, "voltage")
               if getattr(arguments, "voltage", None) is not None else None)
    current = (parse_units(arguments.current, 1, 160, "current")
               if getattr(arguments, "current", None) is not None else None)
    if arguments.command in ("start", "cycle") and (voltage is None or current is None):
        raise ValueError("start and cycle require both --voltage and --current")
    if arguments.command == "cycle" and (not math.isfinite(arguments.seconds)
                                          or not 0 <= arguments.seconds <= 3600):
        raise ValueError("--seconds must be between 0 and 3600")
    steps = (load_program(arguments.file, arguments.repeat)
             if arguments.command == "program" else None)
    with exclusive_access():
        if arguments.command == "status":
            try:
                with Session() as session:
                    return {"ok": True, "command": "status", "status": session.status()}
            except HidTransportError as error:
                if not error.retryable:
                    raise
            time.sleep(0.2)
            with Session() as session:
                return {"ok": True, "command": "status", "status": session.status()}
        with Session() as session:
            if arguments.command == "enter":
                session.enter(channel)
            elif arguments.command == "set":
                session.set_target(channel, voltage, current)
            elif arguments.command == "start":
                try:
                    session.start(channel, voltage, current)
                except BaseException:
                    if session.start_command_sent:
                        session.stop(channel)
                    raise
            elif arguments.command == "stop":
                session.stop(channel)
            elif arguments.command == "cycle":
                try:
                    session.start(channel, voltage, current)
                    time.sleep(arguments.seconds)
                finally:
                    if session.start_command_sent:
                        session.stop(channel)
            elif arguments.command == "program":
                try:
                    session.program(channel, steps, arguments.repeat)
                finally:
                    if session.start_command_sent:
                        session.stop(channel)
            return {"ok": True, "command": arguments.command, "status": session.status()}


def main() -> int:
    arguments = make_parser().parse_args()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            result = run(arguments)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, RuntimeError, TimeoutError, ValueError, KeyboardInterrupt,
            json.JSONDecodeError) as error:
        failure = {"ok": False, "command": arguments.command, "error": str(error) or "Interrupted",
                   "output_may_still_be_on": True}
        if isinstance(error, HidTransportError):
            failure["error_code"] = error.code
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
