# USB HID 协议摘要

本文只记录已经通过抓包或实机回读验证的帧和命令。完整历史实验见 [`reverse-notes.md`](reverse-notes.md)。

## 1. 设备识别

| 模式 | VID:PID | 产品字符串 | 序列号 |
| --- | --- | --- | --- |
| 应用 | `28E9:0189` | `G6 Smart Charger` | 设备编号 |
| 引导器 | `28E9:0189` | `Grepow Smart Charger` | `Grepow` |

设备模式切换会引起短暂 USB 重新枚举。

## 2. 帧格式

```text
offset  size  field
0       5     sync = A5 A5 A5 A5 A5
5       1     message type
6       1     route / reply command
7       1     payload length
8       N     payload
8+N     2     checksum, little endian
```

校验：

```text
checksum = sum(bytes from offset 5 through 7+N) & 0xFFFF
```

请求常见为 `type=0x11, route=0x20`。回复常见为 `type=0x20, route=<command>`。HID report 为 64 字节；跨 report 的帧按长度拼接。

存在连续四个 `A5` 时的特殊处理，当前 Python 编码器会拒绝这种 payload，避免伪装成已支持所有转义情形。

## 3. 引导器命令

| Payload 开头 | 方向 | 用途 |
| --- | --- | --- |
| `0x20` | 请求 | 查询设备身份 |
| `0x21` | 请求 | 启动应用 |
| `0x22` | 应用请求 | 重启进入引导器 |
| `0x30` | 开始 | 开始升级，携带地址与长度 |
| `0x32` | 写入 | 传输一个数据块 |
| `0x33` | 结束 | 结束升级 |

写块 payload：

```text
u32 magic = 0x03ED4C32
u32 address
u32 data_length
u8  data[data_length]
u8  transport_padding[]
```

单块数据长度不超过 `0xE0`。最后一次不足 `0xE0` 的数据块使用抓包中的原始尾部填充，参考实现位于 [`../src/imars_flash.py`](../src/imars_flash.py)。

## 4. 应用态命令

命令 payload 通常为：

```text
u8 command
u8 channel      # 0 = channel 1, 1 = channel 2
u8 parameter
u8 reserved
u16 value_le    # command-specific
```

| 命令 | 用途 | 关键回复 |
| --- | --- | --- |
| `0x51` | 通道实测值、保存目标、运行目标、操作字 | 44 字节 |
| `0x6D` | 目标只读回 | 20 字节 |
| `0x70` | 运行中设定电压或限流 | 单字节命令回显 |
| `0x71` | 运行状态对象回读 | 26 字节 |
| `0x72` | 启动指定通道 | 单字节命令回显 |
| `0x73` | 停止指定通道 | 单字节命令回显 |
| `0x74` | 从首页进入指定通道 | 单字节命令回显 |
| `0x75` | UI 页面与选择通道回读 | 24 字节 |
| `0x76` | 菜单对象回读 | 26 字节 |

`0x70` 的 `parameter`：`1 = voltage`，`2 = current`；值分别以 `0.1 V` 和 `0.1 A` 为单位。

## 5. 错误码

| 回复 | 含义 |
| --- | --- |
| `0xE5` | 操作字/页面状态不允许 |
| `0xE6` | 通道对象不存在 |
| `0xE7` | 通道运行数据不存在 |
| `0xE8` | 输出处于活动状态，拒绝该路径 |
| `0xEC` | 虚拟按键参数无效 |
| `0xED` | 通道或目标参数无效 |
| `0xB3` | 引导器拒绝镜像完整性字段 |

`0xB3` 最常见原因是 `+0x20` 字和未重算。详见 [`reverse-engineering.md`](reverse-engineering.md)。

## 6. 实现

- 外层帧与 HID 交换：[`../src/imars_upgrade_protocol.py`](../src/imars_upgrade_protocol.py)、[`../src/imars_flash.py`](../src/imars_flash.py)
- 离线应用帧：[`../src/imars_app_protocol.py`](../src/imars_app_protocol.py)
- 状态与控制：[`../src/imars_power_command.py`](../src/imars_power_command.py)、[`../src/imars_runtime_test.py`](../src/imars_runtime_test.py)
- 版本升级：[`../src/imars_power_cli.py`](../src/imars_power_cli.py)
