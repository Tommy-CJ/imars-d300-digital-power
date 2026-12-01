"""Inspect the original D300 upgrade container and its additive checksums."""

from __future__ import annotations

import struct
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SAMPLES = (
    ("imars_d300_v1.0.7_official.exe", 0xE420),
    ("iMars-D300-1.0.26.exe", 0xE240),
    ("ImarsD300 V1.0.28T0.exe", 0xE440),
)


def word_sum(data: bytes) -> int:
    words, remainder = divmod(len(data), 4)
    total = sum(struct.unpack_from(f"<{words}I", data))
    if remainder:
        total += int.from_bytes(data[-remainder:], "little")
    return total & 0xFFFFFFFF


def image_checksum(image: bytes) -> int:
    if len(image) % 4:
        raise ValueError("Image must contain complete 32-bit words")
    without_checksum = bytearray(image)
    without_checksum[0x20:0x24] = bytes(4)
    return word_sum(without_checksum)


def main() -> None:
    for name, image_offset in SAMPLES:
        executable = (ROOT / "firmware" / name).read_bytes()
        header_offset = image_offset - 0x5C
        header = executable[header_offset:image_offset]
        base, size, data_sum = struct.unpack_from("<III", header, 4)
        header_sum = struct.unpack_from("<I", header, 0x58)[0]
        image = executable[image_offset:image_offset + size]
        vector_word = struct.unpack_from("<I", image, 0x20)[0]
        if base != 0x08004000 or size != len(image):
            raise ValueError(f"Invalid image header in {name}")
        if word_sum(image) != data_sum or word_sum(header[:0x58]) != header_sum:
            raise ValueError(f"Invalid package checksum in {name}")
        if image_checksum(image) != vector_word:
            raise ValueError(f"Invalid image checksum in {name}")
        print(
            f"{name}: image={size:#x}, package_sum={data_sum:#010x}, "
            f"header_sum={header_sum:#010x}, vector_0x20={vector_word:#010x}"
        )


if __name__ == "__main__":
    main()
