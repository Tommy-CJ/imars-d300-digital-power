# 固件补丁构建

## 1. 不随仓库分发的输入

构建需要自行准备：

- 与设备匹配的原厂应用区镜像，基地址 `0x08004000`；
- 对应版本的升级抓包，用于复现最后一块传输尾部（若使用刷写工具）；
- `arm-none-eabi-as`、`arm-none-eabi-ld`。

仓库不会提供厂商升级 EXE、应用区二进制、完整 Flash 镜像或修改后镜像。

## 2. 输入镜像约束

`build_patched_firmware.py` 默认期望：

```text
source size: 0x5A0E0
source SHA-256: e452dbb01ad3e1b4f70bdf83850dc0e0d15b1b96392cee9ccacf1d921f244b37
base address: 0x08004000
```

这是已验证 V1.0.28 应用区的指纹。不同版本必须重新核对调用点、机器码和哈希，不能直接套用。

## 3. 先修复完整性字段

任何离线修改之后都必须重算 `+0x20`：

```powershell
python .\src\fix_imars_image_checksum.py `
  .\vendor\imars_d300_app_08004000.bin `
  .\vendor\imars_d300_app_checksummed.bin
```

构建脚本还会在写入最终输出前再算一次字和，避免遗漏。

## 4. 构建运行控制固件

```powershell
python .\src\build_patched_firmware.py `
  --runtime-control `
  --source .\vendor\imars_d300_app_checksummed.bin
```

默认输出：

```text
build/imars_d300_runtime_control_UNTESTED.bin
```

加 `--usb-diagnostics` 可构建 `imars_d300_usb_diagnostics_UNTESTED.bin`。
该版在 USB 复位标志等待处设置 32768 次轮询上限，随后继续原端点恢复流程。它提供只读
`0x77` 快照，返回 USB 模式标志、PC 通信任务状态、已有的中断与 ESOF 计数、帧号和端点寄存器。
运行 `python .\src\imars_hid_restart_diagnostic.py --count 24 --firmware-diagnostics --output reboot.jsonl`
可在输出关闭时记录应用重启、快照和恢复结果。固件快照在 HID 恢复后读取，持续失联期间可用
Windows USB ETW 记录主机侧事件。

在上述诊断版构建命令上加 `--usb-recovery` 可生成 `imars_d300_usb_recovery_UNTESTED.bin`。
此候选在 `0x08032974` 跳过连续 ESOF 后的外设自复位和端点寄存器回写，继续原有的计数清零
和唤醒处理。主机总线 Reset 的回调独立保留。刷写后用 `0x77` 回读确认
`esof_self_reset_bypassed` 为真，再在输出关闭时重复应用重启。设备在持续失联时需要先恢复 USB 或进入原厂引导器，才能刷写该候选。

构建过程：

1. 校验原厂镜像 SHA-256；
2. 将 USB 模式查询和时钟查询改接到覆盖 stub；
3. 接入扩展命令处理器；
4. 接入 UI 事件消费钩子；
5. 对齐镜像并写入长度、字和；
6. 输出应用区候选镜像。

## 5. 钩子源码

| 文件 | 作用 |
| --- | --- |
| `firmware/hooks/imars_usb_mode_hook.s` | 重定向应用模式查询 |
| `firmware/hooks/imars_usb_clock_hook.s` | 重定向 USB 时钟模式查询 |
| `firmware/hooks/imars_usb_mode_override.s` | 固定返回 USB 模式 |
| `firmware/hooks/imars_virtual_key_hook.s` | 未知命令分发入口 |
| `firmware/hooks/imars_virtual_key_handler.s` | `0x6C..0x76` 扩展命令处理器 |
| `firmware/hooks/imars_runtime_ui_dispatch_hook.s` | UI 事件入口 |
| `firmware/hooks/imars_runtime_ui_hook.s` | `0xF0..0xF3` 启停、设定和页面事件 |

## 6. 刷写

刷写器会：

1. 校验应用区镜像字和；
2. 根据抓包重建块写入；
3. 要求设备处于 `Grepow Smart Charger` 引导器模式；
4. 发送开始、分块写入、结束和启动应用命令；
5. 等待应用 HID 重新枚举。

示例：

```powershell
python .\src\fix_imars_image_checksum.py .\build\candidate.bin .\build\candidate_checked.bin
python .\src\imars_flash.py .\build\candidate_checked.bin `
  --capture .\vendor\imars_upgrade_capture.pcap `
  --original .\vendor\imars_d300_app_08004000.bin `
  --execute
```

**刷写前必须准备可恢复的原厂升级路径，并理解设备可能在失败或 USB 失联后继续输出。**

## 7. 版本差异

当前脚本只对已记录地址和机器码做精确断言。若厂商发布新版本：

- 重新定位所有调用点；
- 重新确认 Thumb/Thumb-2 指令和返回地址；
- 重新检查 RAM 地址与结构偏移；
- 更新 `EXPECTED_SHA256` 和代码断言；
- 先在离线镜像和空载条件下验证，再接入真实负载。
