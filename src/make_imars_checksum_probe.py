"""Build one-byte image modifications with their additive checksum updated."""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from inspect_imars_package import image_checksum


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--offset", type=lambda value: int(value, 0), required=True)
    parser.add_argument("--value", type=lambda value: int(value, 0), required=True)
    arguments = parser.parse_args()
    if not 0 <= arguments.value <= 0xFF:
        raise ValueError("--value must fit in one byte")
    image = bytearray(arguments.input.read_bytes())
    if not 0 <= arguments.offset < len(image):
        raise ValueError("--offset is outside the image")
    if arguments.offset in range(0x1C, 0x24):
        raise ValueError("Refusing to overwrite image size/checksum metadata")
    image[arguments.offset] = arguments.value
    old_checksum = struct.unpack_from("<I", image, 0x20)[0]
    new_checksum = image_checksum(image)
    struct.pack_into("<I", image, 0x20, new_checksum)
    arguments.output.write_bytes(image)
    print(
        f"image={arguments.output} offset={arguments.offset:#x} "
        f"value={arguments.value:#04x} checksum={old_checksum:#010x}->{new_checksum:#010x}"
    )


if __name__ == "__main__":
    main()
