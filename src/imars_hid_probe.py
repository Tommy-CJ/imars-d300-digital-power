"""Read-only HID probe for iMars D300 discovery."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import hid


def enumerate_devices(vendor_id: int, product_id: int) -> list[dict]:
    devices = []
    for item in hid.enumerate(vendor_id, product_id):
        record = {
            "vendor_id": f"0x{item['vendor_id']:04x}",
            "product_id": f"0x{item['product_id']:04x}",
            "manufacturer": item.get("manufacturer_string"),
            "product": item.get("product_string"),
            "serial": item.get("serial_number"),
            "interface": item.get("interface_number"),
            "usage_page": item.get("usage_page"),
            "usage": item.get("usage"),
            "path": item["path"].decode(errors="replace")
            if isinstance(item["path"], bytes)
            else item["path"],
        }
        devices.append(record)
    return devices


def probe(path: str, duration: float) -> dict:
    device = hid.device()
    device.open_path(path.encode() if isinstance(path, str) else path)
    device.set_nonblocking(True)
    started = time.monotonic()
    reports = []
    while time.monotonic() - started < duration:
        data = device.read(512)
        if data:
            reports.append({"time": time.time(), "data_hex": bytes(data).hex()})
        time.sleep(0.01)
    device.close()
    return {"path": path, "duration_s": duration, "reports": reports}


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only iMars HID discovery")
    parser.add_argument("--vid", type=lambda value: int(value, 0), default=0x28E9)
    parser.add_argument("--pid", type=lambda value: int(value, 0), default=0x0189)
    parser.add_argument("--listen", type=float, default=10.0)
    parser.add_argument("--output", type=Path, default=Path("imars_hid_probe.json"))
    args = parser.parse_args()

    devices = enumerate_devices(args.vid, args.pid)
    result = {"devices": devices, "captures": []}
    for device in devices:
        result["captures"].append(probe(device["path"], args.listen))
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if devices else 2


if __name__ == "__main__":
    raise SystemExit(main())
