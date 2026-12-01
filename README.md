# iMars D300 数字电源可编程控制改造

[![Tests](https://github.com/Tommy-CJ/imars-d300-digital-power/actions/workflows/ci.yml/badge.svg)](https://github.com/Tommy-CJ/imars-d300-digital-power/actions/workflows/ci.yml)

面向 **iMars D300 双路数字电源**的 USB HID 逆向、固件补丁与 Windows 上位机。项目把只在设备菜单中可用的电压、限流、启停和页面操作，整理成可脚本化、可自动化的控制接口。

> **状态：实验性研究项目。** 已在 50 Ω 恒阻负载下验证双通道启停、运行中 0.1 V / 0.1 A 设定、步骤程序和近似波形；尚未完成短路、过载、长期运行与 USB 失联关断验证。本项目不是厂商官方固件或产品。

## 核心成果

| 模块 | 成果 |
| --- | --- |
| 固件校验 | 查明引导器使用 **32 位字累加和**，不是 CRC；修复字段位于镜像 `+0x20` |
| 升级协议 | 重建五字节 `A5` 同步头、长度、16 位字节和校验与分块写入流程 |
| 通信协议 | 确认 `0x51` / `0x6D` 回读和 `0x70` / `0x72` / `0x73` / `0x74` / `0x75` 控制命令 |
| 固件改造 | 通过原厂 UI 事件队列接入启停，避免从 USB 任务直接调用 UI 函数 |
| 上位机 | 双通道监测、设定、启停、步骤程序、五类近似波形、曲线与 CSV |
| 自动化 | 单行 JSON CLI，支持 `status/enter/set/start/stop/cycle/program` |
| 验证 | 432 行实测曲线留档；最高 15.018 V / 0.377 A；双路停止后约 0.49 V / 0 A |

## 为什么逆向固件会被引导器拒绝？

最常见原因不是固件内容本身，而是 **完整性字段没有按设备的“字和”规则重算**。

原厂三个有效镜像都满足：

```text
image[0x20:0x24] = sum(le32(image[i:i+4]) for i != 0x20) mod 2^32
```

也就是说，`+0x20` 是 32 位小端字累加和，计算时需要先把该字段本身清零。早期候选按 CRC32、CRC32C 或硬件 CRC 修补，设备返回 `0xB3`；改为字和并在单字节探针上实测后，引导器接受写入并成功启动。

工具：[`src/fix_imars_image_checksum.py`](src/fix_imars_image_checksum.py)
详见：[`docs/reverse-engineering.md`](docs/reverse-engineering.md)

## 架构

![系统架构](docs/assets/architecture.svg)

```text
Desktop App / JSON CLI
        │  USB HID 28E9:0189
        ▼
D300 application + USB/UI hooks
        │  0xF0..0xF3 internal UI events
        ▼
Original setpoint / start / stop / page callbacks
```

## 下载

GitHub Releases 提供本项目源码构建的 `iMars_D300_Power.exe` 与 `iMars_D300_CLI.exe`。Release 不包含厂商固件或修改后的固件镜像。

## 快速开始

要求：Windows 10/11、Python 3.13、已安装本项目的运行控制固件，并且同一时间只运行一个 D300 USB 客户端。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:PYTHONPATH = "$PWD\src"
python .\src\imars_power_cli.py status
python .\src\imars_power_cli.py start --channel 1 --voltage 9.9 --current 1.0
python .\src\imars_power_cli.py stop --channel 1
```

桌面应用：

```powershell
$env:PYTHONPATH = "$PWD\src"
python .\src\imars_power_app.py
```

步骤程序示例：[`examples/power_steps.json`](examples/power_steps.json)

```powershell
python .\src\imars_power_cli.py program --channel 1 --file .\examples\power_steps.json --repeat 1
```

## 固件构建

仓库 **不包含**厂商升级 EXE、原厂应用区镜像、修改后镜像、反汇编或 USB 抓包，以避免再分发第三方固件。构建补丁时需自行准备对应版本的 `0x08004000` 应用区镜像。

```powershell
python .\src\fix_imars_image_checksum.py .\vendor\imars_d300_app_08004000.bin .\vendor\imars_d300_app_checksummed.bin
python .\src\build_patched_firmware.py --runtime-control --source .\vendor\imars_d300_app_checksummed.bin
```

构建还需要 `arm-none-eabi-as` 与 `arm-none-eabi-ld`。输出目录默认是 `build/`。具体地址、输入约束与刷写边界见：

- [`docs/firmware-patching.md`](docs/firmware-patching.md)
- [`firmware/README.md`](firmware/README.md)
- [`docs/protocol.md`](docs/protocol.md)

## 验证范围

![波形实测摘要](docs/assets/waveform-summary.png)

- 50 Ω 电子恒阻负载：通道 1 在 10.0 → 9.9 → 10.0 V、1.0 → 1.1 → 1.0 A 往返成功。
- 空载：双通道自动进入数字电源页、启动和停止成功。
- 波形：5–6 V、9–10 V 正弦单周期及 9–10 V、8 秒单周期完成。
- 数据：通道 1 最高 15.018 V / 0.377 A，通道 2 约 0.49 V / 0 A；采样约 0.7 秒，不足以证明瞬时精度或纹波。

完整记录见 [`docs/verification.md`](docs/verification.md) 和 [`data/waveform_2026-11-27.csv`](data/waveform_2026-11-27.csv)。

## 安全边界

- 这是通过逐点 USB 设定形成的**近似波形**，不是高速函数发生器，最低电压仍为 5.0 V。
- `0x51` 的某个字段曾被误判为“输出使能”；后续确认它是电流测量值。现上位机只把实测电压作为辅助判断，不宣称可靠的输出使能反馈。
- USB 失联、程序崩溃或通信超时后，设备可能继续输出。自动化程序必须保留设备侧独立关断手段。
- 关闭窗口不会自动停止手动输出。应先停止并确认两路电压回落。
- 长期运行、保护锁存、短路、高功率边界和异常恢复尚未系统验证。

## 仓库结构

```text
src/                上位机、CLI、协议、刷写与固件补丁源码
firmware/hooks/     ARM Thumb 汇编钩子
tests/              离线回归测试
docs/               逆向、协议、构建、验证与历史记录
data/               脱敏实测数据
examples/           CLI 步骤程序示例
vendor/             用户自行放置厂商镜像，已被 .gitignore 排除
```

## 资产与商标

iMars、D300 及相关商标归其权利人所有。本仓库只保存独立编写的工具、实验记录和公开可复现说明，不包含厂商安装包或固件二进制。代码以 MIT License 发布；文档中的事实性逆向结论不构成对第三方固件的再授权。

## License

[MIT](LICENSE)
