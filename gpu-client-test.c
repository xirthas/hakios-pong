/* A static test init for the persistent A730 backend. Use the same Mach
 * messages as qemu-init's draw command, with the BoardGPU.cpp MSM ABI. */
#define start_with_stack shell_start
#include "shell.h"
#undef start_with_stack
#include "workers.h"
#include "client.h"

enum { PAGE = 16384, ROUNDS = 3, STORES = 256 };
struct bo { uint32_t flags, handle; uint64_t presumed; };
struct command { uint32_t type, index, offset, size, pad, reloc_count; uint64_t relocs; };
struct submit {
	uint32_t flags, fence, buffers, commands;
	uint64_t bos, cmds;
	int32_t fd;
	uint32_t queue;
	uint64_t in, out;
	uint32_t n_in, n_out, stride, pad;
};

static int
method(uint32_t client, uint32_t selector, void *request, uint32_t size)
{
	long rc = connect_method(client, selector, NULL, 0, request, size, NULL, 0, request, size);
	if (rc) {
		say("gpu-test: failed selector "); say_number(selector);
		say(" code "); say_number((uint32_t)rc); say("\n");
	}
	return rc == 0;
}

static int
map_page(uint32_t client, struct bo *bo, uint32_t *page)
{
	struct { uint64_t address, bytes; uint32_t handle, flags; } host = {
		(uint64_t)page, PAGE, 0, bo->flags == 1 ? 2u : 0u /* GPU_READONLY on the IB */
	};
	if (!method(client, 0x7c, &host, sizeof(host)) || !host.handle) {
		return 0;
	}
	bo->handle = host.handle;
	struct { uint32_t handle, info; uint64_t value; uint32_t length, pad; } info = { host.handle, 1, 0, 0, 0 };
	if (!method(client, 0x43, &info, sizeof(info)) || !info.value || (info.value & 4095)) {
		return 0;
	}
	bo->presumed = info.value;
	return 1;
}

/* A second IB on the last job in each batch fills a 32x32 BGRA
 * rectangle in the output page. The client supplies only its own IOVA. */
static unsigned
fill_ib(uint32_t *ib, uint64_t dst, uint32_t color)
{
	const uint32_t solid = 0x10f03080;
	const uint32_t regs[][2] = {
		{ 0x88e5, 0x80000000 }, /* four CCUs, sysmem */
		{ 0x8c01, 0 }, { 0x8c00, solid }, { 0x8400, solid },
		{ 0xb2d2, 1u << 29 }, { 0xa9bf, 0xf180 }, /* TPL1 and SP */
		{ 0x8c17, 0x430 }, { 0x8c18, (uint32_t)dst }, { 0x8c19, dst >> 32 },
		{ 0x8c1a, 2 }, /* 128 bytes per row */
		{ 0x8405, 0 }, { 0x8406, 0x001f001f },
		{ 0x8c2c, (color >> 16) & 255 }, { 0x8c2d, (color >> 8) & 255 },
		{ 0x8c2e, color & 255 }, { 0x8c2f, color >> 24 }
	};
	unsigned n = 0;
	/* Match the start of a Freedreno A7xx IB. A BR-only submission
	 * stalls here if the other command processor missed the IB. */
	ib[n++] = 0x70e30001; /* CP_SET_MODE */
	ib[n++] = 0;
	ib[n++] = 0x70970001; /* CP_THREAD_CONTROL */
	ib[n++] = 0x08000001; /* select BR, disable concurrent binning */
	ib[n++] = 0x70e50001; /* CP_SET_MARKER, BLIT2DSCALE */
	ib[n++] = 12;
	for (unsigned i = 0; i < sizeof(regs) / sizeof(regs[0]); i++) {
		uint32_t regno = regs[i][0];
		uint32_t parity = !__builtin_parity(regno);
		ib[n++] = 0x40000001 | (parity << 27) | (regno << 8);
		ib[n++] = regs[i][1];
	}
	ib[n++] = 0x702c0001; /* CP_BLIT, solid source */
	ib[n++] = 3;
	ib[n++] = 0x70460001; /* CP_EVENT_WRITE, CCU_CLEAN_COLOR */
	ib[n++] = 33;
	return n * 4;
}

static int
exercise(uint32_t client)
{
	struct { uint32_t pipe, param; uint64_t value; uint32_t length, pad; } chip = { 0x10, 3, 0, 0, 0 };
	if (!method(client, 0x40, &chip, sizeof(chip)) || (uint32_t)chip.value != 0x07030002) {
		return 0;
	}
	say("gpu-test: HakiosGPU A730v3 open\n");
	/* Retain the old pages to catch writes through stale SMMU entries.
	 * Map different physical pages at the same pair of IOVAs each round. */
	long mem = syscall6(197 /* mmap */, 0, ROUNDS * 2 * PAGE, 3, 0x1002, -1, 0);
	if (mem < 0 || (mem & (PAGE - 1))) {
		return 0;
	}
	uint32_t last = 0, timed = 0;
	uint64_t gpu_us = 0;
	const uint32_t colors[ROUNDS] = { 0xffe06020, 0xff20b870, 0xff2070e0 };
	uint64_t first = 0;
	for (unsigned r = 0; r < ROUNDS; r++) {
		uint32_t *ib = (uint32_t *)(mem + r * 2 * PAGE);
		uint32_t *out = ib + PAGE / 4;
		struct bo bos[2] = { { .flags = 1 }, { .flags = 2 } };
		out[1023] = 0x88776655;
		out[2048] = 0x44332211;
		out[0] = 0x11223344;
		out[STORES + 1] = 0x55667788;
		if (!map_page(client, &bos[0], ib) || !map_page(client, &bos[1], out) ||
		    (r && bos[1].presumed != first)) {
			return 0;
		}
		first = bos[1].presumed;
		unsigned bytes = fill_ib(ib + 1024, first + 4096, colors[r]);
		for (unsigned i = 0; i < STORES; i++) {
			uint64_t at = first + 4 * (i + 1);
			ib[4 * i] = 0x703d8003; /* CP_MEM_WRITE, three payload words */
			ib[4 * i + 1] = (uint32_t)at;
			ib[4 * i + 2] = at >> 32;
			ib[4 * i + 3] = 0x7ace0000 + r * STORES + i;
		}
		for (unsigned i = 0; i < STORES; i++) {
			struct command cmd[] = {
				{ .type = 1, .offset = 16 * i, .size = 16 },
				{ .type = 1, .offset = 4096, .size = bytes }
			};
			struct submit job = { .flags = 0x10, .buffers = 2, .commands = i + 1 == STORES ? 2 : 1,
			    .bos = (uint64_t)bos, .cmds = (uint64_t)cmd, .fd = -1 };
			if (!method(client, 0x46, &job, sizeof(job)) || job.fence != last + 1) {
				return 0;
			}
			last = job.fence;
			/* Bound in-flight work. The kernel clamps the absolute
			 * deadline to its own five-second patience limit. */
			if (i == 0 || (i + 1) % 32 == 0) {
				struct { uint32_t fence, flags; int64_t seconds, ns; uint32_t queue, pad; } wait = {
					.fence = last, .seconds = INT64_MAX
				};
				if (!method(client, 0x47, &wait, sizeof(wait))) {
					return 0;
				}
			}
		}
		for (unsigned j = 0; j <= r; j++) {
			volatile uint32_t *check = (volatile uint32_t *)(mem + (2 * j + 1) * PAGE);
			if (check[0] != 0x11223344 || check[STORES + 1] != 0x55667788 ||
			    check[1023] != 0x88776655 || check[2048] != 0x44332211) {
				return 0;
			}
			for (unsigned i = 0; i < 1024; i++) {
				if (check[1024 + i] != colors[j]) {
					say("gpu-test: bad fill pixel "); say_number(i); say(" got "); say_number(check[1024 + i]); say("\n");
					return 0;
				}
			}
			for (unsigned i = 0; i < STORES; i++) {
				if (check[i + 1] != 0x7ace0000 + j * STORES + i) {
					say("gpu-test: bad store "); say_number(i); say(" got "); say_number(check[i + 1]); say("\n");
					return 0;
				}
			}
		}
		for (unsigned j = 0; j < 2; j++) {
			uint32_t close[2] = { bos[j].handle, 0 };
			if (!method(client, 0x09, close, sizeof(close))) {
				return 0;
			}
		}
		/* The driver's own periodic report also consumes these counters.
		 * Sample before each pause. Completion is proved by the fences,
		 * all output words and both guard pairs, independently of timing. */
		struct { uint64_t us; uint32_t submissions, buckets[7]; } worked = { 0 };
		if (!method(client, 0x7d, &worked, sizeof(worked))) {
			return 0;
		}
		timed += worked.submissions;
		gpu_us += worked.us;
		say("gpu-test: verified 32x32 fill and fence "); say_number(last); say(" IOVA "); say_number(first); say("\n");
		if (r + 1 < ROUNDS) {
			sleep_us(3000000);
		}
	}
	say("gpu-test: sampled "); say_number(timed); say(" jobs in "); say_number(gpu_us); say(" GPU us\n");
	return last == ROUNDS * STORES;
}

static void
test_gpu(void)
{
	union message msg;
	long code;
	uint32_t host = (uint32_t)trap8(TRAP_host_self, 0, 0, 0, 0, 0, 0, 0, 0);
	uint32_t main_port = call_for_port(host, MIG_host_get_io_main, &msg, sizeof(struct header), &code);
	uint32_t service = main_port ? service_of_class(main_port, "HakiosGPU") : 0;
	uint32_t client = service ? open_service(service) : 0;
	if (!client) {
		say("gpu-test: cannot open HakiosGPU (need gpu=1)\n");
	} else {
		say(exercise(client) ? "gpu-test: PASS\n" : "gpu-test: FAIL\n");
	}
	release(client);
	release(service);
	release(main_port);
	release(host);
}

void start_with_stack(long *stack);
void
start_with_stack(long *stack)
{
	if (syscall6(SYS_getpid, 0, 0, 0, 0, 0, 0) == 1) {
		long fd = syscall6(SYS_open, (long)"/dev/console", O_RDWR | O_NOCTTY, 0, 0, 0, 0);
		if (fd >= 0) {
			console = (int)fd;
			sleep_us(1000000);
			test_gpu();
			syscall6(SYS_close, fd, 0, 0, 0, 0, 0);
		}
	}
	shell_start(stack);
}
