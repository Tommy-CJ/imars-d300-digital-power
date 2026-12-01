"""Summarize the D300 HID exchange captured during the original upgrade."""

from __future__ import annotations

import argparse
import collections
import struct
from pathlib import Path

from extract_imars_firmware import iter_pcap


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=Path)
    arguments = parser.parse_args()
    reports: list[tuple[int, bytes]] = []
    for packet in iter_pcap(arguments.capture):
        if len(packet) < 28:
            continue
        header_length = struct.unpack_from("<H", packet, 0)[0]
        if struct.unpack_from("<H", packet, 19)[0] != 15:
            continue
        report = packet[header_length:]
        if len(report) == 64 and report.startswith(b"\xA5" * 5):
            reports.append((packet[21], report))

    print(f"Framed reports: {len(reports)}")
    for (endpoint, command), count in collections.Counter(
        (endpoint, report[5:8].hex()) for endpoint, report in reports
    ).most_common():
        print(f"endpoint={endpoint} command={command} count={count}")
    for label, selection in (("first", reports[:12]), ("last", reports[-12:])):
        print(label)
        for endpoint, report in selection:
            print(f"endpoint={endpoint} {report[:40].hex(' ')}")


if __name__ == "__main__":
    main()
