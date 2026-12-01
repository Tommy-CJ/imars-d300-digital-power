"""Watch one D300 channel and exercise the verified digital-power callbacks."""

from __future__ import annotations

import argparse
import struct
import time

import hid

from imars_flash import exchange
from imars_pc import find_application
from imars_upgrade_protocol import frame


def request(device: hid.device, command: int, channel: int, extra: bytes = b"\x00\x00") -> bytes:
    return exchange(device, frame(0x11, 0x20, bytes((command, channel)) + extra))


def output_state(device: hid.device, channel: int) -> tuple[int, bytes]:
    response = request(device, 0x51, channel)
    if len(response) != 44 or response[:2] != bytes((0x51, channel)):
        raise RuntimeError(f"Unexpected status reply: {response.hex(' ')}")
    return struct.unpack_from("<I", response, 12)[0], response


def targets(device: hid.device, channel: int) -> bytes:
    response = request(device, 0x6D, channel)
    if len(response) != 20 or response[:2] != bytes((0x6D, channel)):
        raise RuntimeError(f"Unexpected target reply: {response.hex(' ')}")
    return response


def set_target(device: hid.device, channel: int, kind: int, units: int) -> None:
    raise RuntimeError("0x6E 的关闭状态判据尚未验证；已禁用发送")
    state, _ = output_state(device, channel)
    if state != 0:
        raise RuntimeError(f"Output became active before target update: {state}")
    payload = struct.pack("<BBBBH", 0x6E, channel, kind, 0, units)
    response = exchange(device, frame(0x11, 0x20, payload))
    if response != b"\x6E":
        raise RuntimeError(f"Setpoint rejected: {response.hex(' ')}")
    actual = targets(device, channel)
    saved_voltage, saved_current, running_voltage, running_current = struct.unpack_from(
        "<HHII", actual, 2
    )
    if kind == 2:
        matched = saved_voltage == units and running_voltage == units * 100
    else:
        matched = saved_current == units * 100 and running_current == units * 100
    if not matched or output_state(device, channel)[0] != 0:
        raise RuntimeError(f"Setpoint verification failed: {actual.hex(' ')}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", type=int, choices=(1, 2), default=1)
    parser.add_argument("--timeout", type=float, default=600)
    arguments = parser.parse_args()
    channel = arguments.channel - 1
    deadline = time.monotonic() + arguments.timeout
    stage = "voltage"
    last_state = None
    device = None
    print("monitor ready: waiting for D300 connection and voltage numeric editor", flush=True)
    try:
        while time.monotonic() < deadline:
            if device is None:
                try:
                    identity = find_application()
                    device = hid.device()
                    device.open_path(identity["path"])
                    print("D300 connected", flush=True)
                except (OSError, RuntimeError):
                    device = None
                    time.sleep(0.5)
                    continue
            try:
                state, raw = output_state(device, channel)
                current = targets(device, channel)
            except (OSError, TimeoutError, RuntimeError):
                device.close()
                device = None
                last_state = None
                print("D300 disconnected; waiting for reconnection", flush=True)
                time.sleep(0.5)
                continue
            ui_item = current[14]
            selected_channel = current[15]
            operation = struct.unpack_from("<I", current, 16)[0]
            if state != last_state:
                print(f"output state={state} status={raw.hex(' ')}", flush=True)
                last_state = state
            ready = selected_channel == channel and operation == 0x01000105
            if stage == "voltage" and ready and state == 0 and ui_item == 2:
                set_target(device, channel, 2, 239)
                set_target(device, channel, 2, 240)
                print("voltage 24.0 -> 23.9 -> 24.0 V confirmed; waiting for current editor", flush=True)
                stage = "current"
            elif stage == "current" and ready and state == 0 and ui_item == 3:
                set_target(device, channel, 3, 11)
                set_target(device, channel, 3, 10)
                print("current 1.0 -> 1.1 -> 1.0 A confirmed; waiting for output start", flush=True)
                stage = "start"
            elif stage == "start" and state != 0:
                print(f"output started; original status={state}; waiting for stop", flush=True)
                stage = "stop"
            elif stage == "stop" and state == 0:
                print("output stopped; full monitor sequence complete", flush=True)
                return
            time.sleep(0.2)
    finally:
        if device is not None:
            device.close()
    raise TimeoutError(f"Monitor timed out at stage {stage}")


if __name__ == "__main__":
    main()
