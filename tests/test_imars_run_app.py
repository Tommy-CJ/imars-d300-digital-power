"""Check bootloader re-enumeration after a transient HID failure."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from imars_flash import HidTransportError
from imars_run_app import main


class RunAppTests(unittest.TestCase):
    def test_reopens_once_when_still_in_bootloader(self) -> None:
        first = [{"product_string": "Grepow Smart Charger", "path": b"old"}]
        replacement = [{"product_string": "Grepow Smart Charger", "path": b"new"}]
        application = [{"product_string": "G6 Smart Charger", "path": b"app"}]
        failure = HidTransportError("hid_write_failed", "Stale handle")
        with (patch("imars_run_app.hid.enumerate", side_effect=[first, replacement, application]),
              patch("imars_run_app.send_run", side_effect=[failure, None]) as send,
              patch("imars_run_app.time.sleep")):
            main()
        self.assertEqual([call.args[0] for call in send.call_args_list], [first, replacement])

    def test_skips_second_command_if_runtime_is_already_present(self) -> None:
        bootloader = [{"product_string": "Grepow Smart Charger", "path": b"boot"}]
        application = [{"product_string": "G6 Smart Charger", "path": b"app"}]
        failure = HidTransportError("hid_write_failed", "Stale handle")
        with (patch("imars_run_app.hid.enumerate", side_effect=[bootloader, application]),
              patch("imars_run_app.send_run", side_effect=failure) as send,
              patch("imars_run_app.time.sleep")):
            main()
        send.assert_called_once_with(bootloader)
