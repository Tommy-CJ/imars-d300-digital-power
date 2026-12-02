"""Small Windows console for the D300's verified application HID commands."""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

import hid

from imars_flash import HidTransportError, exchange
from imars_upgrade_protocol import frame


def find_application() -> dict:
    try:
        interfaces = hid.enumerate(0x28E9, 0x0189)
    except OSError as error:
        raise HidTransportError("hid_enumeration_failed", f"D300 HID enumeration failed: {error}") from error
    if not interfaces:
        raise HidTransportError("hid_not_present", "Windows did not expose a D300 HID interface (28E9:0189)")
    products = [item.get("product_string") for item in interfaces]
    matches = [item for item in interfaces if item.get("product_string") == "G6 Smart Charger"]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise HidTransportError("hid_ambiguous", f"Found {len(matches)} D300 application interfaces",
                                retryable=False)
    if "Grepow Smart Charger" in products and all(products):
        raise HidTransportError("hid_bootloader", "D300 is in its USB bootloader")
    if not all(products):
        raise HidTransportError("hid_descriptor_unavailable", "D300 HID interface has an unreadable product string")
    raise HidTransportError("hid_wrong_product", f"No D300 application interface among {products!r}",
                            retryable=False)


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
