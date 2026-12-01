"""Request the application's existing firmware-upgrade reboot command."""

from __future__ import annotations

import time

import hid

from imars_flash import exchange
from imars_upgrade_protocol import frame


def main() -> None:
    applications = [item for item in hid.enumerate(0x28E9, 0x0189)
                    if item.get("product_string") == "G6 Smart Charger"]
    if len(applications) != 1:
        raise RuntimeError(f"Expected one running application HID, found {len(applications)}")
    device = hid.device()
    device.open_path(applications[0]["path"])
    try:
        reply = exchange(device, frame(0x11, 0x20, b"\x22"), 0x22)
        print(f"upgrade reboot acknowledged: {reply.hex(' ')}")
    finally:
        device.close()
    for _ in range(50):
        bootloaders = [item for item in hid.enumerate(0x28E9, 0x0189)
                       if item.get("product_string") == "Grepow Smart Charger"]
        if len(bootloaders) == 1:
            print("bootloader enumerated")
            return
        time.sleep(0.1)
    raise TimeoutError("Bootloader did not enumerate after upgrade reboot")


if __name__ == "__main__":
    main()
