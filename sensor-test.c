/* Query SSC through the same sysctls as a user-space client. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"
#include "motion.h"
#include "backlight_core.h"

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

/* Use the cumulative value, since one report may cover multiple steps.
 * A new subscription can start a new counter. */
static int
read_steps(const struct hakios_motion *m, uint32_t *steps)
{
	const struct hakios_motion_sample *s = &m->sample[HAKIOS_MOTION_STEPS];
	float total;
	__builtin_memcpy(&total, &s->v[0], sizeof(total));
	if (!s->count || !(total >= 0 && total < 0x1p32f) || (uint32_t)total != total) return 0;
	*steps = (uint32_t)total;
	return 1;
}

static int
live_requested(const char *option)
{
	char args[2048];
	if (!sysctl_string("kern.bootargs", args, sizeof(args))) return 0;
	for (char *p = args; *p;) {
		while (*p == ' ') p++;
		char *word = p;
		while (*p && *p != ' ') p++;
		if (*p) *p++ = 0;
		if (same(word, option)) return 1;
	}
	return 0;
}

/* Use the video console. Draw only the digits that changed to avoid
 * flooding the loader log. Each pixel occupies 6 x 3 character cells. */
static void
live_digits(uint32_t value, uint32_t previous)
{
	static const unsigned char glyph[10][5] = {
		{7,5,5,5,7}, {2,6,2,2,7}, {7,1,7,4,7}, {7,1,7,1,7}, {5,5,7,1,1},
		{7,4,7,1,7}, {7,4,7,5,7}, {7,1,1,1,1}, {7,5,7,5,7}, {7,5,7,1,7},
	};
	if (value > 999) return;
	for (unsigned d = 0, div = 100; d < 3; d++, div /= 10) {
		unsigned digit = value / div % 10;
		if (previous <= 999 && previous / div % 10 == digit) continue;
		for (unsigned y = 0; y < 15; y++) {
			char line[96];
			size_t at = append(line, 0, sizeof(line), "\033[");
			at = append_number(line, at, sizeof(line), 60 + y);
			at = append(line, at, sizeof(line), ";");
			at = append_number(line, at, sizeof(line), 35 + 24 * d);
			at = append(line, at, sizeof(line), "H");
			for (unsigned x = 0; x < 3; x++) {
				int on = glyph[digit][y / 3] & (4u >> x);
				at = append(line, at, sizeof(line), on ? "\033[47m      " : "\033[40m      ");
			}
			append(line, at, sizeof(line), "\033[0m");
			say(line);
		}
	}
}

/* Keep one subscription throughout. A change on screen means the hub
 * reported a new total. Do not generate steps from acceleration here. */
static void
live_steps(void)
{
	const uint32_t bit = 1u << HAKIOS_MOTION_STEPS;
	struct hakios_motion m;
	uint32_t total = 0, previous = 1000;
	say("sensor-test: waiting for the pedometer\n");
	for (unsigned i = 0; ; i++) {
		if (i >= 300 || !read_motion(&m)) {
			say("sensor-test: no pedometer report\n");
			return;
		}
		if ((m.streaming & bit) && read_steps(&m, &total)) break;
		sleep_us(100000);
	}
	say("\033[2J\033[95;r\033[55;54H P O N G    /    S T E P S ");
	int64_t end = now_us() + 90000000;
	unsigned last = 0;
	for (;;) {
		int64_t left = end - now_us();
		if (left <= 0) break;
		if (!read_motion(&m) || !(m.streaming & bit) || !read_steps(&m, &total) || total > 999) {
			say("\033[80;51H   SENSOR UNAVAILABLE        \033[r\033[96;1H\n");
			return;
		}
		unsigned seconds = (unsigned)((left + 999999) / 1000000);
		if (seconds != last || previous != total) {
			if (previous != total) live_digits(total, previous);
			char line[128];
			size_t at = append(line, 0, sizeof(line), "\033[80;51H   LIVE   /   ");
			at = append_number(line, at, sizeof(line), seconds);
			at = append(line, at, sizeof(line), " s remaining    \033[96;1Hsensor-test: live steps=");
			at = append_number(line, at, sizeof(line), total);
			at = append(line, at, sizeof(line), " remaining=");
			at = append_number(line, at, sizeof(line), seconds);
			append(line, at, sizeof(line), "   \n");
			say(line);
			last = seconds;
			previous = total;
		}
		sleep_us(100000);
	}
	say("\033[80;51H     DONE   /   FINAL COUNT       \033[r\033[96;1H\nsensor-test: live steps finished\n");
}

static int
set_auto(uint32_t value)
{
	const char *key = "hw.backlight.auto";
	return !syscall6(SYS_sysctlbyname, (long)key, (long)length(key), 0, 0, (long)&value, sizeof(value));
}

/* The backlight retains its last reading on unsubscribe. Require a live
 * SSC stream and a hardware source before switching out of manual mode. */
static int
light_ready(void)
{
	struct hakios_motion m;
	char source[48];
	return read_motion(&m) && (m.streaming & (1u << HAKIOS_MOTION_LIGHT)) &&
	    m.sample[HAKIOS_MOTION_LIGHT].count &&
	    sysctl_string("hw.backlight.als", source, sizeof(source)) && same(source, "stk_stk3bcx");
}

/* apply() publishes shown before the DCS transfer finishes and raw
 * afterwards. Retry a split sample during a ramp. Use the same conversion
 * as the driver with the normal DBV range from pong/board.dts. */
static int
read_brightness(uint64_t *shown, uint64_t *raw)
{
	for (unsigned i = 0; i < 10; i++) {
		if (!sysctl_number("hw.backlight.shown", shown) || *shown > BL_LEVEL_MAX ||
		    !sysctl_number("hw.backlight.raw", raw)) return 0;
		if (*raw == bl_level_to_raw((uint32_t)*shown, 10, 4079)) return 1;
		sleep_us(5000);
	}
	return 0;
}

static void
live_brightness(void)
{
	char backend[16];
	uint64_t saved, level, initial_raw, automatic, offset, mlx, shown, raw;
	const char *key = "hw.backlight.auto";
	if (!sysctl_string("hw.backlight.backend", backend, sizeof(backend)) || !same(backend, "dcs") ||
	    !sysctl_number(key, &saved) || !sysctl_number("hw.backlight.level", &level)) {
		say("auto-test: need hardware brightness (backlight=2)\n");
		return;
	}
	say("auto-test: waiting for STK3BCX\n");
	for (unsigned i = 0; i < 450 && !light_ready(); i++) sleep_us(100000);
	if (!light_ready() || !read_brightness(&shown, &initial_raw) || (!saved && shown != level)) {
		say("auto-test: missing light stream or panel output\n");
		return;
	}
	if (!saved && !set_auto(1)) {
		say("auto-test: cannot enable automatic brightness\n");
		return;
	}
	say("\033[2J\033[95;r\033[55;54H AUTO BRIGHTNESS   /   % \033[96;1H\nauto-test: STK3BCX + DCS\n");
	if (sysctl_number("hw.backlight.offset", &offset)) {
		int32_t shift = (int32_t)offset;
		say(shift < 0 ? "auto-test: offset=-" : "auto-test: offset=");
		say_number(shift < 0 ? -(int64_t)shift : shift);
		say("\n");
	}
	uint32_t previous = 1000;
	int64_t end = now_us() + 90000000;
	int ok = 1;
	while (now_us() < end) {
		if (!light_ready() || !sysctl_number(key, &automatic) || !automatic ||
		    !sysctl_number("hw.backlight.lux", &mlx) || !read_brightness(&shown, &raw)) {
			ok = 0;
			break;
		}
		uint32_t percent = (uint32_t)(shown + 5) / 10;
		if (percent != previous) live_digits(percent, previous);
		previous = percent;
		char line[192];
		int64_t left = end - now_us();
		size_t at = append(line, 0, sizeof(line), "\033[80;47H LIVE   /   ");
		at = append_number(line, at, sizeof(line), left > 0 ? (left + 999999) / 1000000 : 0);
		at = append(line, at, sizeof(line), " s    /    ");
		uint64_t hundredths = (mlx + 5) / 10;
		at = append_number(line, at, sizeof(line), hundredths / 100);
		at = append(line, at, sizeof(line), hundredths % 100 < 10 ? ".0" : ".");
		at = append_number(line, at, sizeof(line), hundredths % 100);
		at = append(line, at, sizeof(line), " lux      \033[96;1Hauto-test: mlx=");
		at = append_number(line, at, sizeof(line), mlx);
		at = append(line, at, sizeof(line), " shown=");
		at = append_number(line, at, sizeof(line), shown);
		at = append(line, at, sizeof(line), " raw=");
		at = append_number(line, at, sizeof(line), raw);
		append(line, at, sizeof(line), "       \n");
		say(line);
		sleep_us(500000);
	}
	say("\033[80;47H          END OF AUTO TEST                  \033[r\033[96;1H\n");
	if (!saved) {
		int off = set_auto(0);
		sleep_us(2000000);
		if (!off || !sysctl_number(key, &automatic) || automatic ||
		    !sysctl_number("hw.backlight.offset", &offset) || offset ||
		    !read_brightness(&shown, &raw) || shown != level || raw != initial_raw) {
			say("auto-test: manual brightness restore failed\n");
			return;
		}
		say("auto-test: manual brightness restored\n");
	}
	say(ok ? "auto-test: observation complete\n" : "auto-test: light or display unavailable\n");
}

static void
step_test(uint32_t base)
{
	const uint32_t bit = 1u << HAKIOS_MOTION_STEPS;
	struct hakios_motion m;
	const struct hakios_motion_sample *s = &m.sample[HAKIOS_MOTION_STEPS];
	uint32_t total, first, reports;
	if (!read_motion(&m) || !(m.streaming & bit) || !read_steps(&m, &first)) goto fail;
	total = first;
	reports = s->count;
	say("sensor-test: walk in place for 20 steps, then rest\n");
	for (unsigned sec = 1; sec <= 60; sec++) {
		sleep_us(1000000);
		uint32_t next;
		if (!read_motion(&m) || !(m.streaming & bit) || !read_steps(&m, &next) || next < total) goto fail;
		if (reports != s->count || sec % 10 == 0) {
			char line[128];
			size_t at = append(line, 0, sizeof(line), "sensor-test: step reports=");
			at = append_number(line, at, sizeof(line), s->count);
			at = append(line, at, sizeof(line), " steps=");
			at = append_number(line, at, sizeof(line), next);
			at = append(line, at, sizeof(line), " delta=");
			at = append_number(line, at, sizeof(line), next - first);
			append(line, at, sizeof(line), "\n");
			say(line);
		}
		total = next;
		reports = s->count;
	}
	say(total > first ? "sensor-test: step count advanced\n" : "sensor-test: no step increase observed\n");
	if (request(base)) goto fail;
	sleep_us(2000000);
	if (!read_motion(&m) || (m.streaming & bit)) goto fail;
	reports = s->count;
	sleep_us(3000000);
	if (!read_motion(&m) || (m.streaming & bit) || reports != s->count || request(base | bit)) goto fail;
	sleep_us(3000000);
	if (!read_motion(&m) || !(m.streaming & bit) || reports == s->count || !read_steps(&m, &total)) goto fail;
	char line[96];
	size_t at = append(line, 0, sizeof(line), "sensor-test: pedometer pause and restart OK, steps=");
	at = append_number(line, at, sizeof(line), total);
	append(line, at, sizeof(line), "\n");
	say(line);
	return;
fail:
	say("sensor-test: pedometer sequence incomplete\n");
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
	/* Keep the pedometer subscribed throughout the ALS test. */
	const uint32_t inertial = (1u << HAKIOS_MOTION_ACCEL) | (1u << HAKIOS_MOTION_GYRO);
	const uint32_t light = 1u << HAKIOS_MOTION_LIGHT;
	const uint32_t steps = 1u << HAKIOS_MOTION_STEPS;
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
			if (request(inertial | steps)) break;
		}
		if (ready == 21) paused = count;
		if (ready == 25) {
			if (!before || count != paused || (m.streaming & light) || request(inertial | light | steps)) break;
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
		step_test(inertial | light);
		uint32_t streams = mag_test(inertial | light | steps);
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
			if (live_requested("auto_live=1")) live_brightness();
			else if (live_requested("steps_live=1")) live_steps();
			else sensor_test();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
