.syntax unified
.cpu cortex-m4
.thumb

.global usb_reset_wait_hook
.type usb_reset_wait_hook, %function
.thumb_func
usb_reset_wait_hook:
    bl wait_for_usb_reset
    nop

.equ wait_for_usb_reset, 0x0805E780
