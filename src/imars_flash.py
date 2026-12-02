"""Replay the observed D300 bootloader upgrade protocol over HID."""

from __future__ import annotations

import argparse
import hashlib
import struct
import time
from pathlib import Path

import hid

from imars_upgrade_protocol import (
    captured_packets,
    decode,
    finish_frame,
    frame,
    split_reports,
    start_frame,
    write_frame,
)
from inspect_imars_package import image_checksum


BASE_ADDRESS = 0x08004000
EXPECTED_ORIGINAL_SHA256 = "e452dbb01ad3e1b4f70bdf83850dc0e0d15b1b96392cee9ccacf1d921f244b37"
MODEL_NAME = b"Imars D300"


class HidTransportError(OSError):
    def __init__(self, code: str, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def read_packet(device: hid.device) -> tuple[int, int, bytes]:
    try:
        response = bytearray(device.read(64, 5000))
    except OSError as error:
        raise HidTransportError("hid_read_failed", f"D300 HID read failed: {error}") from error
    if not response:
        raise HidTransportError("hid_no_response", "D300 HID returned no response")
    if not response.startswith(b"\xA5" * 5):
        raise RuntimeError(f"Unexpected HID report: {response[:16].hex(' ')}")
    expected = 10 + response[7]
    while len(response) < expected:
        try:
            more = device.read(64, 5000)
        except OSError as error:
            raise HidTransportError("hid_read_failed", f"D300 HID read failed: {error}") from error
        if not more:
            raise HidTransportError("hid_incomplete_response", "D300 HID response was incomplete")
        response.extend(more)
    try:
        return decode(response)
    except ValueError as error:
        raise ValueError(f"{error}; raw={response[:expected].hex(' ')}") from error


def exchange(device: hid.device, packet: bytes, expected_command: int | None = None) -> bytes:
    for report in split_reports(packet):
        try:
            written = device.write(b"\x00" + report)
        except OSError as error:
            raise HidTransportError("hid_write_failed", f"D300 HID write failed: {error}") from error
        if written != 65:
            raise HidTransportError("hid_write_failed", f"D300 HID write returned {written}, expected 65 bytes")
    message_type, route, payload = read_packet(device)
    if message_type != 0x20 or route != 0x11:
        raise RuntimeError(f"Unexpected reply header: {message_type:02X} {route:02X}")
    if expected_command is not None and payload[:1] != bytes((expected_command,)):
        raise RuntimeError(f"Unexpected reply to 0x{expected_command:02X}: {payload.hex(' ')}")
    return payload


def build_write_packets(image: bytes, capture: Path) -> list[bytes]:
    captured_writes = [packet for packet in captured_packets(capture, 1) if packet[7] == 0xEC]
    if not captured_writes:
        raise ValueError("No firmware write packets found in capture")
    last_captured = captured_writes[-1]
    last_length = struct.unpack_from("<I", last_captured, 16)[0]
    original_tail = last_captured[20 + last_length : 244]
    writes = []
    for offset in range(0, len(image), 0xE0):
        chunk = image[offset : offset + 0xE0]
        trailing = original_tail if offset + len(chunk) == len(image) and len(chunk) == last_length else None
        writes.append(write_frame(BASE_ADDRESS + offset, chunk, trailing))
    return writes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--capture", type=Path, required=True,
                        help="capture containing the known-good final write transport tail")
    parser.add_argument("--original", type=Path, required=True,
                        help="pristine application image for recovery/replay checks")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--wait-seconds", type=float, default=0)
    arguments = parser.parse_args()
    image = arguments.image.read_bytes()
    if len(image) < 0x5A0E0 or len(image) > 0xBFC00:
        raise ValueError("Application image length outside expected Flash range")
    stored_checksum = struct.unpack_from("<I", image, 0x20)[0]
    calculated_checksum = image_checksum(image)
    if stored_checksum != calculated_checksum:
        raise ValueError(
            f"Invalid image word sum: stored=0x{stored_checksum:08X}, calculated=0x{calculated_checksum:08X}"
        )
    original = arguments.original.read_bytes()
    if hashlib.sha256(original).hexdigest() != EXPECTED_ORIGINAL_SHA256:
        raise ValueError("Original recovery image hash mismatch")
    writes = build_write_packets(image, arguments.capture)
    if image == original:
        captured_writes = [packet for packet in captured_packets(arguments.capture, 1) if packet[7] == 0xEC]
        if writes != captured_writes:
            raise AssertionError("Original image does not reproduce captured write packets")
    print(f"image={arguments.image} size={len(image)} sha256={hashlib.sha256(image).hexdigest()}")
    print(f"write_packets={len(writes)} execute={arguments.execute}")
    if not arguments.execute:
        return

    deadline = time.monotonic() + arguments.wait_seconds
    devices: list[dict] = []
    while True:
        devices = [item for item in hid.enumerate(0x28E9, 0x0189)
                   if item.get("product_string") == "Grepow Smart Charger"]
        if devices or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    if len(devices) != 1:
        raise RuntimeError(f"Expected one D300 bootloader HID device, found {len(devices)}")
    device = hid.device()
    device.open_path(devices[0]["path"])
    try:
        identity = exchange(device, frame(0x11, 0x20, b"\x20"), 0x20)
        if MODEL_NAME not in identity:
            raise RuntimeError(f"Unexpected device identity: {identity!r}")
        print(f"device={devices[0]['product_string']} model={MODEL_NAME.decode()}")
        started = exchange(device, start_frame(BASE_ADDRESS, len(image)), 0x30)
        if started != b"\x30":
            raise RuntimeError(f"Start rejected: {started.hex(' ')}")
        for index, packet in enumerate(writes):
            response = exchange(device, packet, 0x32)
            if response != b"\x32":
                raise RuntimeError(f"Write rejected at block {index}: {response.hex(' ')}")
            if (index + 1) % 128 == 0 or index + 1 == len(writes):
                print(f"written={index + 1}/{len(writes)}", flush=True)
        finished = exchange(device, finish_frame(BASE_ADDRESS, len(image)), 0x33)
        if finished != b"\x33":
            raise RuntimeError(f"Finish rejected: {finished.hex(' ')}")
        print("finish acknowledged")
        time.sleep(0.2)
        response = exchange(device, frame(0x11, 0x20, b"\x21"), 0x21)
        print(f"final response={response.hex(' ')}")
    finally:
        device.close()


if __name__ == "__main__":
    main()
