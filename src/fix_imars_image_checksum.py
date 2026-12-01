"""Update the D300 image checksum after an offline application patch."""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from inspect_imars_package import image_checksum


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    image = bytearray(args.input.read_bytes())
    old_checksum = struct.unpack_from("<I", image, 0x20)[0]
    new_checksum = image_checksum(image)
    struct.pack_into("<I", image, 0x20, new_checksum)
    args.output.write_bytes(image)
    print(f"image={args.output} checksum={old_checksum:#010x}->{new_checksum:#010x}")


if __name__ == "__main__":
    main()
