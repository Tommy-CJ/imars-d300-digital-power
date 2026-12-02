.syntax unified
.cpu cortex-m4
.thumb

.global virtual_key_handler
.type virtual_key_handler, %function
.thumb_func
virtual_key_handler:
    cmp lr, #0x6c
    beq virtual_key
    cmp lr, #0x6d
    beq read_targets
    cmp lr, #0x70
    beq queue_runtime_target
    cmp lr, #0x72
    beq queue_start
    cmp lr, #0x73
    beq queue_stop
    cmp lr, #0x74
    beq queue_enter_power
    cmp lr, #0x75
    beq read_ui_state
    cmp lr, #0x76
    beq read_menu_object
    .ifdef usb_diagnostics_enabled
    cmp lr, #0x77
    beq.w read_usb_diagnostics
    .endif
    cmp lr, #0x71
    beq read_runtime_state
    b original_unknown
virtual_key:
    ldrb r0, [r4, #5]
    cmp r0, #0x11
    beq check_event
    cmp r0, #0x13
    beq check_event
    cmp r0, #0x0d
    beq check_event
    cmp r0, #0x30
    bne invalid_key
check_event:
    ldrb r1, [r4, #6]
    cmp r1, #1
    bhi invalid_key
    push {r4, lr}
    bl original_key_dispatch
    pop {r4, lr}
    movs r0, #0x6c
    b send_reply
read_targets:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldr r0, =0x2000AAB4
    add.w r0, r0, r1, lsl #1
    ldrh r2, [r0, #0x30]
    strh r2, [r4, #6]
    ldrh r2, [r0, #0x50]
    strh r2, [r4, #8]
    ldr r0, =0x2000ADB0
    movs r2, #0x18
    mul r2, r1, r2
    add r0, r2
    ldr r2, [r0, #0x0c]
    str r2, [r4, #10]
    ldr r2, [r0, #0x08]
    str r2, [r4, #14]
    ldr r2, [r0]
    str r2, [r4, #20]
    ldr r0, =0x20001570
    ldrb r2, [r0, #1]
    strb r2, [r4, #18]
    ldr r0, =0x20000E61
    ldrb r2, [r0]
    strb r2, [r4, #19]
    movs r0, #0x6d
    strb r0, [r4, #4]
    movs r0, #20
    strb r0, [r4, #2]
    b.w original_send_reply
set_target:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldr r0, =0x20000E61
    ldrsb r2, [r0]
    cmp r1, r2
    bne invalid_target
    ldrb r2, [r4, #6]
    ldr r0, =0x20001570
    ldrb r3, [r0, #1]
    cmp r2, r3
    bne invalid_target
    ldrh r0, [r4, #8]
    cmp r2, #2
    beq check_voltage
    cmp r2, #3
    bne invalid_target
    cmp r0, #1
    blo invalid_target
    cmp r0, #160
    bhi invalid_target
    b check_state
check_voltage:
    cmp r0, #50
    blo invalid_target
    cmp r0, #290
    bhi invalid_target
check_state:
    ldr r3, =0x2000ADB0
    movs r2, #0x18
    mul r2, r1, r2
    add r3, r2
    ldr r2, [r3]
    ldr r3, =0x01000105
    cmp r2, r3
    bne invalid_operation
    ldr r3, =0x20008FA0
    add.w r3, r3, r1, lsl #2
    ldr r3, [r3]
    cmp r3, #0
    beq.w invalid_object
    ldr.w r3, [r3, #0xfc]
    cmp r3, #0
    beq.w invalid_data
    push {r4, lr}
    bl original_target_setter
    pop {r4, lr}
    movs r0, #0x6e
    b send_reply
invalid_operation:
    movs r0, #0xe5
    b send_reply
invalid_object:
    movs r0, #0xe6
    b send_reply
invalid_data:
    movs r0, #0xe7
    b send_reply
active_output:
    movs r0, #0xe8
    b send_reply
queue_runtime_target:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldrb r2, [r4, #6]
    cmp r2, #1
    beq runtime_voltage
    cmp r2, #2
    bne invalid_target
    ldrh r3, [r4, #8]
    cmp r3, #1
    blo invalid_target
    cmp r3, #160
    bhi invalid_target
    b runtime_state
runtime_voltage:
    ldrh r3, [r4, #8]
    cmp r3, #50
    blo invalid_target
    cmp r3, #290
    bhi invalid_target
runtime_state:
    ldr r0, =0x2000ADB0
    movs r12, #0x18
    mla r0, r1, r12, r0
    ldr r0, [r0]
    ldr r12, =0x01000105
    cmp r0, r12
    bne invalid_operation
    ldr r0, =0x20008FA0
    ldr.w r0, [r0, r1, lsl #2]
    cmp r0, #0
    beq invalid_object
    ldr.w r0, [r0, #0xfc]
    cmp r0, #0
    beq invalid_data
runtime_enqueue:
    orr.w r1, r3, r1, lsl #16
    orr.w r1, r1, r2, lsl #17
    movs r0, #0xf0
    push {r4, lr}
    bl original_event_enqueue
    pop {r4, lr}
    mov r0, lr
    b send_reply
queue_start:
    movs r0, #1
    b queue_output_event
queue_stop:
    movs r0, #2
queue_output_event:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldr r3, =0x2000ADB0
    movs r12, #0x18
    mla r3, r1, r12, r3
    ldr r3, [r3]
    ldr r12, =0x01000105
    cmp r0, #1
    beq check_start_state
    cmp r3, r12
    beq output_state_ok
    ldr r12, =0x01000106
    cmp r3, r12
    bne invalid_operation
    b output_state_ok
check_start_state:
    cmp r3, r12
    bne invalid_operation
output_state_ok:
    ldr r3, =0x20008FA0
    ldr.w r3, [r3, r1, lsl #2]
    cmp r3, #0
    beq.w invalid_object
    ldr.w r3, [r3, #0xfc]
    cmp r3, #0
    beq.w invalid_data
    push {r4, lr}
    mov r2, r1
    adds r0, #0xf0
    mov r1, r2
    bl original_event_enqueue
    pop {r4, lr}
    mov r0, lr
    b send_reply

queue_enter_power:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldr r2, =0x2000ADB0
    ldr r3, [r2]
    ldr r12, =0x00000100
    cmp r3, r12
    bne invalid_operation
    ldr r3, [r2, #0x18]
    cmp r3, r12
    bne invalid_operation
    movs r0, #0xf3
    push {r4, lr}
    bl original_event_enqueue
    pop {r4, lr}
    mov r0, lr
    b send_reply

read_ui_state:
    ldr r0, =0x2000152C
    ldr r1, [r0]
    str r1, [r4, #5]
    ldr r1, [r0, #4]
    str r1, [r4, #9]
    ldr r1, [r0, #8]
    str r1, [r4, #13]
    ldr r0, =0x20008FB0
    ldr r1, [r0]
    str r1, [r4, #17]
    ldr r1, [r0, #8]
    str r1, [r4, #21]
    ldr r0, =0x2000AC5C
    ldrb r1, [r0]
    strb r1, [r4, #25]
    ldr r0, =0x2000ACB0
    ldrb r1, [r0]
    strb r1, [r4, #26]
    ldr r0, =0x20000E61
    ldrb r1, [r0]
    strb r1, [r4, #27]
    movs r0, #0x75
    strb r0, [r4, #4]
    movs r0, #24
    strb r0, [r4, #2]
    b.w original_send_reply

read_menu_object:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldrb r3, [r4, #6]
    cmp r3, #0x40
    bhi invalid_target
    ldr r0, =0x20008FB0
    add.w r0, r0, r1, lsl #3
    ldr r0, [r0]
    cmp r0, #0
    beq.w invalid_object
    add r0, r3
    add.w r2, r4, #6
    movs r3, #24
copy_menu_object:
    ldrb r12, [r0], #1
    strb r12, [r2], #1
    subs r3, #1
    bne copy_menu_object
    movs r0, #0x76
    strb r0, [r4, #4]
    movs r0, #26
    strb r0, [r4, #2]
    b.w original_send_reply
read_runtime_state:
    ldrb r1, [r4, #5]
    cmp r1, #1
    bhi invalid_target
    ldr r0, =0x2000ADB0
    movs r2, #0x18
    mla r0, r1, r2, r0
    add.w r2, r4, #6
    movs r3, #24
copy_runtime_state:
    ldrb r12, [r0], #1
    strb r12, [r2], #1
    subs r3, #1
    bne copy_runtime_state
    movs r0, #0x71
    strb r0, [r4, #4]
    movs r0, #26
    strb r0, [r4, #2]
    b.w original_send_reply
invalid_target:
    movs r0, #0xed
    b send_reply
invalid_key:
    movs r0, #0xec
send_reply:
    strb r0, [r4, #4]
    movs r0, #1
    strb r0, [r4, #2]
    b.w original_send_reply
original_unknown:
    orr.w r0, lr, #0x80
    b.w original_unknown_continuation

.equ original_key_dispatch, 0x0801DA00
.equ original_target_setter, 0x0801D27E
.equ original_event_enqueue, 0x0802BA0E
.equ original_send_reply, 0x0802D7AA
.equ original_unknown_continuation, 0x0802D936
.equ read_usb_diagnostics, 0x0805E700
