"""Desktop panel for the verified D300 application HID commands."""

from __future__ import annotations

import struct
import time
import tkinter as tk
from decimal import Decimal, InvalidOperation
from tkinter import ttk

import hid

from imars_flash import exchange
from imars_pc import find_application
from imars_power_command import enter_power, set_output as send_output
from imars_power_command import ui_state
from imars_enter_bootloader import main as enter_bootloader
from imars_run_app import main as run_app
from imars_upgrade_protocol import frame


class PowerPanel:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("iMars D300 控制台")
        self.device = None
        self.channel = tk.IntVar(value=0)
        self.voltage = tk.StringVar(value="25.5")
        self.current = tk.StringVar(value="1.0")
        self.targets_loaded = False
        self.pending_stop_channel: int | None = None
        self.prepared_channel: int | None = None
        self.connection = tk.StringVar(value="正在连接…")
        self.message = tk.StringVar(value="")
        self.status_labels = [tk.StringVar(value="等待回读…") for _ in range(2)]

        outer = ttk.Frame(root, padding=16)
        outer.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        ttk.Label(outer, textvariable=self.connection).grid(row=0, column=0, columnspan=4, sticky="w")
        for index in (0, 1):
            ttk.Radiobutton(
                outer, text=f"通道 {index + 1}", variable=self.channel, value=index,
                command=self.select_channel,
            ).grid(row=1 + index, column=0, sticky="w", pady=4)
            ttk.Label(outer, textvariable=self.status_labels[index]).grid(
                row=1 + index, column=1, columnspan=3, sticky="w"
            )

        ttk.Separator(outer).grid(row=3, column=0, columnspan=4, sticky="ew", pady=10)
        ttk.Label(outer, text="目标电压 (V)").grid(row=4, column=0, sticky="w")
        ttk.Entry(outer, textvariable=self.voltage, width=10).grid(row=4, column=1)
        ttk.Button(outer, text="设定电压", command=lambda: self.set_target(2)).grid(row=4, column=2)
        ttk.Label(outer, text="目标电流 (A)").grid(row=5, column=0, sticky="w", pady=8)
        ttk.Entry(outer, textvariable=self.current, width=10).grid(row=5, column=1)
        ttk.Button(outer, text="设定电流", command=lambda: self.set_target(3)).grid(row=5, column=2)

        ttk.Button(outer, text="进入数字电源", command=self.enter_mode).grid(row=6, column=0)
        ttk.Button(outer, text="启动输出", command=lambda: self.set_output(True)).grid(row=6, column=1)
        ttk.Button(outer, text="停止输出", command=lambda: self.set_output(False)).grid(row=6, column=2)
        ttk.Label(outer, textvariable=self.message, wraplength=560).grid(
            row=7, column=0, columnspan=4, sticky="w", pady=(14, 0)
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def connect(self) -> None:
        if self.device is not None:
            return
        identity = find_application()
        self.device = hid.device()
        self.device.open_path(identity["path"])
        self.connection.set(f"已连接：{identity.get('serial_number', '')}")

    def request(self, payload: bytes, expected: int | None = None) -> bytes:
        self.connect()
        response = exchange(self.device, frame(0x11, 0x20, payload))
        if expected is not None and response[:1] != bytes((expected,)):
            raise RuntimeError(f"设备拒绝：{response.hex(' ')}")
        return response

    def read_status(self, channel: int) -> tuple[int, int]:
        response = self.request(bytes((0x51, channel, 0, 0)), 0x51)
        if len(response) != 44 or response[1] != channel:
            raise RuntimeError(f"状态回读格式错误：{response.hex(' ')}")
        return struct.unpack_from("<I", response, 4)[0], struct.unpack_from("<I", response, 12)[0]

    def read_targets(self, channel: int) -> bytes:
        response = self.request(bytes((0x6D, channel, 0, 0)), 0x6D)
        if len(response) != 20 or response[1] != channel:
            raise RuntimeError(f"目标回读格式错误：{response.hex(' ')}")
        return response

    def read_runtime_state(self, channel: int) -> int:
        response = self.request(bytes((0x71, channel, 0, 0)), 0x71)
        if len(response) != 26 or response[1] != channel:
            raise RuntimeError(f"运行状态回读格式错误：{response.hex(' ')}")
        return struct.unpack_from("<I", response, 2)[0]

    def select_channel(self) -> None:
        try:
            target = self.read_targets(self.channel.get())
            saved_voltage, saved_current = struct.unpack_from("<HH", target, 2)
            self.voltage.set(f"{saved_voltage / 10:.1f}")
            self.current.set(f"{saved_current / 1000:.1f}")
            self.targets_loaded = True
        except (OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    def poll(self) -> None:
        try:
            saved = None
            for channel in (0, 1):
                measured_voltage, measured_current = self.read_status(channel)
                target = self.read_targets(channel)
                saved_voltage, saved_current = struct.unpack_from("<HH", target, 2)
                if channel == self.channel.get():
                    saved = saved_voltage, saved_current
                self.status_labels[channel].set(
                    f"测量 {measured_voltage / 1000:.3f} V / {measured_current / 1000:.3f} A   "
                    f"目标 {saved_voltage / 10:.1f} V / {saved_current / 1000:.1f} A"
                )
            if saved is not None and not self.targets_loaded:
                self.voltage.set(f"{saved[0] / 10:.1f}")
                self.current.set(f"{saved[1] / 1000:.1f}")
                self.targets_loaded = True
        except (OSError, RuntimeError, TimeoutError) as error:
            if self.device is not None:
                self.device.close()
                self.device = None
            self.connection.set("设备未连接")
            self.message.set(str(error))
        finally:
            self.root.after(1000, self.poll)

    def return_home_after_stop(self, channel: int) -> None:
        self.connect()
        if self.pending_stop_channel is None and self.prepared_channel in (None, channel):
            return
        if any(self.read_status(channel)[0] >= 1500 for channel in (0, 1)):
            raise RuntimeError("通道电压尚未回落，不能切换页面")
        self.device.close()
        self.device = None
        enter_bootloader()
        run_app()
        self.pending_stop_channel = None
        self.prepared_channel = None
        self.connect()

    def enter_mode(self) -> None:
        try:
            channel = self.channel.get()
            self.return_home_after_stop(channel)
            enter_power(self.device, channel)
            self.prepared_channel = channel
            self.message.set(f"通道 {channel + 1} 已进入数字电源")
        except (OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    def set_target(self, kind: int) -> None:
        channel = self.channel.get()
        raw = self.voltage.get() if kind == 2 else self.current.get()
        try:
            value = Decimal(raw)
            units = value * 10
            minimum, maximum = (Decimal("5"), Decimal("29")) if kind == 2 else (
                Decimal("0.1"), Decimal("16")
            )
            if not minimum <= value <= maximum or units != units.to_integral_value():
                raise ValueError("超出范围或不是 0.1 的整数倍")
            self.return_home_after_stop(channel)
            enter_power(self.device, channel)
            self.prepared_channel = channel
            target = self.read_targets(channel)
            operation = struct.unpack_from("<I", target, 16)[0]
            if operation != 0x01000105:
                raise RuntimeError("数字电源模式未就绪")
            command = 0x70
            payload = struct.pack("<BBBBH", command, channel, kind - 1, 0, int(units))
            response = self.request(payload)
            if response != bytes((command,)):
                raise RuntimeError(f"固件拒绝设定：{response.hex(' ')}")
            deadline = time.monotonic() + 1
            matched = False
            while time.monotonic() < deadline:
                target = self.read_targets(channel)
                saved_voltage, saved_current, running_voltage, running_current = struct.unpack_from(
                    "<HHII", target, 2
                )
                matched = (
                    saved_voltage == int(units) and running_voltage == int(units) * 100
                    if kind == 2
                    else saved_current == int(units) * 100
                )
                if matched:
                    break
                time.sleep(0.05)
            if not matched:
                raise RuntimeError("设定后回读不一致")
            self.message.set(f"通道 {channel + 1} 目标已设定 {value} {'V' if kind == 2 else 'A'}")
        except (InvalidOperation, ValueError, OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    def set_output(self, enabled: bool) -> None:
        channel = self.channel.get()
        try:
            if enabled:
                voltage = self.parse_target(self.voltage.get(), Decimal("5"), Decimal("29"))
                current = self.parse_target(self.current.get(), Decimal("0.1"), Decimal("16"))
                self.return_home_after_stop(channel)
                send_output(self.device, channel, True, voltage_units=voltage, current_units=current, wait=False)
                self.prepared_channel = channel
            else:
                send_output(self.device, channel, False, wait=False)
                self.pending_stop_channel = channel
            self.message.set(f"通道 {channel + 1} 已发送{'启动' if enabled else '停止'}命令")
        except (InvalidOperation, ValueError, OSError, RuntimeError, TimeoutError) as error:
            self.message.set(str(error))

    @staticmethod
    def parse_target(raw: str, minimum: Decimal, maximum: Decimal) -> int:
        value = Decimal(raw)
        units = value * 10
        if not minimum <= value <= maximum or units != units.to_integral_value():
            raise ValueError("设定值超出范围或不是 0.1 的整数倍")
        return int(units)

    def close(self) -> None:
        if self.device is not None:
            self.device.close()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    PowerPanel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
