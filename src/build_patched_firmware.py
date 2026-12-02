"""Build a patched D300 application image from a user-supplied vendor image."""

from __future__ import annotations

import argparse
import hashlib
import struct
import subprocess
from pathlib import Path

from elftools.elf.elffile import ELFFile

from inspect_imars_package import image_checksum


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "vendor" / "imars_d300_app_08004000.bin"
DEFAULT_BUILD = ROOT / "build"
BASE = 0x08004000
STUB_ADDRESS = 0x0805E0E0
HOOK_ADDRESS = 0x0801E17A
CLOCK_HOOK_ADDRESS = 0x08055E56
KEY_HOOK_ADDRESS = 0x0802D932
KEY_HANDLER_ADDRESS = 0x0805E100
UI_HOOK_ADDRESS = 0x0802BA74
UI_HANDLER_ADDRESS = 0x0805E500
USB_DIAGNOSTICS_ADDRESS = 0x0805E700
USB_RESET_WAIT_ADDRESS = 0x080329B0
USB_ESOF_RESET_ADDRESS = 0x08032974
USB_ESOF_CONTINUE_ADDRESS = 0x080329CC
EXPECTED_SHA256 = "e452dbb01ad3e1b4f70bdf83850dc0e0d15b1b96392cee9ccacf1d921f244b37"
HOOK_SOURCE = ROOT / "firmware" / "hooks"


def text_section(path: Path, address: int) -> bytes:
    with path.open("rb") as stream:
        section = ELFFile(stream).get_section_by_name(".text")
        if section is None or section["sh_addr"] != address:
            raise ValueError(f"Unexpected .text address in {path}")
        return section.data()


def assemble(name: str, address: int, build_dir: Path, *, definitions: tuple[str, ...] = ()) -> Path:
    source = HOOK_SOURCE / f"{name}.s"
    object_path = build_dir / f"{name}.o"
    elf_path = build_dir / f"{name}.elf"
    subprocess.run(
        ["arm-none-eabi-as", "-mcpu=cortex-m4", "-mthumb",
         *[f"--defsym={definition}=1" for definition in definitions],
         "-o", str(object_path), str(source)],
        check=True,
    )
    subprocess.run(
        ["arm-none-eabi-ld", "-Ttext", hex(address), "-o", str(elf_path), str(object_path)],
        check=True,
    )
    return elf_path


def skip_esof_reset(image: bytearray) -> None:
    offset = USB_ESOF_RESET_ADDRESS - BASE
    if image[offset:offset + 8] != bytes.fromhex("28 68 00 07 2a d4 28 68"):
        raise ValueError("Unexpected original ESOF reset branch")
    displacement = USB_ESOF_CONTINUE_ADDRESS - (USB_ESOF_RESET_ADDRESS + 4)
    if displacement % 2 or not -2048 <= displacement <= 2046:
        raise ValueError("ESOF continuation is outside the Thumb branch range")
    struct.pack_into("<H", image, offset, 0xE000 | ((displacement // 2) & 0x7FF))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--virtual-key", action="store_true")
    parser.add_argument("--runtime-control", action="store_true")
    parser.add_argument("--usb-diagnostics", action="store_true",
                        help="add runtime USB telemetry and bound the USB reset wait")
    parser.add_argument("--usb-recovery", action="store_true",
                        help="preserve host reset handling and skip the device's legacy ESOF self-reset")
    arguments = parser.parse_args()
    if arguments.usb_recovery and not arguments.usb_diagnostics:
        parser.error("--usb-recovery requires --usb-diagnostics")
    if arguments.usb_diagnostics and not arguments.runtime_control:
        parser.error("--usb-diagnostics requires --runtime-control")
    if arguments.runtime_control:
        arguments.virtual_key = True
    arguments.output_dir.mkdir(parents=True, exist_ok=True)

    original = arguments.source.read_bytes()
    if hashlib.sha256(original).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Unexpected original image; update patch addresses and tests for this firmware version")
    if BASE + len(original) != STUB_ADDRESS:
        raise ValueError("Stub must follow the original image")

    hook = text_section(assemble("imars_usb_mode_hook", HOOK_ADDRESS, arguments.output_dir), HOOK_ADDRESS)
    clock_hook = text_section(
        assemble("imars_usb_clock_hook", CLOCK_HOOK_ADDRESS, arguments.output_dir),
        CLOCK_HOOK_ADDRESS,
    )
    stub = text_section(
        assemble("imars_usb_mode_override", STUB_ADDRESS, arguments.output_dir),
        STUB_ADDRESS,
    )
    if len(hook) != 4 or len(clock_hook) != 4 or len(stub) != 10:
        raise ValueError("Unexpected hook or stub length")

    image = bytearray(original)
    hook_offset = HOOK_ADDRESS - BASE
    if image[hook_offset:hook_offset + 4] != bytes.fromhex("0f f0 23 fc"):
        raise ValueError("Unexpected original mode query call")
    image[hook_offset:hook_offset + 4] = hook

    clock_hook_offset = CLOCK_HOOK_ADDRESS - BASE
    if image[clock_hook_offset:clock_hook_offset + 4] != bytes.fromhex("d7 f7 b5 fd"):
        raise ValueError("Unexpected original clock mode query call")
    image[clock_hook_offset:clock_hook_offset + 4] = clock_hook
    image.extend(stub)
    image.extend(bytes((-len(image)) % 0x20))

    if arguments.virtual_key:
        key_hook = text_section(
            assemble("imars_virtual_key_hook", KEY_HOOK_ADDRESS, arguments.output_dir),
            KEY_HOOK_ADDRESS,
        )
        key_handler = text_section(
            assemble("imars_virtual_key_handler", KEY_HANDLER_ADDRESS, arguments.output_dir,
                     definitions=("usb_diagnostics_enabled",) if arguments.usb_diagnostics else ()),
            KEY_HANDLER_ADDRESS,
        )
        if len(key_hook) != 4 or BASE + len(image) != KEY_HANDLER_ADDRESS:
            raise ValueError("Unexpected virtual key placement")
        key_hook_offset = KEY_HOOK_ADDRESS - BASE
        if image[key_hook_offset:key_hook_offset + 4] != bytes.fromhex("4e f0 80 00"):
            raise ValueError("Unexpected original unknown-command handler")
        image[key_hook_offset:key_hook_offset + 4] = key_hook
        image.extend(key_handler)
        image.extend(bytes((-len(image)) % 0x20))

    if arguments.runtime_control:
        if BASE + len(image) > UI_HANDLER_ADDRESS:
            raise ValueError("Runtime handler overlaps virtual key handler")
        image.extend(bytes(UI_HANDLER_ADDRESS - BASE - len(image)))
        ui_handler = text_section(
            assemble("imars_runtime_ui_hook", UI_HANDLER_ADDRESS, arguments.output_dir),
            UI_HANDLER_ADDRESS,
        )
        ui_hook = text_section(
            assemble("imars_runtime_ui_dispatch_hook", UI_HOOK_ADDRESS, arguments.output_dir),
            UI_HOOK_ADDRESS,
        )
        if len(ui_hook) != 4:
            raise ValueError("Unexpected UI hook length")
        ui_hook_offset = UI_HOOK_ADDRESS - BASE
        if image[ui_hook_offset:ui_hook_offset + 4] != bytes.fromhex("05 f0 d8 fe"):
            raise ValueError("Unexpected original UI event call")
        image[ui_hook_offset:ui_hook_offset + 4] = ui_hook
        image.extend(ui_handler)
        image.extend(bytes((-len(image)) % 0x20))

    if arguments.usb_diagnostics:
        if BASE + len(image) > USB_DIAGNOSTICS_ADDRESS:
            raise ValueError("Runtime handler overlaps USB diagnostics")
        image.extend(bytes(USB_DIAGNOSTICS_ADDRESS - BASE - len(image)))
        diagnostics = text_section(
            assemble("imars_usb_diagnostics", USB_DIAGNOSTICS_ADDRESS, arguments.output_dir,
                     definitions=("usb_recovery_enabled",) if arguments.usb_recovery else ()),
            USB_DIAGNOSTICS_ADDRESS,
        )
        reset_hook = text_section(
            assemble("imars_usb_reset_wait_hook", USB_RESET_WAIT_ADDRESS, arguments.output_dir),
            USB_RESET_WAIT_ADDRESS,
        )
        reset_hook_offset = USB_RESET_WAIT_ADDRESS - BASE
        if len(reset_hook) != 6 or image[reset_hook_offset:reset_hook_offset + 6] != bytes.fromhex("6a 68 52 05 fc d5"):
            raise ValueError("Unexpected original USB reset wait")
        image[reset_hook_offset:reset_hook_offset + 6] = reset_hook
        image.extend(diagnostics)
        image.extend(bytes((-len(image)) % 0x20))

    if arguments.usb_recovery:
        skip_esof_reset(image)

    struct.pack_into("<I", image, 0x1C, len(image))
    struct.pack_into("<I", image, 0x20, image_checksum(image))

    if arguments.usb_recovery:
        destination = arguments.output_dir / "imars_d300_usb_recovery_UNTESTED.bin"
    elif arguments.usb_diagnostics:
        destination = arguments.output_dir / "imars_d300_usb_diagnostics_UNTESTED.bin"
    elif arguments.runtime_control:
        destination = arguments.output_dir / "imars_d300_runtime_control_UNTESTED.bin"
    elif arguments.virtual_key:
        destination = arguments.output_dir / "imars_d300_virtual_key_UNTESTED.bin"
    else:
        destination = arguments.output_dir / "imars_d300_persistent_usb_UNTESTED.bin"
    destination.write_bytes(image)
    print(
        f"image={destination} size={len(image):#x} "
        f"sha256={hashlib.sha256(image).hexdigest()} "
        f"checksum={image_checksum(image):#010x}"
    )


if __name__ == "__main__":
    main()
