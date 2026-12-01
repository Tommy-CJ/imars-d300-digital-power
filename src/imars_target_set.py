"""Invoke the patched D300's guarded original setpoint callback."""

from __future__ import annotations

import argparse
import struct

import hid

from imars_flash import exchange
from imars_pc import find_application
from imars_upgrade_protocol import frame


def main() -> None:
    raise RuntimeError("0x6E 的关闭状态判据尚未验证；已禁用发送")
    parser = argparse.ArgumentParser()
    parser.add_argument("channel", type=int, choices=(1, 2))
    parser.add_argument("kind", choices=("voltage", "current"))
    parser.add_argument("value", type=float)
    arguments = parser.parse_args()
    if arguments.kind == "voltage":
        if not 5 <= arguments.value <= 29:
            raise ValueError("Voltage must be 5..29 V")
        kind = 2
        units = round(arguments.value * 10)
        if abs(units / 10 - arguments.value) > 1e-6:
            raise ValueError("Voltage resolution is 0.1 V")
    else:
        if not 0.1 <= arguments.value <= 16:
            raise ValueError("Current must be 0.1..16 A")
        kind = 3
        units = round(arguments.value * 10)
        if abs(units / 10 - arguments.value) > 1e-6:
            raise ValueError("Current resolution is 0.1 A")
    payload = struct.pack("<BBBBH", 0x6E, arguments.channel - 1, kind, 0, units)
    identity = find_application()
    device = hid.device()
    device.open_path(identity["path"])
    try:
        status = exchange(
            device,
            frame(0x11, 0x20, bytes((0x51, arguments.channel - 1, 0, 0))),
            0x51,
        )
        if len(status) != 44 or status[1] != arguments.channel - 1:
            raise RuntimeError(f"Unexpected channel status: {status.hex(' ')}")
        if struct.unpack_from("<I", status, 12)[0] != 0:
            raise RuntimeError("Stop the channel output before changing its target")
        response = exchange(device, frame(0x11, 0x20, payload))
        print(f"response={response.hex(' ')}")
        if response != b"\x6E":
            raise RuntimeError("Setpoint callback rejected the request")
        targets = exchange(
            device,
            frame(0x11, 0x20, bytes((0x6D, arguments.channel - 1, 0, 0))),
            0x6D,
        )
        if len(targets) != 20 or targets[1] != arguments.channel - 1:
            raise RuntimeError(f"Unexpected target readback: {targets.hex(' ')}")
        saved_voltage, saved_current, running_voltage, running_current = struct.unpack_from(
            "<HHII", targets, 2
        )
        if arguments.kind == "voltage":
            matched = saved_voltage == units and running_voltage == units * 100
        else:
            matched = saved_current == units * 100 and running_current == units * 100
        if not matched:
            raise RuntimeError(f"Setpoint readback mismatch: {targets.hex(' ')}")
        status = exchange(
            device,
            frame(0x11, 0x20, bytes((0x51, arguments.channel - 1, 0, 0))),
            0x51,
        )
        if len(status) != 44 or struct.unpack_from("<I", status, 12)[0] != 0:
            raise RuntimeError(f"Output state changed during setpoint update: {status.hex(' ')}")
        print(f"confirmed {arguments.kind}={arguments.value:.1f} on channel {arguments.channel}")
    finally:
        device.close()


if __name__ == "__main__":
    main()
