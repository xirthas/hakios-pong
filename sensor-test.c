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

static int
read_motion(struct hakios_motion *m)
{
	const char *key = "kern.hakios.motion";
	size_t bytes = sizeof(*m);
	return !syscall6(SYS_sysctlbyname, (long)key, (long)length(key), (long)m, (long)&bytes, 0, 0) &&
	    bytes == sizeof(*m) && m->version == HAKIOS_MOTION_VERSION;
}

/* SSC provides float bits in microtesla. Keep the signs and print integer
 * nanotesla so the shell needs neither printf nor a floating-point library. */
static int
mag_report(const struct hakios_motion_sample *sample)
{
	char line[144];
	size_t at = append(line, 0, sizeof(line), "sensor-test: mag #");
	at = append_number(line, at, sizeof(line), sample->count);
	at = append(line, at, sizeof(line), " hub=");
	at = append_number(line, at, sizeof(line), sample->hub_time);
	at = append(line, at, sizeof(line), " nT");
	for (unsigned i = 0; i < 3; i++) {
		float axis;
		__builtin_memcpy(&axis, &sample->v[i], sizeof(axis));
		if (!__builtin_isfinite(axis) || __builtin_fabsf(axis) > 1000000.0f) return 0;
		int32_t nt = (int32_t)(axis * 1000.0f);
		at = append(line, at, sizeof(line), nt < 0 ? " -" : " ");
		at = append_number(line, at, sizeof(line), nt < 0 ? -nt : nt);
	}
	append(line, at, sizeof(line), "\n");
	say(line);
	return 1;
}

/* Allow three seconds to start, then require fresh data on every poll. */
static int
mag_stream(uint32_t mask, unsigned seconds)
{
	struct hakios_motion m;
	const struct hakios_motion_sample *mag = &m.sample[HAKIOS_MOTION_MAG];
	if (!read_motion(&m) || (m.found & mask) != mask || request(mask)) return 0;
	uint32_t count = mag->count;
	uint64_t stamp = mag->hub_time;
	for (unsigned sec = 1; sec <= seconds; sec++) {
		sleep_us(1000000);
		if (!read_motion(&m)) return 0;
		if (mag->count == count && sec <= 3) continue;
		if (mag->count == count || mag->hub_time <= stamp || !mag_report(mag)) return 0;
		count = mag->count;
		stamp = mag->hub_time;
	}
	return (m.streaming & mask) == mask;
}

/* Leave a working magnetometer enabled during the proximity test. */
static uint32_t
mag_test(uint32_t base)
{
	const uint32_t bit = 1u << HAKIOS_MOTION_MAG;
	struct hakios_motion m;
	say("sensor-test: rotate the phone and return it to its original position within 45 s\n");
	if (!mag_stream(base | bit, 45) || request(base)) goto fail;
	sleep_us(2000000); /* Drain any in-flight samples before checking the pause. */
	if (!read_motion(&m) || (m.streaming & bit)) goto fail;
	uint32_t paused = m.sample[HAKIOS_MOTION_MAG].count;
	sleep_us(3000000);
	if (!read_motion(&m) || (m.streaming & bit) || m.sample[HAKIOS_MOTION_MAG].count != paused) goto fail;
	if (!mag_stream(base | bit, 10)) goto fail;
	say("sensor-test: magnetometer stream, pause and restart OK\n");
	return base | bit;
fail:
	say("sensor-test: magnetometer sequence incomplete\n");
	return base;
}

/* Proximity reports on changes. Read the ring so a brief cover and release
 * between two polls counts, but never treat an empty sample as "far". */
static void
proximity_test(uint32_t base)
{
	const unsigned s = HAKIOS_MOTION_PROXIMITY;
	const uint32_t bit = 1u << s;
	const char *key = "kern.hakios.motion_ring";
	static struct hakios_motion_ring ring;
	struct hakios_motion m;
	if (!read_motion(&m) || !(m.found & bit)) {
		say("sensor-test: proximity not found\n");
		return;
	}
	uint32_t start = m.sample[s].count, seen = start, paused = 0;
	unsigned phase = 0;
	if (request(base | bit)) goto fail;
	say("sensor-test: cover and uncover the top of the display for 60 s\n");
	for (unsigned sec = 1; sec <= 75; sec++) {
		sleep_us(1000000);
		size_t bytes = sizeof(ring);
		if (!read_motion(&m) ||
		    syscall6(SYS_sysctlbyname, (long)key, (long)length(key), (long)&ring, (long)&bytes, 0, 0) ||
		    bytes != sizeof(ring) || ring.version != HAKIOS_MOTION_VERSION ||
		    ring.count[s] - seen > HAKIOS_MOTION_RING) goto fail;
		while (seen != ring.count[s]) {
			const uint32_t *v = ring.sample[s][seen++ % HAKIOS_MOTION_RING].v;
			char line[96];
			size_t at = append(line, 0, sizeof(line), "sensor-test: proximity #");
			at = append_number(line, at, sizeof(line), seen);
			at = append(line, at, sizeof(line), v[0] ? " near raw=" : " far raw=");
			at = append_number(line, at, sizeof(line), v[1]);
			append(line, at, sizeof(line), "\n");
			say(line);
			if (sec <= 60 && phase < 3 && v[0] == (phase & 1)) phase++;
		}
		if (sec == 60) {
			say(phase == 3 ? "sensor-test: far-near-far OK\n" : "sensor-test: far-near-far not observed\n");
			if (seen == start || !(m.streaming & bit) || request(base)) goto fail;
		}
		if (sec == 62) paused = seen;
		if (sec == 65 && (seen != paused || (m.streaming & bit) || request(base | bit))) goto fail;
	}
	if (seen == paused || (m.streaming & (base | bit)) != (base | bit)) goto fail;
	say("sensor-test: proximity pause and restart OK\n");
	return;
fail:
	say("sensor-test: proximity sequence incomplete\n");
}

static void
sensor_test(void)
{
	uint64_t saved;
	if (!sysctl_number("kern.hakios.sensors_wanted", &saved)) {
		say("sensor-test: cannot select streams\n");
		return;
	}
	/* Keep the initial ALS request during discovery, then stop and
	 * restart it while both LSM6DSO streams continue to run. */
	const uint32_t inertial = (1u << HAKIOS_MOTION_ACCEL) | (1u << HAKIOS_MOTION_GYRO);
	const uint32_t light = 1u << HAKIOS_MOTION_LIGHT;
	unsigned ready = 0;
	uint32_t before = 0, paused = 0;
	int restarted = 0, passed = 0;
	for (unsigned i = 0; i < 110; i++) {
		struct hakios_motion m;
		sleep_us(1000000);
		if (!read_motion(&m)) break;
		if ((m.found & (inertial | light)) != (inertial | light)) continue;
		ready++;
		uint32_t count = m.sample[HAKIOS_MOTION_LIGHT].count;
		if (ready == 18) {
			before = count;
			if (request(inertial)) break;
		}
		if (ready == 21) paused = count;
		if (ready == 25) {
			if (!before || count != paused || (m.streaming & light) || request(inertial | light)) break;
		}
		if (ready > 25 && count > paused && (m.streaming & light)) restarted = 1;
		if (ready % 5 == 0) {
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
			char source[48];
			uint64_t mlx;
			if (sysctl_string("hw.backlight.als", source, sizeof(source)) &&
			    sysctl_number("hw.backlight.lux", &mlx)) {
				at = append(line, at, sizeof(line), " ALS=");
				at = append(line, at, sizeof(line), source);
				at = append(line, at, sizeof(line), " mlx=");
				at = append_number(line, at, sizeof(line), mlx);
			}
			append(line, at, sizeof(line), "\n");
			say(line);
		}
		if (ready == 45) {
			passed = restarted && (m.streaming & (inertial | light)) == (inertial | light);
			break;
		}
	}
	say(passed ? "sensor-test: ALS startup, pause and restart OK\n" : "sensor-test: ALS sequence incomplete\n");
	if (passed) {
		uint32_t streams = mag_test(inertial | light);
		proximity_test(streams);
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
