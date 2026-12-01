"""Exercise the patched D300's UI event command over its application HID."""

from __future__ import annotations

import argparse

import hid

from imars_flash import exchange
from imars_upgrade_protocol import frame


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", type=lambda value: int(value, 0), default=0)
    parser.add_argument("--state", type=int, choices=(0, 1), default=0)
    arguments = parser.parse_args()
    applications = [item for item in hid.enumerate(0x28E9, 0x0189)
                    if item.get("product_string") == "G6 Smart Charger"]
    if len(applications) != 1:
        raise RuntimeError(f"Expected one application HID, found {len(applications)}")
    device = hid.device()
    device.open_path(applications[0]["path"])
    try:
        payload = bytes((0x6C, arguments.key, arguments.state, 0))
        response = exchange(device, frame(0x11, 0x20, payload))
        print(f"key={arguments.key:#04x} state={arguments.state} response={response.hex(' ')}")
        expected = b"\xEC" if arguments.key == 0 else b"\x6C"
        if response != expected:
            raise RuntimeError(f"Unexpected virtual-key response: {response.hex(' ')}")
    finally:
        device.close()


if __name__ == "__main__":
    main()
