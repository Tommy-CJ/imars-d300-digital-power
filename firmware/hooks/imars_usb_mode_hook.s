.syntax unified
.cpu cortex-m4
.thumb

.global usb_mode_hook
.type usb_mode_hook, %function
.thumb_func
usb_mode_hook:
    bl usb_mode_override

.equ usb_mode_override, 0x0805E0E0
