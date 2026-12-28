/* Exercise the actuator device once as PID 1, then start the normal shell. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"

/* The driver takes peak levels from signed mono samples at 48 kHz. Send
 * five milliseconds per write, then silence to separate the requests. */
static int
pulse(long fd, unsigned chunks)
{
	int16_t samples[240];
	for (unsigned i = 0; i <= chunks; i++) {
		for (unsigned j = 0; j < 240; j++) {
			samples[j] = i == chunks ? 0 : (j & 1 ? 6000 : -6000);
		}
		if (syscall6(SYS_write, fd, (long)samples, sizeof(samples), 0, 0, 0) != sizeof(samples)) {
			return 0;
		}
		sleep_us(5000);
	}
	return 1;
}

static void
haptic_test(void)
{
	char name[32];
	long fd = -1;
	if (!sysctl_string("hw.board.name", name, sizeof(name)) || !same(name, "pong")) {
		return;
	}
	for (unsigned i = 0; i < 50 && fd < 0; i++) {
		sleep_us(100000);
		fd = syscall6(SYS_open, (long)"/dev/hakios-haptic", O_WRONLY, 0, 0, 0, 0);
	}
	if (fd < 0) {
		say("haptic-test: no actuator device (need haptic=5)\n");
		return;
	}
	say("haptic-test: two taps and a sustained request in 6 seconds\n");
	sleep_us(6000000);
	const unsigned chunks[] = { 2, 2, 36 };
	for (unsigned i = 0; i < 3; i++) {
		if (!pulse(fd, chunks[i])) {
			say("haptic-test: write failed\n");
			break;
		}
		sleep_us(800000);
		if (i == 2) {
			say("haptic-test: wrote two taps and one sustained request\n");
		}
	}
	syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			haptic_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
