# 固件钩子

本目录只保存独立编写的 ARM Thumb 汇编钩子和构建说明。厂商原厂镜像、修改后的完整候选镜像、ELF/OBJ 和完整反汇编不随仓库发布。

## 构建

从中断向量和调用点看目标为 ARM Cortex-M4 Thumb。需要：

```text
arm-none-eabi-as
arm-none-eabi-ld
Python 3.13
pyelftools
hidapi（仅刷写/联机时需要）
```

按 [`../docs/firmware-patching.md`](../docs/firmware-patching.md) 准备原厂应用区镜像，然后：

```powershell
python .\src\build_patched_firmware.py --runtime-control --source .\vendor\imars_d300_app_08004000.bin
```

脚本会用精确机器码断言检查每个 hook 位置，并使用原厂镜像 `+0x20` 字和规则生成可刷写应用区候选。

## 钩子布局

```text
0x0805E0E0  USB mode override stub
0x0805E100  extended command handler
0x0805E500  UI event handler
```

所有地址均相对于应用区基地址 `0x08004000`。不同原厂版本必须重新验证，不能只替换 SHA-256 后直接使用。
