/* Read the kernel's battery values across two firmware poll intervals. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"

static void
sample(void)
{
	static const struct { const char *label, *name; } fields[] = {
		{ "battery-test: SOC=", "kern.hakios.battery_soc" },
		{ "% mV=", "kern.hakios.battery_voltage_mv" },
		{ " mA=", "kern.hakios.battery_current_ma" },
		{ " C=", "kern.hakios.battery_temperature_c" },
		{ " present=", "kern.hakios.battery_present" },
		{ " external=", "kern.hakios.battery_charger_present" },
		{ " charging=", "kern.hakios.battery_charging" },
		{ " estimated=", "kern.hakios.battery_soc_estimated" },
		{ " dsp=", "kern.hakios.battery_from_dsp" },
		{ " full_uAh=", "kern.hakios.battery_full_uah" },
		{ " design_uAh=", "kern.hakios.battery_design_uah" },
		{ " cycles=", "kern.hakios.battery_cycles" },
		{ " shown_tenths=", "kern.hakios.battery_shown" },
	};
	char line[256];
	size_t at = 0;
	for (unsigned i = 0; i < sizeof(fields) / sizeof(fields[0]); i++) {
		uint64_t raw;
		at = append(line, at, sizeof(line), fields[i].label);
		if (!sysctl_number(fields[i].name, &raw)) {
			at = append(line, at, sizeof(line), "?");
			continue;
		}
		/* sysctl_number zero-extends the signed current and temperature. */
		int64_t value = (int32_t)raw;
		if (value < 0) {
			at = append(line, at, sizeof(line), "-");
			value = -value;
		}
		at = append_number(line, at, sizeof(line), (uint64_t)value);
	}
	append(line, at, sizeof(line), "\n");
	say(line);
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			for (unsigned i = 0; i < 3; i++) {
				sleep_us(i ? 6000000 : 1000000);
				sample();
			}
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
