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

from imars_flash import HidTransportError
from imars_pc import find_application
from imars_power_cli import Session, load_program, make_parser, parse_units, run


def readback(operation: int = 0x01000105, measured: int = 490,
             voltage: int = 9000, current: int = 1000,
             runtime_current: int = 500) -> tuple[int, ...]:
    return (0, 90, current, voltage, runtime_current, operation, measured)


class CliTests(unittest.TestCase):
    def test_start_requires_the_requested_runtime_limit(self) -> None:
        for runtime_current in (500, 1500):
            with self.subTest(runtime_current=runtime_current):
                session = Session()
                session.device = Mock()
                session.enter = Mock()
                session.read = Mock(side_effect=(
                    readback(current=1500),
                    readback(measured=9000, current=1500, runtime_current=runtime_current),
                ))
                with patch("imars_power_cli.set_output") as set_output:
                    if runtime_current == 1500:
                        session.start(0, 90, 15)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "0.5 A, expected 1.5 A"):
                            session.start(0, 90, 15)
                set_output.assert_called_once()
                self.assertTrue(session.start_command_sent)

    def test_start_attempts_stop_if_started_output_fails_validation(self) -> None:
        arguments = make_parser().parse_args(("start", "--channel", "1", "--voltage", "9.0",
                                               "--current", "1.5"))
        session = MagicMock()
        session.__enter__.return_value = session
        session.start_command_sent = True
        session.start.side_effect = RuntimeError("Runtime current limit is 0.5 A, expected 1.5 A")
        with (patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()),
              patch("imars_power_cli.Session", return_value=session)):
            with self.assertRaisesRegex(RuntimeError, "expected 1.5 A"):
                run(arguments)
        session.stop.assert_called_once_with(0)

    def test_hid_enumeration_reports_the_failure_stage(self) -> None:
        cases = [
            ([], "hid_not_present"),
            ([{"product_string": ""}], "hid_descriptor_unavailable"),
            ([{"product_string": "Grepow Smart Charger"}], "hid_bootloader"),
        ]
        for interfaces, code in cases:
            with self.subTest(code=code), patch("imars_pc.hid.enumerate", return_value=interfaces):
                with self.assertRaises(HidTransportError) as failure:
                    find_application()
                self.assertEqual(failure.exception.code, code)

    def test_status_reopens_the_session_after_a_transport_failure(self) -> None:
        arguments = make_parser().parse_args(("status",))
        first, second = MagicMock(), MagicMock()
        first.__enter__.return_value = first
        first.status.side_effect = HidTransportError("hid_write_failed", "Disconnected")
        second.__enter__.return_value = second
        second.status.return_value = {"channels": []}
        with (patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()),
              patch("imars_power_cli.Session", side_effect=(first, second)) as sessions,
              patch("imars_power_cli.time.sleep")):
            self.assertEqual(run(arguments)["status"], {"channels": []})
        self.assertEqual(sessions.call_count, 2)
        first.__exit__.assert_called_once()

    def test_start_does_not_retry_after_a_transport_failure(self) -> None:
        arguments = make_parser().parse_args(("start", "--channel", "1", "--voltage", "9.0",
                                               "--current", "1.0"))
        session = MagicMock()
        session.__enter__.return_value = session
        session.start.side_effect = HidTransportError("hid_write_failed", "Disconnected")
        with (patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()),
              patch("imars_power_cli.Session", return_value=session) as sessions):
            with self.assertRaises(HidTransportError):
                run(arguments)
        sessions.assert_called_once()
        session.start.assert_called_once()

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
