"""Exercise small D300 setpoint changes while digital power is running unloaded."""

from __future__ import annotations

import argparse
import struct
import time

import hid

from imars_flash import exchange
from imars_pc import find_application
from imars_upgrade_protocol import frame


def request(device: hid.device, payload: bytes) -> bytes:
    return exchange(device, frame(0x11, 0x20, payload))


def readback(device: hid.device, channel: int) -> tuple[int, int, int, int, int, int, int]:
    status = request(device, bytes((0x51, channel, 0, 0)))
    targets = request(device, bytes((0x6D, channel, 0, 0)))
    if status[:2] != bytes((0x51, channel)) or len(status) != 44:
        raise RuntimeError(f"Unexpected status: {status.hex(' ')}")
    if targets[:2] != bytes((0x6D, channel)) or len(targets) != 20:
        raise RuntimeError(f"Unexpected targets: {targets.hex(' ')}")
    return (
        struct.unpack_from("<I", status, 12)[0],
        struct.unpack_from("<H", targets, 2)[0],
        struct.unpack_from("<H", targets, 4)[0],
        *struct.unpack_from("<II", targets, 6),
        struct.unpack_from("<I", targets, 16)[0],
        struct.unpack_from("<I", status, 4)[0],
    )


def set_running_target(device: hid.device, channel: int, kind: int, units: int) -> None:
    packet = struct.pack("<BBBBH", 0x70, channel, kind, 0, units)
    answer = request(device, packet)
    if answer != b"\x70":
        raise RuntimeError(f"Runtime command rejected: {answer.hex(' ')}")
    expected = units * 100
    for _ in range(20):
        time.sleep(0.05)
        measured_current, saved_voltage, saved_current, voltage, current, operation, measured = readback(device, channel)
        actual = voltage if kind == 1 else saved_current
        if measured < 5000:
            raise RuntimeError(f"Measured voltage fell below 5 V during update: {measured} mV")
        if actual == expected:
            print(
                f"kind={kind} set={units / 10:.1f} "
                f"measured={measured / 1000:.3f} V / {measured_current / 1000:.3f} A "
                f"operation=0x{operation:08X}",
                flush=True,
            )
            return
    raise RuntimeError(f"Runtime target not applied: expected={expected}, actual={actual}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", type=int, choices=(1, 2), default=1)
    parser.add_argument("--timeout", type=float, default=600)
    arguments = parser.parse_args()
    channel = arguments.channel - 1
    device = hid.device()
    device.open_path(find_application()["path"])
    try:
        deadline = time.monotonic() + arguments.timeout
        while time.monotonic() < deadline:
            measured_current, saved_voltage, saved_current, voltage, current, operation, measured = readback(device, channel)
            if measured >= 5000 and operation == 0x01000105:
                break
            time.sleep(0.2)
        else:
            raise TimeoutError("Digital power did not start before timeout")
        if voltage % 100 or current % 100:
            raise RuntimeError(f"Unexpected target resolution: {voltage} mV, {current} mA")
        voltage_units, current_units = voltage // 100, current // 100
        voltage_trial = voltage_units - 1 if voltage_units > 50 else voltage_units + 1
        current_trial = current_units + 1 if current_units < 160 else current_units - 1
        print(
            f"baseline={voltage / 1000:.1f} V, {current / 1000:.1f} A; "
            f"measured={measured / 1000:.3f} V / {measured_current / 1000:.3f} A",
            flush=True,
        )
        try:
            set_running_target(device, channel, 1, voltage_trial)
        finally:
            if readback(device, channel)[-1] >= 5000:
                set_running_target(device, channel, 1, voltage_units)
        try:
            set_running_target(device, channel, 2, current_trial)
        finally:
            if readback(device, channel)[-1] >= 5000:
                set_running_target(device, channel, 2, current_units)
        print("Runtime voltage and current round trips passed", flush=True)
    finally:
        device.close()


if __name__ == "__main__":
    main()
