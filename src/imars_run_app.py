"""Send the bootloader's observed run-application command."""

from __future__ import annotations

import time

import hid

from imars_flash import exchange
from imars_upgrade_protocol import frame


def main() -> None:
    bootloaders = [item for item in hid.enumerate(0x28E9, 0x0189)
                   if item.get("product_string") == "Grepow Smart Charger"]
    if len(bootloaders) != 1:
        raise RuntimeError(f"Expected one bootloader HID, found {len(bootloaders)}")
    device = hid.device()
    device.open_path(bootloaders[0]["path"])
    try:
        reply = exchange(device, frame(0x11, 0x20, b"\x21"), 0x21)
        print(f"run application reply: {reply.hex(' ')}")
    finally:
        device.close()
    for _ in range(50):
        applications = [item for item in hid.enumerate(0x28E9, 0x0189)
                        if item.get("product_string") == "G6 Smart Charger"]
        if len(applications) == 1:
            print("application HID enumerated")
            return
        time.sleep(0.1)
    raise TimeoutError("Application HID did not enumerate")


if __name__ == "__main__":
    main()
