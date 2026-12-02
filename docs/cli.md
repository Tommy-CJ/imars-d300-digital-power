# JSON 命令行

源码入口：[`../src/imars_power_cli.py`](../src/imars_power_cli.py)

```powershell
$env:PYTHONPATH = "$PWD\src"
python .\src\imars_power_cli.py status
```

也可在 `build.ps1 -CliOnly` 后使用 `dist/iMars_D300_CLI.exe`。设备需运行本项目支持的运行控制固件。CLI 与桌面应用共用单实例锁；使用前关闭桌面应用和其他 D300 USB 工具。

## 命令

```powershell
.\iMars_D300_CLI.exe status
.\iMars_D300_CLI.exe enter --channel 1
.\iMars_D300_CLI.exe set --channel 1 --voltage 9.9 --current 1.0
.\iMars_D300_CLI.exe start --channel 1 --voltage 9.9 --current 1.0
.\iMars_D300_CLI.exe stop --channel 1
.\iMars_D300_CLI.exe cycle --channel 1 --voltage 9.9 --current 1.0 --seconds 5
.\iMars_D300_CLI.exe program --channel 1 --file .\examples\power_steps.json --repeat 2
```

- `status`：只读两路。
- `monitor --count 120 --interval 0.5`：用同一个 HID 连接定时读取两路，每次输出一行 JSON。通信失败时退出并报告错误。
- `enter`：处理页面切换并进入指定通道。
- 应用重启后，CLI 会在等待窗口内重新连接并确认两路遥测。Windows 枚举成功但设备始终不响应时，返回 `hid_runtime_not_ready`，本次流程在进入数字电源页前中止。
- `set`：可只给电压或限流，适用于输出关闭或运行中；写入后回读确认。
- `start`：必须同时给电压和限流。启动前确认目标值，启动后确认实测电压升起且运行限流匹配。启动已发送而确认失败时，CLI 会尝试停止输出。运行限流同步需要与本版 CLI 配套的运行控制固件。
- `start` 确认期间遇到可恢复的 HID 错误时，只重连一次并继续回读，避免重复启动。成功响应以 `start_readback_reconnected` 记录是否发生重连。启动应答或回读最终失败时，JSON 的 `failure_stage` 区分 `start_acknowledgment` 和 `start_readback`。关断无法确认时，`stop_error` 单独保留错误，并返回 `output_may_still_be_on: true`。
- `stop`：发送停止并等待低电压。
- `cycle`：启动、保持并停止。
- `program`：一个进程执行 JSON 步骤，仅在本进程确实发出启动命令后，于退出时尝试停止。

## 步骤 JSON

```json
{"steps":[{"voltage":9.0,"current":1.0,"seconds":2},{"voltage":10.0,"current":1.0,"seconds":2}]}
```

每步至少 0.5 秒，最多 1000 步，可重复 1–100 次，计划总时长不超过 3600 秒。CLI 在开始前校验全部步骤。

## 输出契约

正常结果只在标准输出写一行 JSON，退出码 `0`：

```json
{"ok":true,"command":"status","status":{"ui":"19 02 ...","selected_channel":1,"channels":[]}}
```

错误只在标准错误写一行 JSON，退出码 `1`：

```json
{"ok":false,"command":"start","error":"...","output_may_still_be_on":true}
```

`output_may_still_be_on` 恒为 `true`，表示 CLI 没有设备侧输出已关闭的证明。

## 安全语义

`voltage_present` 仅表示测量值达到 1.5 V，不是可靠的输出使能反馈。USB 失联或超时后即使命令返回错误，设备仍可能继续输出。自动化程序必须保留设备侧独立停止手段。
