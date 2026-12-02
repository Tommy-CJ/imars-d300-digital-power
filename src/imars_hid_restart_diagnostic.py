"""Capture D300 bootloader and runtime HID transitions while outputs remain off."""

from __future__ import annotations

import argparse
import json
import struct
import time
from datetime import datetime, timezone
from pathlib import Path

import hid

from imars_enter_bootloader import main as enter_bootloader
from imars_flash import HidTransportError
from imars_power_cli import Session, exclusive_access
from imars_run_app import main as run_app
from imars_runtime_test import request


USB_DIAGNOSTICS = struct.Struct("<BBBBIBBHI7H")


def read_usb_diagnostics(session: Session) -> dict:
    session.connect()
    reply = request(session.device, b"\x77\x00\x00\x00")
    if len(reply) != USB_DIAGNOSTICS.size or reply[:2] != b"\x77\x01":
        raise RuntimeError(f"Unsupported D300 USB diagnostics reply: {reply.hex(' ')}")
    (_, version, forced_usb, task_created, device_state, sof_events, recovery_flags,
     interrupt_snapshot, esof_streak, control, interrupt_status, frame_register,
     address, endpoint0, endpoint1, endpoint2) = USB_DIAGNOSTICS.unpack(reply)
    return {"version": version, "forced_usb": bool(forced_usb), "task_created": bool(task_created),
            "device_state": device_state, "sof_events_mod256": sof_events,
            "esof_self_reset_bypassed": bool(recovery_flags & 1),
            "interrupt_snapshot": interrupt_snapshot, "esof_streak": esof_streak,
            "control": control, "interrupt_status": interrupt_status,
            "frame_number": frame_register & 0x7FF, "frame_register": frame_register,
            "address_register": address, "endpoint_registers": [endpoint0, endpoint1, endpoint2]}


def capture(count: int, output: Path, *, wait_ready: bool = False, firmware_diagnostics: bool = False) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream, exclusive_access():
        started_at = time.monotonic()

        def event(cycle: int, stage: str, **fields) -> None:
            row = {"cycle": cycle, "stage": stage,
                   "time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                   "elapsed_s": round(time.monotonic() - started_at, 4), **fields}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()

        def verify_outputs_off(session: Session) -> dict:
            status = session.status()
            if any(channel["voltage_present"] for channel in status["channels"]):
                raise RuntimeError("D300 output voltage detected")
            return status

        def capture_firmware(cycle: int, session: Session) -> None:
            if firmware_diagnostics:
                event(cycle, "firmware_usb", **read_usb_diagnostics(session))

        stage = "initial_status"
        cycle = 0
        try:
            with Session() as session:
                event(cycle, stage, status=verify_outputs_off(session))
                capture_firmware(cycle, session)
            for cycle in range(1, count + 1):
                stage = "enter_bootloader"
                event(cycle, stage)
                enter_bootloader()
                stage = "run_app"
                event(cycle, stage)
                run_app()
                stage = "runtime_enumerated"
                event(cycle, stage)
                session = Session()
                try:
                    if wait_ready:
                        stage = "runtime_readiness"
                        session.wait_low(after_reboot=True)
                        event(cycle, stage)
                    stage = "first_status"
                    event(cycle, stage, status=verify_outputs_off(session))
                    stage = "firmware_usb"
                    capture_firmware(cycle, session)
                    for _ in range(3):
                        time.sleep(0.25)
                        stage = "followup_status"
                        event(cycle, stage, status=verify_outputs_off(session))
                finally:
                    session.close()
                print(f"{cycle}/{count} runtime HID checks passed", flush=True)
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            event(cycle, "failure", failed_stage=stage, error=str(error),
                  code=error.code if isinstance(error, HidTransportError) else None)
            print(f"Cycle {cycle}, {stage}: {error}", flush=True)
            session = Session()
            try:
                session.wait_low(after_reboot=True)
                event(cycle, "recovered", status=verify_outputs_off(session))
                capture_firmware(cycle, session)
            except (OSError, RuntimeError, TimeoutError, ValueError) as recovery_error:
                event(cycle, "recovery_failed", error=str(recovery_error))
            finally:
                session.close()
            interfaces = hid.enumerate(0x28E9, 0x0189)
            event(cycle, "usb_snapshot", products=[item.get("product_string") for item in interfaces])
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--wait-ready", action="store_true")
    parser.add_argument("--firmware-diagnostics", action="store_true")
    arguments = parser.parse_args()
    if not 1 <= arguments.count <= 100:
        parser.error("--count must be between 1 and 100")
    raise SystemExit(capture(arguments.count, arguments.output, wait_ready=arguments.wait_ready,
                             firmware_diagnostics=arguments.firmware_diagnostics))
