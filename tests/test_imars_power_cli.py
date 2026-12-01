"""Regression tests for the machine-readable D300 command line."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from imars_power_cli import Session, load_program, make_parser, parse_units, run


def readback(operation: int = 0x01000105, measured: int = 490,
             voltage: int = 9000, current: int = 1000) -> tuple[int, ...]:
    return (0, 90, current, voltage, 500, operation, measured)


class CliTests(unittest.TestCase):
    def test_exact_tenth_validation(self) -> None:
        self.assertEqual(parse_units("9.9", 50, 290, "voltage"), 99)
        for value in ("9.95", "nan", "30", "oops"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_units(value, 50, 290, "voltage")

    def test_setpoint_requires_confirmed_readback(self) -> None:
        session = Session()
        session.device = Mock()
        session.enter = Mock()
        session.read = Mock(side_effect=(readback(), readback(),
                                         readback(voltage=9900)))
        with patch("imars_power_cli.request", return_value=b"\x70") as request:
            session.set_target(0, 99, None)
        request.assert_called_once()
        self.assertEqual(session.read.call_count, 3)

    def test_channel_switch_reboots_only_after_low_voltage(self) -> None:
        session = Session()
        session.device = Mock()
        session.read = Mock(side_effect=(readback(), readback(),
                                         readback(), readback(),
                                         readback(operation=0x00000100),
                                         readback(operation=0x00000100)))
        session.wait_low = Mock()
        session.close = Mock()
        session.connect = Mock()
        with patch("imars_power_cli.ui_state", return_value=(b"\x19\x02", 1, 1, 0, 1)):
            with patch("imars_power_cli.enter_bootloader") as boot:
                with patch("imars_power_cli.run_app") as run_app:
                    with patch("imars_power_cli.enter_power") as enter:
                        session.enter(0)
        self.assertEqual(session.wait_low.call_count, 2)
        boot.assert_called_once()
        run_app.assert_called_once()
        enter.assert_called_once()

    def test_cycle_does_not_stop_preexisting_output_on_start_failure(self) -> None:
        arguments = make_parser().parse_args(("cycle", "--channel", "1", "--voltage", "9.0",
                                               "--current", "1.0", "--seconds", "1"))
        session = MagicMock()
        session.start.side_effect = RuntimeError("Voltage is already present")
        session.start_command_sent = False
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=None)
        with patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()):
            with patch("imars_power_cli.Session", return_value=session):
                with self.assertRaisesRegex(RuntimeError, "already present"):
                    run(arguments)
        session.stop.assert_not_called()

    def test_program_validates_all_steps_before_device_access(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "program.json"
            path.write_text('{"steps":[{"voltage":9.0,"current":1.0,"seconds":1},'
                            '{"voltage":9.95,"current":1.0,"seconds":1}]}',
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "multiple of 0.1"):
                load_program(path, 1)

    def test_program_attempts_stop_after_started_command(self) -> None:
        arguments = make_parser().parse_args(("program", "--channel", "1", "--file", "steps.json"))
        session = MagicMock()
        session.start_command_sent = True
        session.program.side_effect = RuntimeError("Setpoint rejected")
        session.__enter__.return_value = session
        with patch("imars_power_cli.load_program", return_value=[]):
            with patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()):
                with patch("imars_power_cli.Session", return_value=session):
                    with self.assertRaisesRegex(RuntimeError, "Setpoint rejected"):
                        run(arguments)
        session.stop.assert_called_once_with(0)

    def test_status_schema_does_not_claim_output_enabled(self) -> None:
        session = Session()
        session.device = Mock()
        session.read = Mock(side_effect=(readback(), readback(measured=10000)))
        with patch("imars_power_cli.ui_state", return_value=(b"\x19\x02", 1, 1, 0, 0)):
            status = session.status()
        self.assertFalse(status["channels"][0]["voltage_present"])
        self.assertTrue(status["channels"][1]["voltage_present"])
        self.assertNotIn("output_enabled", status["channels"][0])


if __name__ == "__main__":
    unittest.main()
