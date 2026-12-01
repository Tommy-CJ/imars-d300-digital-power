"""D300 bootloader framing recovered from an original upgrade capture."""

from __future__ import annotations

import struct
from pathlib import Path

from extract_imars_firmware import iter_pcap


SYNC = b"\xA5" * 5
REPORT_SIZE = 64
WRITE_MAGIC = 0x03ED4C32


def frame(message_type: int, route: int, payload: bytes) -> bytes:
    if len(payload) > 255:
        raise ValueError("Payload exceeds one-byte length")
    body = bytes((message_type, route, len(payload))) + payload
    return SYNC + body + struct.pack("<H", sum(body) & 0xFFFF)


def split_reports(packet: bytes) -> list[bytes]:
    return [packet[offset : offset + REPORT_SIZE].ljust(REPORT_SIZE, b"\x00")
            for offset in range(0, len(packet), REPORT_SIZE)]


def decode(packet: bytes) -> tuple[int, int, bytes]:
    if not packet.startswith(SYNC) or len(packet) < 10:
        raise ValueError("Invalid sync or truncated packet")
    message_type, route, length = packet[5:8]
    end = 8 + length
    if len(packet) < end + 2:
        raise ValueError("Truncated payload")
    if any(packet[end + 2:]):
        raise ValueError("Nonzero bytes after checksum")
    checksum = struct.unpack_from("<H", packet, end)[0]
    if checksum != sum(packet[5:end]) & 0xFFFF:
        raise ValueError("Checksum mismatch")
    return message_type, route, packet[8:end]


def write_frame(address: int, data: bytes, trailing: bytes | None = None) -> bytes:
    if not 0 < len(data) <= 0xE0:
        raise ValueError("Write size must be 1..224 bytes")
    if trailing is None:
        trailing = bytes(0xE0 - len(data))
    if len(data) + len(trailing) != 0xE0:
        raise ValueError("A write transport frame must contain 224 data bytes")
    return frame(0x11, 0x20, struct.pack("<III", WRITE_MAGIC, address, len(data)) + data + trailing)


def start_frame(address: int, length: int) -> bytes:
    return frame(0x11, 0x20, struct.pack("<III", 0x30, address, length))


def finish_frame(address: int, length: int) -> bytes:
    return frame(0x11, 0x20, struct.pack("<III", 0x33, address, length))


def captured_packets(path: Path, endpoint: int) -> list[bytes]:
    packets: list[bytes] = []
    pending = bytearray()
    expected = 0
    for raw in iter_pcap(path):
        if len(raw) < 28:
            continue
        header_length = struct.unpack_from("<H", raw, 0)[0]
        if struct.unpack_from("<H", raw, 19)[0] != 15 or raw[21] != endpoint:
            continue
        report = raw[header_length:]
        if len(report) != REPORT_SIZE:
            continue
        if report.startswith(SYNC):
            if pending:
                packets.append(bytes(pending[:expected]))
            pending = bytearray()
            expected = 10 + report[7]
        if expected:
            pending.extend(report)
            if len(pending) >= expected:
                packets.append(bytes(pending[:expected]))
                pending = bytearray()
                expected = 0
    if pending:
        raise ValueError("Incomplete final captured packet")
    return packets
