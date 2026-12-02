.syntax unified
.cpu cortex-m4
.thumb

.global usb_mode_override
.type usb_mode_override, %function
.thumb_func
usb_mode_override:
    push {r4, lr}
    bl original_mode_query
    movs r0, #1
    pop {r4, pc}

.equ original_mode_query, 0x0802D9C4
