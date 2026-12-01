.syntax unified
.cpu cortex-m4
.thumb

.global virtual_key_dispatch_hook
.type virtual_key_dispatch_hook, %function
.thumb_func
virtual_key_dispatch_hook:
    b.w virtual_key_handler

.equ virtual_key_handler, 0x0805E100
