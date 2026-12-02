.syntax unified
.cpu cortex-m4
.thumb

.global read_usb_diagnostics
.type read_usb_diagnostics, %function
.thumb_func
read_usb_diagnostics:
    movs r0, #0x77
    strb r0, [r4, #4]
    movs r0, #1
    strb r0, [r4, #5]
    ldr r0, =0x200055A4
    ldrb r1, [r0]
    strb r1, [r4, #6]
    ldr r1, [r0, #20]
    cmp r1, #0
    ite ne
    movne r1, #1
    moveq r1, #0
    strb r1, [r4, #7]
    ldr r0, =0x2000B0CC
    ldr r1, [r0]
    str r1, [r4, #8]
    ldr r0, =0x2000B048
    ldrb r1, [r0]
    strb r1, [r4, #12]
    .ifdef usb_recovery_enabled
    movs r1, #1
    .else
    movs r1, #0
    .endif
    strb r1, [r4, #13]
    ldrh r1, [r0, #2]
    strh r1, [r4, #14]
    ldr r1, [r0, #4]
    str r1, [r4, #16]
    ldr r0, =0x40005C40
    ldr r1, [r0, #0]
    strh r1, [r4, #20]
    ldr r1, [r0, #4]
    strh r1, [r4, #22]
    ldr r1, [r0, #8]
    strh r1, [r4, #24]
    ldr r1, [r0, #12]
    strh r1, [r4, #26]
    ldr r0, =0x40005C00
    ldr r1, [r0, #0]
    strh r1, [r4, #28]
    ldr r1, [r0, #4]
    strh r1, [r4, #30]
    ldr r1, [r0, #8]
    strh r1, [r4, #32]
    movs r0, #30
    strb r0, [r4, #2]
    b.w original_send_reply
.ltorg
.equ original_send_reply, 0x0802D7AA

.org 0x80
.global wait_for_usb_reset
.type wait_for_usb_reset, %function
.thumb_func
wait_for_usb_reset:
    push {r3, lr}
    movw r3, #32768
wait_iteration:
    ldr r2, [r5, #4]
    lsls r2, r2, #21
    bmi wait_complete
    subs r3, #1
    bne wait_iteration
wait_complete:
    pop {r3, pc}
