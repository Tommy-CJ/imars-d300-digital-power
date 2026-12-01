"""Exercise small D300 setpoint changes with both outputs off."""

from __future__ import annotations

import argparse
import struct
import time

import hid

from imars_pc import find_application
from imars_runtime_test import readback, request


def set_stopped_target(device: hid.device, channel: int, kind: int, units: int) -> None:
    raise RuntimeError("0x74 的关闭状态判据尚未验证；已禁用发送")
    state, *_ = readback(device, channel)
    if state != 0:
        raise RuntimeError(f"Output is active: state={state}")
    answer = request(device, struct.pack("<BBBBH", 0x74, channel, kind, 0, units))
    if answer != b"\x74":
        raise RuntimeError(f"Stopped command rejected: {answer.hex(' ')}")
    expected = units * 100
    for _ in range(20):
        time.sleep(0.05)
        state, saved_voltage, saved_current, voltage, current, _, _ = readback(device, channel)
        if state != 0:
            raise RuntimeError(f"Output started during update: state={state}")
        saved = saved_voltage * 100 if kind == 1 else saved_current
        running = voltage if kind == 1 else current
        if saved == running == expected:
            print(f"channel={channel + 1} kind={kind} set={units / 10:.1f}", flush=True)
            return
    raise RuntimeError(f"Stopped target not applied: expected={expected}, saved={saved}, running={running}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", type=int, choices=(1, 2), default=1)
    arguments = parser.parse_args()
    channel = arguments.channel - 1
    device = hid.device()
    device.open_path(find_application()["path"])
    try:
        other_channel = 1 - channel
        other_baseline = readback(device, other_channel)
        if other_baseline[0] != 0:
            raise RuntimeError("The other channel output must also be off")
        state, saved_voltage, saved_current, _, _, operation, _ = readback(device, channel)
        if state != 0 or operation != 0x01000105 or saved_current % 100:
            raise RuntimeError("Select digital power mode with the output off before testing")
        voltage_units = saved_voltage
        current_units = saved_current // 100
        voltage_trial = voltage_units - 1 if voltage_units > 50 else voltage_units + 1
        current_trial = current_units + 1 if current_units < 160 else current_units - 1
        try:
            set_stopped_target(device, channel, 1, voltage_trial)
        finally:
            state, saved_voltage, *_ = readback(device, channel)
            if state == 0 and saved_voltage != voltage_units:
                set_stopped_target(device, channel, 1, voltage_units)
        try:
            set_stopped_target(device, channel, 2, current_trial)
        finally:
            state, _, saved_current, *_ = readback(device, channel)
            if state == 0 and saved_current != current_units * 100:
                set_stopped_target(device, channel, 2, current_units)
        other_final = readback(device, other_channel)
        if other_final[:5] != other_baseline[:5]:
            raise RuntimeError("The other channel changed during the test")
        print("Stopped voltage and current round trips passed", flush=True)
    finally:
        device.close()


if __name__ == "__main__":
    main()
