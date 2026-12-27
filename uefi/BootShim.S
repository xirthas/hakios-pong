// HakiOS arm64 shim. ABL passes its FDT in x0. mkboot.py puts the FD
// immediately after this file, followed by XNUP and padding to 16 bytes.
.text
    b       start
    .word   0
    .quad   FD_BASE, FD_SIZE
    .zero   32
    .ascii  "ARM\x64"
    .word   0

start:
    adr     x10, firmware
    mov     x11, #FD_BASE
    mov     x12, #FD_SIZE
    mov     x13, #XNUP_BASE
    add     x14, x10, x12
    // ABL can place this shim inside a destination. Run the copy code
    // from a reserved page outside both destinations and the input.
    // Below the FD end, the source cannot reach the last XNUP page.
    // Above it, the page just before the FD ("FD Reserved") is free.
    add     x15, x11, x12
    cmp     x10, x15
    sub     x16, x11, #4096
    mov     x17, #(XNUP_BASE + XNUP_LIMIT)
    sub     x17, x17, #4096
    csel    x16, x17, x16, ls
    adr     x4, relocate
    mov     x5, x16
copy_code:
    ldp     x1, x2, [x4], #16
    stp     x1, x2, [x5], #16
    cmp     x4, x10
    b.lo    copy_code
    dsb     sy
    ic      iallu
    dsb     sy
    isb
    br      x16

.balign 16
relocate:
    // Read as two words. XNUP length counts bytes after the header.
    ldp     w7, w8, [x14]
    mov     w9, #0x4e58
    movk    w9, #0x5055, lsl #16
    cmp     w7, w9
    b.ne    invalid
    cmp     x8, #24
    b.lo    invalid
    add     x8, x8, #23
    and     x8, x8, #-16
    mov     x9, #XNUP_LIMIT
    sub     x9, x9, #4096    // mkboot.py leaves one page free
    cmp     x8, x9
    b.hi    invalid

    // If the FD must move up, preserve its trailing payload first.
    // The gap between the destinations exceeds the entire source size.
    cmp     x10, x11
    b.hs    fd_first
    bl      payload
    bl      fd
    b       enter
fd_first:
    bl      fd
    bl      payload
    b       enter
invalid:
    bl      fd
    str     xzr, [x13]        // never reuse a stale payload
enter:
    dsb     sy
    ic      iallu
    dsb     sy
    isb
    mov     x1, xzr
    mov     x2, xzr
    mov     x3, xzr
    br      x11

fd:
    mov     x4, x10
    mov     x5, x11
    mov     x6, x12
    b       move
payload:
    mov     x4, x14
    mov     x5, x13
    mov     x6, x8
move:
    // The arm64 boot ABI enters with the data cache off. Both lengths
    // are multiples of 16. Support overlapping or in-place loads.
    cmp     x4, x5
    b.eq    done
    b.hi    forward
    add     x4, x4, x6
    add     x5, x5, x6
backward:
    ldp     x1, x2, [x4, #-16]!
    stp     x1, x2, [x5, #-16]!
    subs    x6, x6, #16
    b.ne    backward
    ret
forward:
    ldp     x1, x2, [x4], #16
    stp     x1, x2, [x5], #16
    subs    x6, x6, #16
    b.ne    forward
done:
    ret

.balign 16
firmware:
