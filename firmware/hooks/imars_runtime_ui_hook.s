.syntax unified
.cpu cortex-m4
.thumb

.global runtime_ui_hook
.type runtime_ui_hook, %function
.thumb_func
runtime_ui_hook:
    cmp r0, #0xf0
    beq runtime_event
    cmp r0, #0xf1
    beq start_event
    cmp r0, #0xf2
    beq stop_event
    cmp r0, #0xf3
    beq enter_power_event
    b.w original_ui_event

start_event:
    cmp r1, #1
    bhi output_done
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    mov r5, r1
    ldr r6, =0x2000ADB0
    movs r0, #0x18
    mla r6, r5, r0, r6
    ldr r0, [r6]
    ldr r4, =0x01000105
    cmp r0, r4
    bne output_return
    ldr r0, =0x20008FA0
    ldr.w r0, [r0, r5, lsl #2]
    cbz r0, output_return
    ldr.w r0, [r0, #0xfc]
    cbz r0, output_return
    ldr r0, =0x2000AAB4
    add.w r0, r0, r5, lsl #1
    ldrh r0, [r0, #0x50]
    cmp r0, #100
    blo output_return
    cmp.w r0, #16000
    bhi output_return
    str r0, [r6, #8]
    ldr r7, =0x2000152C
    movs r0, #0
    strb r0, [r6, #0x16]
    strb r0, [r7, #8]
    mov r0, r5
    bl original_start_output
    b output_return

stop_event:
    cmp r1, #1
    bhi output_done
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    mov r5, r1
    ldr r6, =0x2000ADB0
    movs r0, #0x18
    mla r6, r5, r0, r6
    ldr r0, [r6]
    ldr r4, =0x01000105
    cmp r0, r4
    beq stop_output
    ldr r4, =0x01000106
    cmp r0, r4
    bne output_return
stop_output:
    ldr r7, =0x2000152C
    movs r0, #0
    strb r0, [r6]
    movs r0, #1
    strb r0, [r6, #0x16]
    strb r0, [r7, #8]
    mov r0, r5
    bl original_stop_output
output_return:
    add sp, #4
    pop {r4, r5, r6, r7, lr}
output_done:
    bx lr

enter_power_event:
    cmp r1, #1
    bhi output_done
    push {r4, r5, r6, lr}
    mov r4, r1
    ldr r5, =0x2000ADB0
    ldr r6, =0x00000100
    ldr r0, [r5]
    cmp r0, r6
    bne enter_power_return
    ldr r0, [r5, #0x18]
    cmp r0, r6
    bne enter_power_return
    ldr r6, =0x20008FB0
    ldr.w r0, [r6, r4, lsl #3]
    cbz r0, enter_power_return
    movs r6, #0x18
    mla r5, r4, r6, r5
    movs r0, #5
    strb r0, [r5]
    ldr r5, =0x20000E61
    strb r4, [r5]
    movs r0, #0x0d
    mov r1, r4
    bl original_enter_channel
enter_power_return:
    pop {r4, r5, r6, pc}

runtime_event:
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    strb r0, [sp, #2]
    mov r4, r1
    lsrs r0, r4, #19
    bne.w done
    ubfx r5, r4, #16, #1
    ubfx r6, r4, #17, #2
    cmp r6, #1
    beq check_voltage
    cmp r6, #2
    bne done
    uxth r7, r4
    cmp r7, #1
    blo done
    cmp r7, #160
    bhi done
    b check_state
check_voltage:
    uxth r7, r4
    cmp r7, #50
    blo done
    cmp r7, #290
    bhi done
check_state:
    ldr r0, =0x2000ADB0
    movs r1, #0x18
    mla r0, r5, r1, r0
    ldr r0, [r0]
    ldr r1, =0x01000105
    cmp r0, r1
    bne done
    ldr r0, =0x20008FA0
    ldr.w r0, [r0, r5, lsl #2]
    cbz r0, done
    ldr.w r0, [r0, #0xfc]
    cbz r0, done
    b apply_target
apply_target:
    ldr r4, =0x20000E61
    ldrb r0, [r4]
    strb r0, [sp]
    strb r5, [r4]
    ldr r5, =0x20001571
    ldrb r0, [r5]
    strb r0, [sp, #1]
    strb r6, [r5]
    mov r0, r7
    bl original_runtime_setter
    ldrb r0, [sp, #1]
    strb r0, [r5]
    ldrb r0, [sp]
    strb r0, [r4]
    b done
done:
    add sp, #4
    pop {r4, r5, r6, r7, pc}

.equ original_ui_event, 0x08031828
.equ original_runtime_setter, 0x0801BDF8
.equ original_start_output, 0x0801CA44
.equ original_stop_output, 0x0801CB2E
.equ original_enter_channel, 0x0801B518
