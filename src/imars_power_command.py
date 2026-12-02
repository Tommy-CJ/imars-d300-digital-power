"""Command line control for the D300 digital power candidate firmware."""

from __future__ import annotations

import argparse
import struct
import time
from collections.abc import Callable

import hid

from imars_pc import find_application
from imars_runtime_test import readback, request


POWER_OPERATION = 0x01000105
HOME_OPERATION = 0x00000100


def ui_state(device: hid.device) -> tuple[bytes, int, int, int, int]:
    response = request(device, b"\x75\x00\x00\x00")
    if len(response) != 24 or response[0] != 0x75:
        raise RuntimeError(f"UI state command unavailable: {response.hex(' ')}")
    return (
        response[1:13],
        struct.unpack_from("<I", response, 13)[0],
        struct.unpack_from("<I", response, 17)[0],
        response[21],
        response[23],
    )


def show_status(device: hid.device) -> None:
    ui, object1, object2, mode1, selected = ui_state(device)
    print(
        f"ui={ui.hex(' ')} selected_channel={selected + 1} "
        f"objects=0x{object1:08X},0x{object2:08X} config0={mode1}"
    )
    for channel in (0, 1):
        measured_current, saved_voltage, saved_current, voltage, current, operation, measured = readback(device, channel)
        print(
            f"channel={channel + 1} operation=0x{operation:08X} "
            f"measured={measured / 1000:.3f}V/{measured_current / 1000:.3f}A "
            f"target={saved_voltage / 10:.1f}V/{saved_current / 1000:.1f}A "
            f"runtime={voltage / 1000:.3f}V/{current / 1000:.3f}A"
        )


def enter_power(device: hid.device, channel: int) -> None:
    ui, object1, object2, _, selected = ui_state(device)
    operation = readback(device, channel)[5]
    if selected == channel and operation == POWER_OPERATION:
        print(f"channel={channel + 1} digital power mode already prepared")
        return
    operations = [readback(device, index)[5] for index in (0, 1)]
    if operations != [HOME_OPERATION, HOME_OPERATION]:
        raise RuntimeError(f"Both channels must be on home page: {[hex(value) for value in operations]}")
    if (object1, object2)[channel] == 0:
        raise RuntimeError("Selected channel has no menu object")
    if any(readback(device, index)[-1] >= 1500 for index in (0, 1)):
        raise RuntimeError("Measured voltage has not fallen below 1.5 V on both channels")
    response = request(device, bytes((0x74, channel, 0, 0)))
    if response != b"\x74":
        raise RuntimeError(f"Enter command rejected: {response.hex(' ')}")
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        ui, _, _, _, selected = ui_state(device)
        operation = readback(device, channel)[5]
        if ui[:2] == b"\x19\x02" and selected == channel and operation == POWER_OPERATION:
            print(f"channel={channel + 1} digital power page confirmed")
            return
        time.sleep(0.1)
    raise RuntimeError(f"Enter not confirmed: ui={ui[:2].hex(' ')} selected={selected + 1} operation=0x{operation:08X}")


def set_output(
    device: hid.device,
    channel: int,
    enabled: bool,
    *,
    voltage_units: int | None = None,
    current_units: int | None = None,
    wait: bool = True,
    before_start: Callable[[], None] | None = None,
) -> None:
    if enabled:
        enter_power(device, channel)
        if readback(device, channel)[-1] >= 1500:
            raise RuntimeError("Measured voltage is already high; refusing duplicate start")
        _, saved_voltage, saved_current, voltage, _, _, _ = readback(device, channel)
        if current_units is None and saved_current % 100:
            raise RuntimeError("Saved current target is not on a 0.1 A step")
        voltage_units = saved_voltage if voltage_units is None else voltage_units
        current_units = saved_current // 100 if current_units is None else current_units
        if not 50 <= voltage_units <= 290 or not 1 <= current_units <= 160:
            raise RuntimeError("Digital power targets are outside the permitted range")
        for kind, units in ((1, voltage_units), (2, current_units)):
            if kind == 1 and voltage == units * 100:
                continue
            response = request(device, struct.pack("<BBBBH", 0x70, channel, kind, 0, units))
            if response != b"\x70":
                raise RuntimeError(f"Target initialization rejected: {response.hex(' ')}")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            targets = readback(device, channel)
            if targets[3] == voltage_units * 100 and targets[2] == current_units * 100:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Startup voltage or saved current limit did not initialize")
    elif readback(device, channel)[5] not in (POWER_OPERATION, 0x01000106):
        raise RuntimeError("Channel is not in digital power mode")
    command = 0x72 if enabled else 0x73
    if enabled and before_start is not None:
        before_start()
    response = request(device, bytes((command, channel, 0, 0)))
    if response != bytes((command,)):
        raise RuntimeError(f"Output command rejected: {response.hex(' ')}")
    if not wait:
        print(f"channel={channel + 1} {'start' if enabled else 'stop'} queued")
        return
    deadline = time.monotonic() + (5 if enabled else 8)
    while time.monotonic() < deadline:
        measured = readback(device, channel)[-1]
        if (enabled and measured >= 5000) or (not enabled and measured < 1500):
            print(f"channel={channel + 1} {'started' if enabled else 'stopped'} measured={measured / 1000:.3f}V")
            return
        time.sleep(0.1)
    raise RuntimeError(f"Output {'start' if enabled else 'stop'} not confirmed; measured={measured / 1000:.3f}V")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "enter", "start", "stop", "cycle"))
    parser.add_argument("--channel", type=int, choices=(1, 2), default=1)
    parser.add_argument("--hold-seconds", type=float, default=2)
    arguments = parser.parse_args()
    device = hid.device()
    device.open_path(find_application()["path"])
    try:
        channel = arguments.channel - 1
        if arguments.action == "status":
            show_status(device)
        elif arguments.action == "enter":
            enter_power(device, channel)
        elif arguments.action == "start":
            set_output(device, channel, True)
        elif arguments.action == "stop":
            set_output(device, channel, False)
        else:
            if not 0 <= arguments.hold_seconds <= 30:
                raise ValueError("Hold time must be between 0 and 30 seconds")
            try:
                set_output(device, channel, True)
                time.sleep(arguments.hold_seconds)
            finally:
                set_output(device, channel, False)
    finally:
        device.close()


if __name__ == "__main__":
    main()
