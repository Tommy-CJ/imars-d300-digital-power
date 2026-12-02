"""Send the bootloader's observed run-application command."""

from __future__ import annotations

import time

import hid

from imars_flash import HidTransportError, exchange
from imars_upgrade_protocol import frame


def matching(interfaces: list[dict], product: str) -> list[dict]:
    return [item for item in interfaces if item.get("product_string") == product]


def send_run(bootloaders: list[dict]) -> None:
    if len(bootloaders) != 1:
        raise RuntimeError(f"Expected one bootloader HID, found {len(bootloaders)}")
    device = hid.device()
    try:
        try:
            device.open_path(bootloaders[0]["path"])
        except OSError as error:
            raise HidTransportError("hid_open_failed", f"Unable to open D300 bootloader: {error}") from error
        reply = exchange(device, frame(0x11, 0x20, b"\x21"), 0x21)
        print(f"run application reply: {reply.hex(' ')}")
    finally:
        device.close()


def main() -> None:
    try:
        send_run(matching(hid.enumerate(0x28E9, 0x0189), "Grepow Smart Charger"))
    except HidTransportError as error:
        if not error.retryable or error.code not in ("hid_open_failed", "hid_write_failed"):
            raise
        time.sleep(0.25)
        for _ in range(8):
            interfaces = hid.enumerate(0x28E9, 0x0189)
            if len(matching(interfaces, "G6 Smart Charger")) == 1:
                print("application HID enumerated after transport error")
                return
            bootloaders = matching(interfaces, "Grepow Smart Charger")
            if len(bootloaders) == 1:
                print(f"reopening bootloader after {error.code}", flush=True)
                send_run(bootloaders)
                break
            time.sleep(0.1)
        else:
            raise
    for _ in range(50):
        applications = matching(hid.enumerate(0x28E9, 0x0189), "G6 Smart Charger")
        if len(applications) == 1:
            print("application HID enumerated")
            return
        time.sleep(0.1)
    raise TimeoutError("Application HID did not enumerate")


if __name__ == "__main__":
    main()
