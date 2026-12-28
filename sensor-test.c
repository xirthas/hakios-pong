/* Query SSC through the same sysctls as a user-space client. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"
#include "motion.h"

static long
request(uint32_t mask)
{
	const char *key = "kern.hakios.sensors_wanted";
	return syscall6(SYS_sysctlbyname, (long)key, (long)length(key), 0, 0, (long)&mask, sizeof(mask));
}

static void
sensor_test(void)
{
	const char *key = "kern.hakios.motion";
	uint64_t saved;
	if (!sysctl_number("kern.hakios.sensors_wanted", &saved) || request(0)) {
		say("sensor-test: cannot select streams\n");
		return;
	}
	/* Exercise the two LSM6DSO streams, then restore the normal request mask. */
	unsigned ready = 0;
	for (unsigned i = 0; i < 110; i++) {
		struct hakios_motion m;
		size_t bytes = sizeof(m);
		sleep_us(1000000);
		if (syscall6(SYS_sysctlbyname, (long)key, (long)length(key), (long)&m, (long)&bytes, 0, 0) ||
		    bytes != sizeof(m) || m.version != HAKIOS_MOTION_VERSION) break;
		if (m.found & 1) ready++;
		if (ready == 4 && request(3)) break;
		if (ready && ready % 5 == 0) {
			char line[256];
			size_t at = append(line, 0, sizeof(line), "sensor-test: found=");
			at = append_number(line, at, sizeof(line), m.found);
			at = append(line, at, sizeof(line), " streaming=");
			at = append_number(line, at, sizeof(line), m.streaming);
			at = append(line, at, sizeof(line), " samples");
			for (unsigned j = 0; j < HAKIOS_MOTION_SENSORS; j++) {
				at = append(line, at, sizeof(line), " ");
				at = append_number(line, at, sizeof(line), m.sample[j].count);
			}
			append(line, at, sizeof(line), "\n");
			say(line);
		}
		if (ready >= 35) break;
	}
	if (request((uint32_t)saved)) say("sensor-test: cannot restore requested streams\n");
}
void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			sensor_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
