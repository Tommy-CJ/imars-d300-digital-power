"""Query the D300 bootloader with the command observed in the original capture."""

from __future__ import annotations

import hid

from imars_upgrade_protocol import decode, frame, split_reports


def main() -> None:
    matches = hid.enumerate(0x28E9, 0x0189)
    if len(matches) != 1:
        raise RuntimeError(f"Expected one D300 bootloader HID device, found {len(matches)}")
    device = hid.device()
    device.open_path(matches[0]["path"])
    try:
        for report in split_reports(frame(0x11, 0x20, b"\x20")):
            written = device.write(b"\x00" + report)
            if written != 65:
                raise RuntimeError(f"Short HID write: {written}")
        response = bytearray(device.read(64, 3000))
        if not response:
            raise TimeoutError("No bootloader response")
        if not response.startswith(b"\xA5" * 5):
            raise RuntimeError(f"Unexpected first report: {response[:16].hex(' ')}")
        expected = 10 + response[7]
        while len(response) < expected:
            additional = device.read(64, 3000)
            if not additional:
                raise TimeoutError("Incomplete bootloader response")
            response.extend(additional)
        message_type, route, payload = decode(response)
        print(f"HID: {matches[0]['product_string']}")
        print(f"response_type=0x{message_type:02X} route=0x{route:02X}")
        print(f"payload={payload.hex(' ')}")
        if message_type != 0x20 or route != 0x11 or payload[:1] != b"\x20":
            raise RuntimeError("Unexpected bootloader identity response")
    finally:
        device.close()


if __name__ == "__main__":
    main()
