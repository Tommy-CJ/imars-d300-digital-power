"""Focused regression tests for D300 desktop control state handling."""

from __future__ import annotations

import csv
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from imars_power_app import D300App, ProgramStep, waveform_steps


def state(operation: int, measured: int = 0) -> tuple[int, ...]:
    return (0, 100, 1000, 10000, 1000, operation, measured)


class PowerAppTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.app = D300App(self.root)

    def tearDown(self) -> None:
        self.app.close()

    def test_active_target_does_not_enter_page_again(self) -> None:
        self.app._read = lambda _channel: state(0x01000105, 10000)
        with patch("imars_power_app.enter_power") as enter:
            with patch.object(self.app, "_send_target") as send:
                self.app._apply_values(0, 99, 10)
        enter.assert_not_called()
        send.assert_called_once_with(0, 1, 99)

    def test_manual_slider_requires_apply_by_default(self) -> None:
        self.app.suppress_scale = False
        self.app._begin_knob()
        self.app._voltage_changed("9.9")
        self.assertEqual(self.app.voltage.get(), "9.9")
        self.assertFalse(self.app.knob_jobs)
        self.app.live_control.set(True)
        self.app._voltage_changed("9.8")
        self.assertIn(1, self.app.knob_jobs)
        self.app._cancel_knobs()

    def test_manual_start_is_not_repeated_while_output_is_rising(self) -> None:
        self.app.manual_start_channel = 0
        with patch("imars_power_app.set_output") as start:
            self.app.start_output()
        start.assert_not_called()

    def test_program_waits_for_voltage_after_single_start(self) -> None:
        self.app.active_steps = [ProgramStep(90, 10, 500), ProgramStep(100, 10, 500)]
        self.app.program_active = True
        self.app.program_channel = 0
        self.app.program_loop = 1
        self.app.program_repeats = 1
        self.app.program_index = -1
        self.app._read = lambda _channel: state(0x01000105, 490)
        with patch.object(self.app, "_return_home_if_needed"):
            with patch("imars_power_app.set_output") as start:
                self.app._next_step()
                self.assertTrue(self.app.program_waiting_for_output)
                self.assertEqual(self.app.program_index, 0)
                self.assertEqual(start.call_count, 1)
                self.root.after_cancel(self.app.program_job)
                self.app.program_job = None
                self.app._read = lambda _channel: state(0x01000105, 8500)
                self.app._program_tick()
                self.assertFalse(self.app.program_waiting_for_output)
                self.assertEqual(self.app.program_index, 0)
                self.assertEqual(start.call_count, 1)
        self.app._end_program("test", stop=False)

    def test_stop_restores_selected_page_when_both_outputs_low(self) -> None:
        class Device:
            def close(self) -> None:
                pass

        self.app.device = Device()
        self.app.pending_stop_channel = 0
        self.app._read = lambda channel: state(0x01000100 if channel == 0 else 0x01000105, 0)
        self.app.connect = lambda: setattr(self.app, "device", Device())
        with patch("imars_power_app.enter_bootloader") as boot:
            with patch("imars_power_app.run_app") as run:
                with patch("imars_power_app.enter_power") as enter:
                    self.app._restore_after_stop()
        boot.assert_called_once()
        run.assert_called_once()
        enter.assert_called_once()
        self.assertIsNone(self.app.pending_stop_channel)
        self.assertEqual(self.app.prepared_channel, 0)

    def test_reboot_waits_for_voltage_transient_to_fall(self) -> None:
        readings = iter((2000, 490, 490))
        self.app._read = lambda _channel: state(0x00000100, next(readings))
        with patch("imars_power_app.time.sleep") as sleep:
            self.app._wait_for_low_voltage()
        sleep.assert_called_once_with(0.1)

    def test_csv_exports_both_channels(self) -> None:
        self.app.samples.extend((
            ("2026-11-27T12:00:00+08:00", 1.0, 0, 10000, 200, 100, 1000),
            ("2026-11-27T12:00:00+08:00", 1.0, 1, 490, 0, 100, 1000),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.csv"
            with patch("imars_power_app.filedialog.asksaveasfilename", return_value=str(path)):
                self.app.export_csv()
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(rows[1][1:4], ["1", "10.000", "0.200"])
        self.assertEqual(rows[2][1:4], ["2", "0.490", "0.000"])


class WaveformTests(unittest.TestCase):
    def test_periods_and_bounds(self) -> None:
        for mode in ("脉冲", "方波", "锯齿", "三角波", "正弦"):
            with self.subTest(mode=mode):
                steps = waveform_steps(mode, 90, 100, 10, 8000, 20)
                self.assertEqual(sum(step.duration_ms for step in steps), 8000)
                self.assertEqual(min(step.voltage for step in steps), 90)
                self.assertEqual(max(step.voltage for step in steps), 100)
                self.assertTrue(all(step.duration_ms >= 250 for step in steps))


if __name__ == "__main__":
    unittest.main()
