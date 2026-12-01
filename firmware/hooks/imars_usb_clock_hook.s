.syntax unified
.cpu cortex-m4
.thumb

.global usb_clock_hook
.type usb_clock_hook, %function
.thumb_func
usb_clock_hook:
    bl usb_mode_override

.equ usb_mode_override, 0x0805E0E0
