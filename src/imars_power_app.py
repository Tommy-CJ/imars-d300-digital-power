"""Windows desktop control for the D300 digital power firmware."""

from __future__ import annotations

import json
import csv
import math
import struct
import sys
import time
import tkinter as tk
import ctypes
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import hid

from imars_enter_bootloader import main as enter_bootloader
from imars_pc import find_application
from imars_power_command import POWER_OPERATION, enter_power, set_output, ui_state
from imars_run_app import main as run_app
from imars_runtime_test import readback, request


@dataclass(frozen=True)
class ProgramStep:
    voltage: int  # 0.1 V
    current: int  # 0.1 A
    duration_ms: int


def waveform_steps(mode: str, low: int, high: int, current: int,
                   period_ms: int, duty_percent: int) -> list[ProgramStep]:
    if not 50 <= low < high <= 290 or not 1 <= current <= 160:
        raise ValueError("波形上下限或限流超出范围")
    if mode in ("脉冲", "方波"):
        if not 1000 <= period_ms <= 3_600_000:
            raise ValueError("脉冲和方波周期需在 1 至 3600 秒之间")
        high_ms = period_ms * (duty_percent if mode == "脉冲" else 50) // 100
        if high_ms < 250 or period_ms - high_ms < 250:
            raise ValueError("高电平和低电平都需持续至少 0.25 秒")
        return [ProgramStep(high, current, high_ms),
                ProgramStep(low, current, period_ms - high_ms)]
    if mode not in ("锯齿", "三角波", "正弦"):
        raise ValueError("未知波形")
    if not 4000 <= period_ms <= 3_600_000:
        raise ValueError("连续波形周期需在 4 至 3600 秒之间")
    count = 16
    points = []
    for index in range(count):
        phase = index / count
        if mode == "锯齿":
            fraction = index / (count - 1)
        elif mode == "三角波":
            fraction = 1 - abs(2 * phase - 1)
        else:
            fraction = (1 - math.cos(2 * math.pi * phase)) / 2
        duration = period_ms * (index + 1) // count - period_ms * index // count
        points.append(ProgramStep(round(low + (high - low) * fraction), current, duration))
    return points


def units(raw: str, minimum: int, maximum: int, label: str) -> int:
    try:
        value = Decimal(raw) * 10
    except InvalidOperation as error:
        raise ValueError(f"{label}不是数字") from error
    if value != value.to_integral_value() or not minimum <= value <= maximum:
        raise ValueError(f"{label}超出范围或不是 0.1 的整数倍")
    return int(value)


class D300App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("iMars D300 数字电源")
        root.geometry("900x690")
        root.minsize(780, 630)
        self.device: hid.device | None = None
        self.connected = tk.StringVar(value="连接中")
        self.message = tk.StringVar(value="")
        self.channel = tk.IntVar(value=0)
        self.voltage = tk.StringVar(value="10.0")
        self.current = tk.StringVar(value="1.0")
        self.voltage_scale = tk.DoubleVar(value=10)
        self.current_scale = tk.DoubleVar(value=1)
        self.live_control = tk.BooleanVar(value=False)
        self.wave_mode = tk.StringVar(value="方波")
        self.wave_low = tk.StringVar(value="9.0")
        self.wave_high = tk.StringVar(value="10.0")
        self.wave_current = tk.StringVar(value="1.0")
        self.wave_period = tk.StringVar(value="8.0")
        self.wave_duty = tk.StringVar(value="20")
        self.wave_cycles = tk.StringVar(value="2")
        self.wave_status = tk.StringVar(value="就绪")
        self.duration = tk.StringVar(value="5.0")
        self.repeats = tk.StringVar(value="1")
        self.program_status = tk.StringVar(value="就绪")
        self.measurements = [tk.StringVar(value="-- V  /  -- A") for _ in range(2)]
        self.targets = [tk.StringVar(value="-- V  /  -- A") for _ in range(2)]
        self.last_readbacks: list[tuple[int, ...] | None] = [None, None]
        self.initialized = False
        self.suppress_scale = True
        self.knob_interaction = False
        self.knob_jobs: dict[int, str] = {}
        self.last_knob_send = {1: 0.0, 2: 0.0}
        self.prepared_channel: int | None = None
        self.pending_stop_channel: int | None = None
        self.steps: list[ProgramStep] = []
        self.program_active = False
        self.program_paused = False
        self.program_channel = 0
        self.program_index = -1
        self.program_loop = 0
        self.program_repeats = 1
        self.program_deadline = 0.0
        self.program_remaining = 0.0
        self.program_job: str | None = None
        self.program_kind = "steps"
        self.active_steps: list[ProgramStep] = []
        self.program_waiting_for_output = False
        self.program_start_deadline = 0.0
        self.manual_start_channel: int | None = None
        self.manual_start_deadline = 0.0
        self.stop_restore_job: str | None = None
        self.stop_restore_deadline = 0.0
        self.samples: deque[tuple[str, float, int, int, int, int, int]] = deque(maxlen=50000)
        self.warned_output_disconnect = False
        self.controls: list[ttk.Widget] = []
        self._build_ui()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f5f7f8")
        style.configure("TLabel", background="#f5f7f8", foreground="#233039", font=("Segoe UI", 10))
        style.configure("TButton", padding=(10, 6), font=("Segoe UI", 10))
        style.configure("Accent.TButton", background="#147d72", foreground="white")
        style.map("Accent.TButton", background=[("active", "#0d655d"), ("disabled", "#9aafac")])
        style.configure("Stop.TButton", background="#b84f44", foreground="white")
        style.map("Stop.TButton", background=[("active", "#963d34")])
        style.configure("TNotebook", background="#f5f7f8", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(15, 8), font=("Segoe UI", 10))
        style.configure("Treeview", rowheight=26, font=("Segoe UI", 10))
        style.configure("Header.TLabel", font=("Segoe UI", 17, "bold"), foreground="#172a30")
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        ttk.Label(outer, text="iMars D300  数字电源", style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(outer, textvariable=self.connected).grid(row=0, column=1, sticky="e")

        for channel in (0, 1):
            row = channel + 1
            radio = ttk.Radiobutton(outer, text=f"通道 {channel + 1}", variable=self.channel,
                                    value=channel, command=self.select_channel)
            radio.grid(row=row, column=0, sticky="w", pady=5)
            ttk.Label(outer, textvariable=self.measurements[channel], font=("Segoe UI", 13, "bold")).grid(
                row=row, column=1, sticky="w")
            ttk.Label(outer, textvariable=self.targets[channel]).grid(row=row, column=2, sticky="e")
            self.controls.append(radio)

        ttk.Separator(outer).grid(row=3, column=0, columnspan=3, sticky="ew", pady=10)
        tabs = ttk.Notebook(outer)
        tabs.grid(row=4, column=0, columnspan=3, sticky="nsew")
        outer.rowconfigure(4, weight=1)
        manual = ttk.Frame(tabs, padding=12)
        program = ttk.Frame(tabs, padding=12)
        waveform = ttk.Frame(tabs, padding=12)
        history = ttk.Frame(tabs, padding=12)
        tabs.add(manual, text="手动控制")
        tabs.add(program, text="步骤程序")
        tabs.add(waveform, text="波形")
        tabs.add(history, text="曲线与记录")
        self._build_manual(manual)
        self._build_program(program)
        self._build_waveform(waveform)
        self._build_history(history)
        ttk.Label(outer, textvariable=self.message, wraplength=720).grid(
            row=5, column=0, columnspan=3, sticky="ew", pady=(10, 0))

    def _build_manual(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        for row, (label, variable, scale_var, start, end, callback) in enumerate((
            ("电压  V", self.voltage, self.voltage_scale, 5, 29, self._voltage_changed),
            ("限流  A", self.current, self.current_scale, 0.1, 16, self._current_changed),
        )):
            ttk.Label(parent, text=label).grid(row=row * 2, column=0, sticky="w", pady=(12, 2))
            entry = ttk.Entry(parent, textvariable=variable, width=8, justify="right")
            entry.grid(row=row * 2, column=2, sticky="e")
            entry.bind("<Return>", lambda _event: self.apply_manual())
            slider = ttk.Scale(parent, from_=start, to=end, variable=scale_var, command=callback)
            slider.grid(row=row * 2 + 1, column=0, columnspan=3, sticky="ew", pady=(0, 14))
            slider.bind("<ButtonPress-1>", lambda _event: self._begin_knob())
            slider.bind("<ButtonRelease-1>", lambda _event: self._finish_knob())
            slider.bind("<KeyPress>", lambda _event: self._begin_knob())
            slider.bind("<KeyRelease>", lambda _event: self._finish_knob())
            self.controls.extend((entry, slider))

        buttons = ttk.Frame(parent)
        buttons.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        live = ttk.Checkbutton(parent, text="实时跟随滑块", variable=self.live_control,
                               command=self._live_changed)
        live.grid(row=5, column=0, columnspan=3, sticky="w", pady=(14, 0))
        self.controls.append(live)
        for text, command in (("应用设定", self.apply_manual), ("启动输出", self.start_output)):
            button = ttk.Button(buttons, text=text, command=command,
                                style="Accent.TButton" if text == "启动输出" else "TButton")
            button.pack(side="left", padx=(0, 8))
            self.controls.append(button)
        ttk.Button(buttons, text="停止输出", command=self.stop_output,
                   style="Stop.TButton").pack(side="left")

    def _build_program(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(parent, columns=("voltage", "current", "duration"),
                                  show="headings", height=7, selectmode="browse")
        for key, title, width in (("voltage", "电压 V", 120), ("current", "限流 A", 120),
                                  ("duration", "持续 s", 120)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="center")
        self.table.grid(row=0, column=0, columnspan=5, sticky="nsew")
        self.table.bind("<<TreeviewSelect>>", self._select_step)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=0, column=5, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)
        ttk.Label(parent, text="持续时间  s").grid(row=1, column=0, sticky="w", pady=(12, 6))
        duration_entry = ttk.Entry(parent, textvariable=self.duration, width=10)
        duration_entry.grid(row=1, column=1, sticky="w")
        self.controls.append(duration_entry)
        actions = (("添加", self.add_step), ("替换", self.replace_step), ("删除", self.delete_step),
                   ("上移", lambda: self.move_step(-1)), ("下移", lambda: self.move_step(1)))
        for index, (label, command) in enumerate(actions):
            button = ttk.Button(parent, text=label, command=command)
            button.grid(row=2, column=index, sticky="ew", padx=(0, 5), pady=4)
            self.controls.append(button)
        ttk.Label(parent, text="循环次数").grid(row=3, column=0, sticky="w", pady=8)
        repeat_entry = ttk.Spinbox(parent, from_=1, to=100, textvariable=self.repeats, width=8)
        repeat_entry.grid(row=3, column=1, sticky="w")
        self.controls.append(repeat_entry)
        for index, (label, command) in enumerate((("保存程序", self.save_program),
                                                  ("载入程序", self.load_program),
                                                  ("运行程序", self.start_program),
                                                  ("暂停 / 继续", self.pause_program),
                                                  ("停止程序", self.stop_program))):
            button = ttk.Button(parent, text=label, command=command)
            button.grid(row=4, column=index, sticky="ew", padx=(0, 5), pady=6)
            if index in (0, 1, 2):
                self.controls.append(button)
        ttk.Label(parent, textvariable=self.program_status).grid(row=5, column=0,
                                                                 columnspan=5, sticky="w", pady=(8, 0))

    def _build_waveform(self, parent: ttk.Frame) -> None:
        for column in range(4):
            parent.columnconfigure(column, weight=1)
        fields = (("波形", self.wave_mode), ("最低电压  V", self.wave_low),
                  ("最高电压  V", self.wave_high), ("限流  A", self.wave_current),
                  ("周期  s", self.wave_period), ("占空比  %", self.wave_duty),
                  ("循环次数", self.wave_cycles))
        for index, (label, variable) in enumerate(fields):
            row, pair = divmod(index, 2)
            column = pair * 2
            ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", pady=10)
            if index == 0:
                widget = ttk.Combobox(parent, textvariable=variable,
                                      values=("脉冲", "方波", "锯齿", "三角波", "正弦"),
                                      state="readonly", width=12)
            else:
                widget = ttk.Entry(parent, textvariable=variable, width=12)
            widget.grid(row=row, column=column + 1, sticky="w", padx=(0, 12))
            self.controls.append(widget)
        ttk.Label(parent, text="经 USB 逐点设定的近似波形；连续波形每周期 16 点，最低每点 0.25 秒。",
                  foreground="#5e6a70").grid(row=4, column=0, columnspan=4, sticky="w", pady=(8, 12))
        run = ttk.Button(parent, text="运行波形", command=self.start_waveform, style="Accent.TButton")
        run.grid(row=5, column=0, sticky="w")
        self.controls.append(run)
        ttk.Button(parent, text="暂停 / 继续", command=self.pause_program).grid(row=5, column=1, sticky="w")
        ttk.Button(parent, text="停止波形", command=self.stop_program,
                   style="Stop.TButton").grid(row=5, column=2, sticky="w")
        ttk.Label(parent, textvariable=self.wave_status).grid(row=6, column=0,
                                                               columnspan=4, sticky="w", pady=16)

    def _build_history(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        self.chart = tk.Canvas(parent, background="#18262b", highlightthickness=0,
                               height=330)
        self.chart.grid(row=0, column=0, columnspan=3, sticky="nsew")
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())
        ttk.Button(parent, text="导出 CSV", command=self.export_csv).grid(row=1, column=0,
                                                           sticky="w", pady=(12, 0))
        ttk.Button(parent, text="清空记录", command=self.clear_history).grid(row=1, column=1,
                                                             sticky="w", pady=(12, 0))
        ttk.Label(parent, text="绿色：电压    黄色：电流").grid(row=1, column=2,
                                                       sticky="e", pady=(12, 0))

    def _draw_chart(self) -> None:
        if not hasattr(self, "chart"):
            return
        canvas = self.chart
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 100 or height < 100:
            return
        left, right = 52, width - 20
        top, bottom = 28, height - 32
        middle = (top + bottom) / 2
        for section_top, section_bottom in ((top, middle - 12), (middle + 12, bottom)):
            for index in range(5):
                y = section_top + (section_bottom - section_top) * index / 4
                canvas.create_line(left, y, right, y, fill="#33464c", dash=(2, 4))
        canvas.create_text(14, top, text="V", anchor="nw", fill="#5bceb1",
                           font=("Segoe UI", 10, "bold"))
        canvas.create_text(14, middle + 12, text="A", anchor="nw", fill="#f4bf58",
                           font=("Segoe UI", 10, "bold"))
        visible = [sample for sample in reversed(self.samples)
                   if sample[2] == self.channel.get()][:300][::-1]
        if not visible:
            canvas.create_text(width / 2, height / 2, text="等待测量数据",
                               fill="#aab8bb", font=("Segoe UI", 11))
            return
        voltage_max = max(5.0, max(item[3] for item in visible) / 1000 * 1.15)
        current_max = max(0.5, max(item[4] for item in visible) / 1000 * 1.2)
        for maximum, section_top, section_bottom in ((voltage_max, top, middle - 12),
                                                      (current_max, middle + 12, bottom)):
            canvas.create_text(left - 7, section_top, text=f"{maximum:.1f}", anchor="e",
                               fill="#a8b7ba")
            canvas.create_text(left - 7, section_bottom, text="0", anchor="e", fill="#a8b7ba")
        count = len(visible)
        for field, maximum, section_top, section_bottom, color in (
            (3, voltage_max, top, middle - 12, "#5bceb1"),
            (4, current_max, middle + 12, bottom, "#f4bf58"),
        ):
            coordinates = []
            for index, sample in enumerate(visible):
                x = left + (right - left) * index / max(1, count - 1)
                y = section_bottom - (section_bottom - section_top) * sample[field] / 1000 / maximum
                coordinates.extend((x, y))
            if count > 1:
                canvas.create_line(*coordinates, fill=color, width=2, smooth=False)
            else:
                canvas.create_oval(coordinates[0] - 2, coordinates[1] - 2,
                                   coordinates[0] + 2, coordinates[1] + 2,
                                   fill=color, outline="")
        seconds = visible[-1][1] - visible[0][1]
        canvas.create_text(right, bottom + 12, text=f"最近 {seconds:.0f} s / {count} 点",
                           anchor="ne", fill="#a8b7ba")

    def export_csv(self) -> None:
        if not self.samples:
            self.message.set("暂无测量记录")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("time", "channel", "voltage_V", "current_A",
                                 "target_voltage_V", "current_limit_A"))
                for timestamp, _, channel, mv, ma, target_v, target_a in self.samples:
                    writer.writerow((timestamp, channel + 1, f"{mv / 1000:.3f}",
                                     f"{ma / 1000:.3f}", f"{target_v / 10:.1f}",
                                     f"{target_a / 1000:.1f}"))
            self.message.set(f"已导出 {len(self.samples)} 条测量记录")
        except OSError as error:
            self.message.set(f"导出失败：{error}")

    def clear_history(self) -> None:
        self.samples.clear()
        self._draw_chart()
        self.message.set("测量记录已清空")

    def connect(self) -> None:
        if self.device is not None:
            return
        identity = find_application()
        device = hid.device()
        device.open_path(identity["path"])
        self.device = device
        self.connected.set("已连接")

    def _read(self, channel: int) -> tuple[int, ...]:
        self.connect()
        return readback(self.device, channel)

    def poll(self) -> None:
        if not self.root.winfo_exists():
            return
        try:
            for channel in (0, 1):
                data = self._read(channel)
                self.last_readbacks[channel] = data
                measured_current, saved_voltage, saved_current, _, _, _, measured_voltage = data
                self.samples.append((datetime.now().astimezone().isoformat(timespec="milliseconds"),
                                     time.monotonic(), channel, measured_voltage, measured_current,
                                     saved_voltage, saved_current))
                self.measurements[channel].set(
                    f"{measured_voltage / 1000:.3f} V   {measured_current / 1000:.3f} A")
                self.targets[channel].set(
                    f"目标 {saved_voltage / 10:.1f} V  /  {saved_current / 1000:.1f} A")
            self.connected.set("已连接")
            self.warned_output_disconnect = False
            if self.manual_start_channel is not None:
                data = self.last_readbacks[self.manual_start_channel]
                if data is not None and (data[-1] >= 4500 or time.monotonic() >= self.manual_start_deadline):
                    self.manual_start_channel = None
            self._draw_chart()
            if not self.initialized:
                self._show_channel_targets()
                self.initialized = True
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            if self.device is not None:
                self.device.close()
                self.device = None
            self.connected.set("未连接")
            self.manual_start_channel = None
            was_high = any(data is not None and data[-1] >= 1500
                           for data in self.last_readbacks)
            if self.program_active:
                self._end_program(f"连接中断，输出可能仍在运行：{error}", stop=False)
            else:
                self.message.set(f"连接中断，输出可能仍在运行：{error}" if was_high else str(error))
            if was_high and not self.warned_output_disconnect:
                self.warned_output_disconnect = True
                messagebox.showwarning("设备连接中断", "USB 连接已中断，设备可能仍在输出。请在设备上确认并手动停止输出。")
        finally:
            self.root.after(700, self.poll)

    def _show_channel_targets(self) -> None:
        data = self.last_readbacks[self.channel.get()]
        if data is None:
            return
        self.suppress_scale = True
        self.voltage.set(f"{data[1] / 10:.1f}")
        self.current.set(f"{data[2] / 1000:.1f}")
        self.voltage_scale.set(data[1] / 10)
        self.current_scale.set(data[2] / 1000)
        self.suppress_scale = False

    def select_channel(self) -> None:
        self._cancel_knobs()
        self._show_channel_targets()
        self._draw_chart()

    def _schedule_knob(self, kind: int, value: int) -> None:
        if self.suppress_scale or not self.knob_interaction or not self.live_control.get() or self.program_active:
            return
        old = self.knob_jobs.pop(kind, None)
        if old is not None:
            self.root.after_cancel(old)
        channel = self.channel.get()
        delay_ms = max(0, round((self.last_knob_send[kind] + 0.25 - time.monotonic()) * 1000))
        self.knob_jobs[kind] = self.root.after(delay_ms,
                                               lambda: self._apply_knob(channel, kind, value))

    def _voltage_changed(self, raw: str) -> None:
        if self.suppress_scale:
            return
        value = max(50, min(290, round(float(raw) * 10)))
        self.voltage.set(f"{value / 10:.1f}")
        self._schedule_knob(1, value)

    def _current_changed(self, raw: str) -> None:
        if self.suppress_scale:
            return
        value = max(1, min(160, round(float(raw) * 10)))
        self.current.set(f"{value / 10:.1f}")
        self._schedule_knob(2, value)

    def _cancel_knobs(self) -> None:
        for job in self.knob_jobs.values():
            self.root.after_cancel(job)
        self.knob_jobs.clear()

    def _begin_knob(self) -> None:
        self.knob_interaction = True

    def _finish_knob(self) -> None:
        self.knob_interaction = False
        self._flush_knobs()

    def _flush_knobs(self) -> None:
        if not self.knob_jobs:
            return
        self._cancel_knobs()
        if self.live_control.get():
            self.apply_manual()

    def _live_changed(self) -> None:
        self._cancel_knobs()
        self.message.set("实时跟随已开启" if self.live_control.get() else "设定将在点击“应用设定”后生效")

    def _wait_for_low_voltage(self) -> None:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if all(self._read(index)[-1] < 1500 for index in (0, 1)):
                return
            time.sleep(0.1)
        raise TimeoutError("重启后电压未回落到 1.5 V 以下")

    def _return_home_if_needed(self, channel: int) -> None:
        self.connect()
        operations = [self._read(index)[5] for index in (0, 1)]
        selected = ui_state(self.device)[-1]
        if self.pending_stop_channel is None and (
            operations == [0x00000100, 0x00000100]
            or selected == channel and operations[channel] == POWER_OPERATION
        ):
            return
        if any(self._read(index)[-1] >= 1500 for index in (0, 1)):
            raise RuntimeError("另一路电压尚未回落，不能切换通道")
        self.device.close()
        self.device = None
        enter_bootloader()
        run_app()
        self.pending_stop_channel = None
        self.prepared_channel = None
        self.connect()
        self._wait_for_low_voltage()

    def _ensure_mode(self, channel: int) -> None:
        if self._read(channel)[5] == POWER_OPERATION and self.pending_stop_channel is None:
            return
        self._return_home_if_needed(channel)
        enter_power(self.device, channel)
        self.prepared_channel = channel

    def _send_target(self, channel: int, kind: int, value: int) -> None:
        answer = request(self.device, struct.pack("<BBBBH", 0x70, channel, kind, 0, value))
        if answer != b"\x70":
            raise RuntimeError(f"设备拒绝设定：{answer.hex(' ')}")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            data = self._read(channel)
            if (data[3] == value * 100 if kind == 1 else data[2] == value * 100):
                return
            time.sleep(0.05)
        raise RuntimeError("设定后回读未确认")

    def _apply_values(self, channel: int, voltage: int, current: int) -> None:
        self._ensure_mode(channel)
        data = self._read(channel)
        if data[3] != voltage * 100:
            self._send_target(channel, 1, voltage)
        if data[2] != current * 100:
            self._send_target(channel, 2, current)

    def _apply_knob(self, channel: int, kind: int, value: int) -> None:
        self.knob_jobs.pop(kind, None)
        if channel != self.channel.get() or self.program_active or not self.live_control.get():
            return
        try:
            self._ensure_mode(channel)
            self._send_target(channel, kind, value)
            self.last_knob_send[kind] = time.monotonic()
            self.message.set(f"通道 {channel + 1}：{'电压' if kind == 1 else '限流'}设为 {value / 10:.1f}")
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            self.message.set(str(error))

    def apply_manual(self) -> None:
        if self.program_active:
            return
        self._cancel_knobs()
        try:
            voltage = units(self.voltage.get(), 50, 290, "电压")
            current = units(self.current.get(), 1, 160, "限流")
            self._apply_values(self.channel.get(), voltage, current)
            self.suppress_scale = True
            self.voltage_scale.set(voltage / 10)
            self.current_scale.set(current / 10)
            self.suppress_scale = False
            self.message.set(f"通道 {self.channel.get() + 1} 设定已确认")
        except (ValueError, OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    def start_output(self) -> None:
        if self.program_active:
            return
        if self.stop_restore_job is not None:
            self.message.set("停止后的页面恢复尚未完成")
            return
        if self.manual_start_channel == self.channel.get():
            self.message.set("启动命令已发送，正在等待输出升压")
            return
        self._cancel_knobs()
        try:
            channel = self.channel.get()
            voltage = units(self.voltage.get(), 50, 290, "电压")
            current = units(self.current.get(), 1, 160, "限流")
            self._return_home_if_needed(channel)
            if self._read(channel)[-1] >= 1500:
                self._apply_values(channel, voltage, current)
                self.message.set("输出已运行，设定值已更新")
                return
            set_output(self.device, channel, True, voltage_units=voltage,
                       current_units=current, wait=False)
            self.prepared_channel = channel
            self.manual_start_channel = channel
            self.manual_start_deadline = time.monotonic() + 12
            self.message.set(f"通道 {channel + 1} 启动命令已接受")
        except (ValueError, OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    def _send_stop(self, channel: int) -> None:
        self.connect()
        set_output(self.device, channel, False, wait=False)
        self.manual_start_channel = None
        self.pending_stop_channel = channel

    def _schedule_stop_restore(self) -> None:
        if self.stop_restore_job is not None:
            self.root.after_cancel(self.stop_restore_job)
        self.stop_restore_deadline = time.monotonic() + 10
        self.stop_restore_job = self.root.after(450, self._restore_after_stop)

    def _restore_after_stop(self) -> None:
        self.stop_restore_job = None
        channel = self.pending_stop_channel
        if channel is None:
            return
        try:
            voltages = [self._read(index)[-1] for index in (0, 1)]
            operation = self._read(channel)[5]
            if voltages[channel] >= 1500 or operation == POWER_OPERATION:
                if time.monotonic() >= self.stop_restore_deadline:
                    raise TimeoutError("停止后电压或设备状态未回落")
                self.stop_restore_job = self.root.after(250, self._restore_after_stop)
                return
            if voltages[1 - channel] >= 1500:
                self.message.set("已停止；另一路正在输出，暂不重启恢复页面")
                return
            self.message.set(f"通道 {channel + 1} 已停止，设备正在重连并恢复数字电源页面")
            self.root.update_idletasks()
            self.device.close()
            self.device = None
            enter_bootloader()
            run_app()
            self.connect()
            self._wait_for_low_voltage()
            self.pending_stop_channel = None
            self.prepared_channel = None
            enter_power(self.device, channel)
            self.prepared_channel = channel
            self.message.set(f"通道 {channel + 1} 已停止，数字电源页面已恢复")
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            self.message.set(f"已发送停止命令；页面恢复失败：{error}")

    def stop_output(self) -> None:
        if self.program_active:
            self._end_program("程序已停止", stop=True)
            return
        try:
            channel = self.channel.get()
            self._send_stop(channel)
            self._schedule_stop_restore()
            self.message.set(f"通道 {channel + 1} 停止命令已接受，设备将短暂重连以恢复数字电源页面")
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            self.message.set(str(error))

    def _selected_index(self) -> int | None:
        selection = self.table.selection()
        return int(selection[0]) if selection else None

    def _refresh_steps(self, selected: int | None = None) -> None:
        self.table.delete(*self.table.get_children())
        for index, step in enumerate(self.steps):
            self.table.insert("", "end", iid=str(index), values=(
                f"{step.voltage / 10:.1f}", f"{step.current / 10:.1f}",
                f"{step.duration_ms / 1000:.1f}"))
        if selected is not None and 0 <= selected < len(self.steps):
            self.table.selection_set(str(selected))
            self.table.see(str(selected))

    def _select_step(self, _event: tk.Event) -> None:
        index = self._selected_index()
        if index is None or self.program_active:
            return
        step = self.steps[index]
        self.suppress_scale = True
        self.voltage.set(f"{step.voltage / 10:.1f}")
        self.current.set(f"{step.current / 10:.1f}")
        self.voltage_scale.set(step.voltage / 10)
        self.current_scale.set(step.current / 10)
        self.suppress_scale = False
        self.duration.set(f"{step.duration_ms / 1000:.1f}")

    def _form_step(self) -> ProgramStep:
        voltage = units(self.voltage.get(), 50, 290, "电压")
        current = units(self.current.get(), 1, 160, "限流")
        try:
            duration = Decimal(self.duration.get()) * 1000
        except InvalidOperation as error:
            raise ValueError("持续时间不是数字") from error
        if duration != duration.to_integral_value() or not 500 <= duration <= 3_600_000:
            raise ValueError("持续时间需在 0.5 至 3600 秒之间")
        return ProgramStep(voltage, current, int(duration))

    def add_step(self) -> None:
        if self.program_active:
            return
        try:
            self.steps.append(self._form_step())
            self._refresh_steps(len(self.steps) - 1)
        except ValueError as error:
            self.message.set(str(error))

    def replace_step(self) -> None:
        if self.program_active:
            return
        index = self._selected_index()
        if index is None:
            self.message.set("请先选择一个步骤")
            return
        try:
            self.steps[index] = self._form_step()
            self._refresh_steps(index)
        except ValueError as error:
            self.message.set(str(error))

    def delete_step(self) -> None:
        if self.program_active:
            return
        index = self._selected_index()
        if index is not None:
            self.steps.pop(index)
            self._refresh_steps(min(index, len(self.steps) - 1))

    def move_step(self, direction: int) -> None:
        if self.program_active:
            return
        index = self._selected_index()
        if index is None or not 0 <= index + direction < len(self.steps):
            return
        self.steps[index], self.steps[index + direction] = self.steps[index + direction], self.steps[index]
        self._refresh_steps(index + direction)

    def save_program(self) -> None:
        if not self.steps:
            self.message.set("程序中还没有步骤")
            return
        try:
            repeats = int(self.repeats.get())
            if not 1 <= repeats <= 100:
                raise ValueError("循环次数需在 1 至 100 之间")
        except ValueError as error:
            self.message.set(str(error))
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("D300 程序", "*.json")])
        if not path:
            return
        payload = {"format": "imars-d300-program-v1", "repeats": repeats,
                   "steps": [step.__dict__ for step in self.steps]}
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.message.set("程序已保存")

    def load_program(self) -> None:
        if self.program_active:
            return
        path = filedialog.askopenfilename(filetypes=[("D300 程序", "*.json")])
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if payload.get("format") != "imars-d300-program-v1":
                raise ValueError("程序文件格式不匹配")
            steps = [ProgramStep(**item) for item in payload["steps"]]
            if not steps or any(not 50 <= step.voltage <= 290 or not 1 <= step.current <= 160 or
                                not 500 <= step.duration_ms <= 3_600_000 for step in steps):
                raise ValueError("程序步骤超出范围")
            repeats = int(payload["repeats"])
            if not 1 <= repeats <= 100:
                raise ValueError("循环次数超出范围")
            self.steps = steps
            self.repeats.set(str(repeats))
            self._refresh_steps(0)
            self.message.set("程序已载入")
        except (OSError, KeyError, TypeError, ValueError) as error:
            self.message.set(f"载入失败：{error}")

    def _lock_controls(self, locked: bool) -> None:
        for widget in self.controls:
            restored = "readonly" if isinstance(widget, ttk.Combobox) else "normal"
            widget.configure(state="disabled" if locked else restored)

    def start_program(self) -> None:
        if self.program_active:
            return
        if not self.steps:
            self.message.set("请先添加程序步骤")
            return
        self.active_steps = list(self.steps)
        self.program_kind = "steps"
        self._begin_program()

    def start_waveform(self) -> None:
        if self.program_active:
            return
        try:
            low = units(self.wave_low.get(), 50, 290, "最低电压")
            high = units(self.wave_high.get(), 50, 290, "最高电压")
            current = units(self.wave_current.get(), 1, 160, "限流")
            period_ms = int(Decimal(self.wave_period.get()) * 1000)
            duty = int(self.wave_duty.get())
            if not 1 <= duty <= 99:
                raise ValueError("占空比需在 1 至 99% 之间")
            self.active_steps = waveform_steps(self.wave_mode.get(), low, high,
                                               current, period_ms, duty)
            self.program_kind = "wave"
            self.program_repeats = int(self.wave_cycles.get())
            if not 1 <= self.program_repeats <= 100:
                raise ValueError("循环次数需在 1 至 100 之间")
            self._begin_program()
        except (InvalidOperation, ValueError) as error:
            self.message.set(str(error))

    def _begin_program(self) -> None:
        if self.stop_restore_job is not None:
            self.message.set("停止后的页面恢复尚未完成")
            return
        try:
            repeats = (int(self.repeats.get()) if self.program_kind == "steps"
                       else self.program_repeats)
            if not 1 <= repeats <= 100:
                raise ValueError("循环次数需在 1 至 100 之间")
            self.program_channel = self.channel.get()
            self.program_repeats = repeats
            self.program_loop = 1
            self.program_index = -1
            self.program_active = True
            self.program_paused = False
            self.program_waiting_for_output = False
            self._cancel_knobs()
            self._lock_controls(True)
            self._next_step()
        except (ValueError, OSError, RuntimeError, TimeoutError) as error:
            self._end_program(f"程序启动失败：{error}", stop=True)

    def _next_step(self) -> None:
        self.program_index += 1
        if self.program_index >= len(self.active_steps):
            self.program_loop += 1
            self.program_index = 0
        if self.program_loop > self.program_repeats:
            self._end_program("程序已完成，停止命令已发送", stop=True)
            return
        step = self.active_steps[self.program_index]
        channel = self.program_channel
        first_step = self.program_loop == 1 and self.program_index == 0
        try:
            measured = self._read(channel)[-1]
            if first_step and measured < 1500:
                self._return_home_if_needed(channel)
                set_output(self.device, channel, True, voltage_units=step.voltage,
                           current_units=step.current, wait=False)
                self.prepared_channel = channel
                self.program_waiting_for_output = True
                self.program_start_deadline = time.monotonic() + 12
            else:
                if measured < 1500:
                    raise RuntimeError("输出在程序运行期间中断")
                self._apply_values(channel, step.voltage, step.current)
            self.suppress_scale = True
            self.voltage.set(f"{step.voltage / 10:.1f}")
            self.current.set(f"{step.current / 10:.1f}")
            self.voltage_scale.set(step.voltage / 10)
            self.current_scale.set(step.current / 10)
            self.suppress_scale = False
            if not self.program_waiting_for_output:
                duration = step.duration_ms / 1000
                if self.program_kind == "wave" and not first_step:
                    self.program_deadline = max(self.program_deadline + duration,
                                                time.monotonic() + 0.25)
                else:
                    self.program_deadline = time.monotonic() + duration
            self._program_tick()
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            self._end_program(f"程序中断：{error}", stop=True)

    def _program_tick(self) -> None:
        if not self.program_active or self.program_paused:
            return
        self.program_job = None
        if self.program_waiting_for_output:
            try:
                measured = self._read(self.program_channel)[-1]
                step = self.active_steps[self.program_index]
                if measured >= max(4500, step.voltage * 100 - 1000):
                    self.program_waiting_for_output = False
                    self.program_deadline = time.monotonic() + step.duration_ms / 1000
                elif time.monotonic() >= self.program_start_deadline:
                    raise TimeoutError("启动后电压未达到设定值")
                else:
                    status = f"通道 {self.program_channel + 1} 正在启动输出"
                    self.program_status.set(status)
                    if self.program_kind == "wave":
                        self.wave_status.set(status)
                    self.program_job = self.root.after(200, self._program_tick)
                    return
            except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                self._end_program(f"程序启动失败：{error}", stop=True)
                return
        remaining = self.program_deadline - time.monotonic()
        self.program_status.set(
            f"通道 {self.program_channel + 1}  循环 {self.program_loop}/{self.program_repeats}  "
            f"步骤 {self.program_index + 1}/{len(self.active_steps)}  剩余 {max(0, remaining):.1f} s")
        if self.program_kind == "wave":
            self.wave_status.set(self.program_status.get())
        if remaining <= 0:
            self._next_step()
        else:
            self.program_job = self.root.after(min(200, max(20, int(remaining * 1000))), self._program_tick)

    def pause_program(self) -> None:
        if not self.program_active:
            return
        if self.program_paused:
            self.program_paused = False
            if self.program_waiting_for_output:
                self.program_start_deadline = time.monotonic() + 12
            else:
                self.program_deadline = time.monotonic() + self.program_remaining
            self._program_tick()
        else:
            if not self.program_waiting_for_output:
                self.program_remaining = max(0, self.program_deadline - time.monotonic())
            self.program_paused = True
            if self.program_job is not None:
                self.root.after_cancel(self.program_job)
                self.program_job = None
            self.program_status.set("已暂停，输出保持当前设定")
            if self.program_kind == "wave":
                self.wave_status.set("已暂停，输出保持当前设定")

    def stop_program(self) -> None:
        if self.program_active:
            self._end_program("程序已停止", stop=True)

    def _end_program(self, message: str, *, stop: bool) -> None:
        if self.program_job is not None:
            self.root.after_cancel(self.program_job)
            self.program_job = None
        was_active = self.program_active
        self.program_active = False
        self.program_paused = False
        self.program_waiting_for_output = False
        self._lock_controls(False)
        self.program_status.set("就绪")
        self.wave_status.set("就绪")
        if stop and was_active:
            try:
                self._send_stop(self.program_channel)
                if self.root.winfo_exists():
                    self._schedule_stop_restore()
            except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                message = f"{message}；停止命令失败：{error}"
        self.message.set(message)

    def close(self) -> None:
        self._cancel_knobs()
        if self.program_active:
            self._end_program("", stop=True)
        if self.device is not None:
            self.device.close()
        if self.stop_restore_job is not None:
            self.root.after_cancel(self.stop_restore_job)
        self.root.destroy()


def main() -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    mutex = kernel.CreateMutexW(None, False, "Local\\iMars_D300_Power_App")
    if not mutex:
        raise OSError("无法创建应用锁")
    try:
        if ctypes.get_last_error() == 183:
            messagebox.showinfo("iMars D300", "数字电源应用已经运行")
            return
        if "--self-test" in sys.argv:
            device = hid.device()
            device.open_path(find_application()["path"])
            try:
                readback(device, 0)
                readback(device, 1)
            finally:
                device.close()
            return
        root = tk.Tk()
        D300App(root)
        root.mainloop()
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    main()
