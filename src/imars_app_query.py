"""Read-only queries through the running D300 application's HID interface."""

from __future__ import annotations

import argparse

import hid

from imars_flash import exchange
from imars_upgrade_protocol import frame


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", type=lambda value: int(value, 0), choices=(0x20, 0x51, 0x61, 0x66))
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    arguments = parser.parse_args()
    devices = [item for item in hid.enumerate(0x28E9, 0x0189)
               if item.get("product_string") == "G6 Smart Charger"]
    if len(devices) != 1:
        raise RuntimeError(f"Expected one running D300 HID device, found {len(devices)}")
    device = hid.device()
    device.open_path(devices[0]["path"])
    try:
        payload = bytes((arguments.command, arguments.channel, 0, 0))
        reply = exchange(device, frame(0x11, 0x20, payload), arguments.command)
        print(f"command=0x{arguments.command:02X} channel={arguments.channel}")
        print(f"reply={reply.hex(' ')}")
    finally:
        device.close()


if __name__ == "__main__":
    main()
