/*
 * Optional, self-contained test root. qemu-init's assembly entry calls
 * start_with_stack. Keep the original C entry as the shell after this test.
 * Use its thread launcher so the scheduler sees ordinary unbound user threads.
 */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"

#define LOAD_US 30000000LL
#define STOP_TENTHS 600
static int64_t deadline;
static unsigned stopped;

static int
temperature_ok(void)
{
	uint64_t t;

	return sysctl_number("hw.thermal.hottest", &t) && t > 0 && t < STOP_TENTHS;
}

static void
load_worker(void *arg)
{
	(void)arg;
	uint64_t value = 1;
	int64_t check = 0;
	for (;;) {
		int64_t now = now_us();
		if (now >= deadline || __atomic_load_n(&stopped, __ATOMIC_RELAXED)) {
			break;
		}
		if (now >= check) {
			if (!temperature_ok()) {
				__atomic_store_n(&stopped, 1, __ATOMIC_RELAXED);
				break;
			}
			check = now + 250000;
		}
		for (unsigned i = 0; i < 65536; i++) {
			value = value * 33 + i;
			__asm__ volatile ("" : "+r"(value));
		}
	}
	__atomic_fetch_add(&threads_done, 1, __ATOMIC_RELEASE);
}

static void
cpu_test(void)
{
	uint64_t cores = 0;
	char name[32];

	say("cpu-test: idle for 5 seconds\n");
	sleep_us(5000000);
	if (!sysctl_string("hw.board.name", name, sizeof(name)) || !same(name, "pong") ||
	    !sysctl_number("hw.ncpu", &cores) || cores != 8 || !temperature_ok() || !threads_ready()) {
		say("cpu-test: skipped (need Pong, 8 CPUs, TSENS below 60 C and threads)\n");
		return;
	}
	say("cpu-test: 8 workers for 30 seconds\n");
	deadline = now_us() + LOAD_US;
	int64_t elapsed = threads_run(8, 0, load_worker);
	if (elapsed < 0) {
		__atomic_store_n(&stopped, 1, __ATOMIC_RELAXED);
		say("cpu-test: worker launch or completion failed\n");
		return;
	}
	if (__atomic_load_n(&stopped, __ATOMIC_RELAXED)) {
		say("cpu-test: stopped (TSENS missing or at least 60 C)\n");
		return;
	}
	say("cpu-test: workers finished in ");
	say_number(elapsed);
	say(" us, idle again\n");
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			cpu_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
