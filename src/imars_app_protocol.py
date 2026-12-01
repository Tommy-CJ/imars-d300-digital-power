"""Offline framing helpers for the D300 application's PC communication task.

This module performs no USB I/O. Command semantics remain under investigation.
"""

from __future__ import annotations


SYNC = b"\xA5" * 5
MAX_PAYLOAD = 255


def encode_frame(message_type: int, header_byte: int, payload: bytes) -> bytes:
    if not 0 <= message_type <= 255 or not 0 <= header_byte <= 255:
        raise ValueError("Header bytes must be in the range 0..255")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Payload is too long")
    header_and_payload = bytes((message_type, header_byte, len(payload))) + payload
    if b"\xA5" * 4 in header_and_payload:
        raise ValueError("Four consecutive sync bytes require unverified escaping")
    checksum = sum(header_and_payload) & 0xFFFF
    return SYNC + header_and_payload + checksum.to_bytes(2, "little")


def decode_frame(frame: bytes) -> tuple[int, int, bytes]:
    if not frame.startswith(SYNC) or len(frame) < 10:
        raise ValueError("Missing sync header or truncated frame")
    message_type, header_byte, payload_length = frame[5:8]
    if len(frame) != 10 + payload_length:
        raise ValueError("Frame length does not match payload length")
    payload = frame[8 : 8 + payload_length]
    expected = sum(frame[5 : 8 + payload_length]) & 0xFFFF
    actual = int.from_bytes(frame[-2:], "little")
    if expected != actual:
        raise ValueError("Frame checksum mismatch")
    return message_type, header_byte, payload
