from __future__ import annotations

import argparse
import struct
from pathlib import Path


def iter_pcap(path: Path):
    blob = path.read_bytes()
    if len(blob) < 24 or struct.unpack_from("<I", blob, 0)[0] != 0xA1B2C3D4:
        raise ValueError("unsupported pcap format")
    offset = 24
    while offset + 16 <= len(blob):
        _, _, captured, _ = struct.unpack_from("<IIII", blob, offset)
        start = offset + 16
        end = start + captured
        if end > len(blob):
            break
        yield blob[start:end]
        offset = end


def extract(path: Path, base: int) -> bytes:
    blocks: list[tuple[int, bytes]] = []
    address: int | None = None
    block_length = 0
    data = bytearray()

    def finish_block() -> None:
        if address is None:
            return
        if len(data) < block_length:
            raise ValueError(f"incomplete block at 0x{address:08x}")
        blocks.append((address, bytes(data[:block_length])))

    for packet in iter_pcap(path):
        if len(packet) < 28:
            continue
        header_length = struct.unpack_from("<H", packet, 0)[0]
        device = struct.unpack_from("<H", packet, 19)[0]
        endpoint = packet[21]
        report = packet[header_length:]
        if device != 15 or endpoint != 1 or len(report) != 64:
            continue
        if report[:8] == b"\xA5" * 5 + b"\x11\x20\xEC":
            finish_block()
            address = struct.unpack_from("<I", report, 12)[0]
            block_length = struct.unpack_from("<I", report, 16)[0]
            if not 0 < block_length <= 0xE0:
                raise ValueError(f"invalid block length {block_length} at 0x{address:08x}")
            data = bytearray(report[20:])
        elif report[:5] == b"\xA5" * 5:
            finish_block()
            address = None
            data = bytearray()
        elif address is not None:
            data.extend(report)
    finish_block()

    blocks = [(address, data) for address, data in blocks if address >= base]
    if not blocks:
        raise ValueError("no firmware write blocks found")
    expected = base
    output = bytearray()
    for address, data in blocks:
        if address != expected:
            raise ValueError(f"gap or overlap at 0x{address:08x}, expected 0x{expected:08x}")
        output.extend(data)
        expected += len(data)
    return bytes(output)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pcap", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--base", type=lambda value: int(value, 0), default=0x08004000)
    args = parser.parse_args()
    image = extract(args.pcap, args.base)
    args.output.write_bytes(image)
    print(f"base=0x{args.base:08x} size=0x{len(image):x} end=0x{args.base + len(image) - 1:08x}")
    print(f"vector_sp=0x{struct.unpack_from('<I', image, 0)[0]:08x}")
    print(f"vector_reset=0x{struct.unpack_from('<I', image, 4)[0]:08x}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
