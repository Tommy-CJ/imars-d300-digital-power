"""Small Windows console for the D300's verified application HID commands."""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

import hid

from imars_flash import exchange
from imars_upgrade_protocol import frame


def find_application() -> dict:
    matches = [item for item in hid.enumerate(0x28E9, 0x0189)
               if item.get("product_string") == "G6 Smart Charger"]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one running D300 application, found {len(matches)}")
    return matches[0]


def request(device: hid.device, command: int, channel: int) -> bytes:
    return exchange(device, frame(0x11, 0x20, bytes((command, channel, 0, 0))), command)


def main() -> None:
    parser = argparse.ArgumentParser(description="D300 verified USB status console")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    identity = find_application()
    device = hid.device()
    device.open_path(identity["path"])
    try:
        channels = []
        for channel in (0, 1):
            information = request(device, 0x51, channel)
            status = request(device, 0x66, channel)
            if len(information) != 44 or len(status) != 12:
                raise RuntimeError("Unexpected application status response length")
            channels.append(
                {
                    "channel": channel + 1,
                    "status_flags": status[1],
                    "status_words": list(struct.unpack_from("<II", status, 4)),
                    "information_words": list(struct.unpack_from("<II", information, 4)),
                    "information_raw": information.hex(),
                }
            )
        result = {
            "product": identity.get("product_string"),
            "serial": identity.get("serial_number"),
            "channels": channels,
        }
        output = json.dumps(result, ensure_ascii=False, indent=2)
        print(output)
        if arguments.output:
            arguments.output.write_text(output + "\n", encoding="utf-8")
    finally:
        device.close()


if __name__ == "__main__":
    main()
