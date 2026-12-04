/* Replace the existing bound Fire action before it consults the stock gun. */
__attribute__((section(".sense_effects"), noinline, used))
static int sense_item_trigger(uint32_t avatar) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (!s || s->thread != thread_id() || s->avatar != avatar || !s->sense_item_own || !s->token)
        return 0;
    uint32_t now = clock_ms(delta);
    if (!s->sense_item_last_trigger || now - s->sense_item_last_trigger >= 160) {
        s->sense_item_last_trigger = now;
        send_control_value(delta, s, 1u << 22, (Vector){0, 0, 0}, 0);
    }
    return 1;
}

__asm__(
    ".section .sense_effects,\"ax\"\n"
    ".globl sense_item_fire_hook\n"
    "sense_item_fire_hook:\n"
    "pushl %ecx\n"
    "pushl %ecx\n"
    "call sense_item_trigger\n"
    "addl $4, %esp\n"
    "popl %ecx\n"
    "testl %eax, %eax\n"
    "jz 1f\n"
    "ret\n"
    "1: pushl %ebp\n"
    "movl %esp, %ebp\n"
    "subl $12, %esp\n"
    "jmp 0x182c056\n"
    ".text\n"
);
