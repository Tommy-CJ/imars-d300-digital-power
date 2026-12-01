"""Checks the additive image checksum used by the D300 bootloader."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inspect_imars_package import image_checksum, word_sum


def sample_image() -> bytearray:
    image = bytearray((index * 37 + 11) & 0xFF for index in range(0x120))
    struct.pack_into("<I", image, 0x1C, len(image))
    struct.pack_into("<I", image, 0x20, 0)
    return image


class ImageChecksumTests(unittest.TestCase):
    def test_checksum_is_zeroed_word_sum(self) -> None:
        image = sample_image()
        checksum = image_checksum(image)
        self.assertEqual(checksum, word_sum(image) & 0xFFFFFFFF)
        struct.pack_into("<I", image, 0x20, checksum)
        self.assertEqual(image_checksum(image), checksum)
        image[0x20:0x24] = b"\x00" * 4
        self.assertEqual(word_sum(image) & 0xFFFFFFFF, checksum)

    def test_one_byte_patch_changes_checksum_by_word_delta(self) -> None:
        image = sample_image()
        before = image_checksum(image)
        image[0x31] = (image[0x31] + 1) & 0xFF
        after = image_checksum(image)
        self.assertEqual((after - before) & 0xFFFFFFFF, 1 << 8)

    def test_checksum_field_itself_is_ignored(self) -> None:
        image = sample_image()
        expected = image_checksum(image)
        for value in (0, 1, 0x12345678, 0xFFFFFFFF):
            struct.pack_into("<I", image, 0x20, value)
            self.assertEqual(image_checksum(image), expected)


if __name__ == "__main__":
    unittest.main()
