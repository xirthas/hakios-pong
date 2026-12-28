/* Run as PID 1 on the optional test image, then enter the normal shell. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"

static long
write_number(const char *key, uint32_t value)
{
	return syscall6(SYS_sysctlbyname, (long)key, (long)length(key), 0, 0, (long)&value, sizeof(value));
}

static void
display_test(void)
{
	const char *rate = "hw.backlight.panel_hz", *level = "hw.backlight.level";
	char name[32];
	uint64_t initial, saved, hz, shown, raw;
	const uint32_t modes[] = { 60, 90, 120 };
	/* Visit all six directed edges and end at the starting mode. */
	const uint32_t steps[] = { 1, 2, 0, 2, 1, 0 };
	if (!sysctl_string("hw.board.name", name, sizeof(name)) || !same(name, "pong") ||
	    !sysctl_number(rate, &initial) || (initial != 60 && initial != 90 && initial != 120) ||
	    !sysctl_number(level, &saved)) {
		say("display-test: skipped (need Pong and verified 60, 90 or 120 Hz)\n");
		return;
	}
	unsigned first = initial == 60 ? 0 : (initial == 90 ? 1 : 2);
	sleep_us(1000000);
	for (unsigned i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
		uint32_t target = modes[(first + steps[i]) % 3];
		uint32_t brightness = i % 2 ? saved : (saved > 400 ? 320 : 480);
		/* Start a brightness ramp to exercise the shared DSI FIFO. */
		if (write_number(level, brightness)) {
			say("display-test: brightness write failed\n");
			goto restore;
		}
		int64_t start = now_us();
		long rc = write_number(rate, target);
		int64_t elapsed = now_us() - start;
		sleep_us(1800000);
		if (rc || !sysctl_number(rate, &hz) || hz != target ||
		    !sysctl_number("hw.backlight.shown", &shown) || shown != brightness ||
		    !sysctl_number("hw.backlight.raw", &raw) || raw < 10 || raw > 4079) {
			say("display-test: failed at "); say_number(target); say(" Hz, rc "); say_number(rc); say("\n");
			goto restore;
		}
		say("display-test: "); say_number(hz); say(" Hz in "); say_number(elapsed);
		say(" us, brightness "); say_number(shown);
		say(" raw "); say_number(raw); say("\n");
	}
	say("display-test: six changes OK\n");
	return;
restore:
	write_number(level, saved);
	write_number(rate, initial);
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			display_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
