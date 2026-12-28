/* One bounded torch check as PID 1 on the optional test RAM disk. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"

static const char torch_path[] = "/dev/hakios-torch";

/* The driver returns one applied level at offset zero. Open a fresh
 * descriptor for each check so that a previous read cannot give us EOF. */
static int
torch_level(long fd, uint32_t level)
{
	uint32_t shown = ~0u;
	if (syscall6(SYS_write, fd, (long)&level, sizeof(level), 0, 0, 0) != sizeof(level)) {
		return 0;
	}
	sleep_us(150000);
	long input = syscall6(SYS_open, (long)torch_path, 0, 0, 0, 0, 0);
	if (input < 0) {
		return 0;
	}
	long n = syscall6(SYS_read, input, (long)&shown, sizeof(shown), 0, 0, 0);
	syscall6(SYS_close, input, 0, 0, 0, 0, 0);
	say("torch-test: requested "); say_number(level); say(", read "); say_number(shown); say("\n");
	return n == sizeof(shown) && shown == level;
}

static void
torch_test(void)
{
	char name[32];
	long fd = -1;
	if (!sysctl_string("hw.board.name", name, sizeof(name)) || !same(name, "pong")) {
		return;
	}
	for (unsigned i = 0; i < 50 && fd < 0; i++) {
		sleep_us(100000);
		fd = syscall6(SYS_open, (long)torch_path, O_WRONLY, 0, 0, 0, 0);
	}
	if (fd < 0) {
		say("torch-test: missing device (need torch=3)\n");
		return;
	}
	say("torch-test: two brightness levels in 5 seconds\n");
	sleep_us(5000000);
	/* One and three 12.5 mA steps on each LED. Even on a short write
	 * or failed read, ask for off. Also boot with torch_max_s=2. */
	int ok = torch_level(fd, 167);
	if (ok) {
		sleep_us(500000);
		ok = torch_level(fd, 500);
		if (ok) {
			sleep_us(500000);
		}
	}
	int off = torch_level(fd, 0);
	syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
	say(ok && off ? "torch-test: levels and off OK\n" : "torch-test: failed, check PMIC log\n");
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			torch_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
