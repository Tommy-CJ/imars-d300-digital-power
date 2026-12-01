"""Read D300 digital-power setpoints from the patched application."""

from __future__ import annotations

import struct

import hid

from imars_flash import exchange
from imars_pc import find_application
from imars_upgrade_protocol import frame


def main() -> None:
    identity = find_application()
    device = hid.device()
    device.open_path(identity["path"])
    try:
        for channel in (0, 1):
            response = exchange(device, frame(0x11, 0x20, bytes((0x6D, channel, 0, 0))), 0x6D)
            if len(response) != 20 or response[1] != channel:
                raise RuntimeError(f"Unexpected target response: {response.hex(' ')}")
            saved_voltage, saved_current, running_voltage, running_current = struct.unpack_from("<HHII", response, 2)
            operation = struct.unpack_from("<I", response, 16)[0]
            print(
                f"channel={channel + 1} saved_voltage={saved_voltage / 10:.1f}V "
                f"saved_current={saved_current / 1000:.3f}A "
                f"running_voltage={running_voltage}mV running_current={running_current}mA "
                f"ui_item={response[14]} selected_channel={response[15]} operation={operation}"
            )
    finally:
        device.close()


if __name__ == "__main__":
    main()
