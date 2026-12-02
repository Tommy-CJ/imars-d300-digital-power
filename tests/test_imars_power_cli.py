"""Regression tests for the machine-readable D300 command line."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from imars_flash import HidTransportError
from imars_pc import find_application
from imars_power_cli import Session, StartFailure, load_program, make_parser, monitor_status, parse_units, run


def acknowledge_start(*args, before_start, **kwargs):
    before_start()


def readback(operation: int = 0x01000105, measured: int = 490,
             voltage: int = 9000, current: int = 1000,
             runtime_current: int = 500) -> tuple[int, ...]:
    return (0, 90, current, voltage, runtime_current, operation, measured)


class CliTests(unittest.TestCase):
    def test_monitor_reuses_one_session_for_all_reads(self) -> None:
        session = MagicMock()
        session.__enter__.return_value = session
        session.status.return_value = {"channels": []}
        with (patch("imars_power_cli.exclusive_access", return_value=contextlib.nullcontext()),
              patch("imars_power_cli.Session", return_value=session) as sessions,
              patch("imars_power_cli.time.sleep") as sleep):
            self.assertEqual([row["sample"] for row in monitor_status(3, 0.5)], [1, 2, 3])
        sessions.assert_called_once_with()
        session.__exit__.assert_called_once()
        self.assertEqual(session.status.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_stop_sends_request_before_any_telemetry(self) -> None:
        session = Session()
        session.device = Mock()
        with patch("imars_power_cli.request", return_value=b"\x73") as request:
            def read_after_stop(channel):
                request.assert_called_once_with(session.device, bytes((0x73, channel, 0, 0)))
                return readback()

            session.read = Mock(side_effect=read_after_stop)
            session.stop(0)
        session.read.assert_called_once_with(0)

    def test_stop_accepts_home_only_when_voltage_is_low(self) -> None:
        session = Session()
        session.device = Mock()
        with patch("imars_power_cli.request", return_value=b"\xe5"):
            session.read = Mock(return_value=readback(operation=0x00000100))
            session.stop(0)
            session.read.return_value = readback(operation=0x00000100, measured=6000)
            with self.assertRaisesRegex(RuntimeError, "Stop command rejected"):
                session.stop(0)
            session.read.return_value = readback(operation=0x01000100)
            session.stop(0)

    def test_stop_reopens_failed_handle_and_retries_stop(self) -> None:
        session = Session()
        original, replacement = Mock(), Mock()
        session.device = original
        session.read = Mock(return_value=readback())
        failure = HidTransportError("hid_write_failed", "Disconnected")
        with (patch("imars_power_cli.find_application", return_value={"path": b"device"}),
              patch("imars_power_cli.hid.device", return_value=replacement),
              patch("imars_power_cli.request", side_effect=(failure, b"\x73")) as request):
            session.stop(0)
        original.close.assert_called_once_with()
        replacement.open_path.assert_called_once_with(b"device")
        self.assertEqual([call.args[0] for call in request.call_args_list], [original, replacement])
        self.assertEqual([call.args[1] for call in request.call_args_list], [b"\x73\x00\x00\x00"] * 2)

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
                session.stop = Mock()
                with patch("imars_power_cli.set_output", side_effect=acknowledge_start) as set_output:
                    if runtime_current == 1500:
                        session.start(0, 90, 15)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "0.5 A, expected 1.5 A"):
                            session.start(0, 90, 15)
                set_output.assert_called_once()
                self.assertEqual(session.start_command_sent, runtime_current == 1500)
                self.assertEqual(session.stop.call_count, int(runtime_current != 1500))

    def test_start_reopens_for_readback_without_repeating_start(self) -> None:
        session = Session()
        session.device = Mock()
        session.enter = Mock()
        session.close = Mock()
        session.stop = Mock()
        failure = HidTransportError("hid_write_failed", "Disconnected")
        session.read = Mock(side_effect=(readback(), failure, readback(measured=9000, runtime_current=1500)))
        with patch("imars_power_cli.set_output", side_effect=acknowledge_start) as send:
            session.start(0, 90, 15)
        send.assert_called_once()
        session.close.assert_called_once_with()
        session.stop.assert_not_called()
        self.assertTrue(session.start_readback_reconnected)

    def test_start_does_not_attempt_stop_if_target_validation_failed(self) -> None:
        session = Session()
        session.device = Mock()
        session.enter = Mock()
        session.read = Mock(return_value=readback())
        session.stop = Mock()
        with patch("imars_power_cli.set_output", side_effect=RuntimeError("Target did not initialize")):
            with self.assertRaisesRegex(RuntimeError, "Target did not initialize"):
                session.start(0, 90, 15)
        session.stop.assert_not_called()

    def test_start_ack_loss_attempts_stop_and_keeps_separate_errors(self) -> None:
        session = Session()
        session.device = Mock()
        session.enter = Mock()
        session.read = Mock(return_value=readback())
        stop_failure = HidTransportError("hid_descriptor_unavailable", "Missing descriptor")
        session.stop = Mock(side_effect=stop_failure)
        start_failure = HidTransportError("hid_no_response", "Start reply lost")

        def lose_ack(*args, before_start, **kwargs):
            before_start()
            raise start_failure

        with patch("imars_power_cli.set_output", side_effect=lose_ack) as send:
            with self.assertRaises(StartFailure) as raised:
                session.start(0, 90, 15)
        send.assert_called_once()
        session.stop.assert_called_once_with(0)
        self.assertEqual(raised.exception.stage, "start_acknowledgment")
        self.assertIs(raised.exception.cause, start_failure)
        self.assertIs(raised.exception.stop_error, stop_failure)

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
        self.assertEqual(session.wait_low.call_args_list, [call(), call(after_reboot=True)])
        boot.assert_called_once()
        run_app.assert_called_once()
        enter.assert_called_once()

    def test_wait_after_reboot_reopens_handle_and_confirms_both_channels(self) -> None:
        session = Session()
        session.close = Mock()
        failure = HidTransportError("hid_write_failed", "Disconnected")
        session.read = Mock(side_effect=(failure, readback(), readback(), readback(), readback()))
        with patch("imars_power_cli.time.sleep"):
            session.wait_low(after_reboot=True)
        self.assertEqual(session.read.call_args_list, [call(0), call(0), call(1), call(0), call(1)])
        session.close.assert_called_once_with()

    def test_wait_after_reboot_reports_runtime_hid_failure(self) -> None:
        session = Session()
        session.read = Mock(side_effect=HidTransportError("hid_descriptor_unavailable", "Missing descriptor"))
        with (patch("imars_power_cli.time.monotonic", side_effect=(0, 1, 9)),
              patch("imars_power_cli.time.sleep")):
            with self.assertRaises(HidTransportError) as raised:
                session.wait_low(after_reboot=True)
        self.assertEqual(raised.exception.code, "hid_runtime_not_ready")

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
