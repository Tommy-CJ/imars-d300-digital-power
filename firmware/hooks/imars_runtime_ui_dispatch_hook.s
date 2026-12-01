.syntax unified
.cpu cortex-m4
.thumb

.global runtime_ui_dispatch_hook
.type runtime_ui_dispatch_hook, %function
.thumb_func
runtime_ui_dispatch_hook:
    bl runtime_ui_hook

.equ runtime_ui_hook, 0x0805E500
