// Exercise Arcturus through the same public ABI as its Metal client. No fake
// transport, precompiled Adreno instructions or OpenGL fallback in this job.
#include <CoreFoundation/CoreFoundation.h>
#include <IOSurface/IOSurfaceRef.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "arcturus-engine/arcturus_engine.h"
#include "fill_id_bc.hpp"
#include "tri_color_vs_bc.hpp"
#include "tri_color_fs_bc.hpp"
#include "tri_tex_fs_bc.hpp"

using namespace arcturus::engine::kernels;
#define CHECK(test) do { if (!(test)) { printf("arc-test: FAIL line %d %s: %s\n", __LINE__, #test, arcturus_engine_error()); exit(1); } } while (0)

static void finish(arcturus_engine_cb *cb, const char *label) {
    arcturus_engine_cb_commit(cb, nullptr, nullptr);
    arcturus_engine_cb_wait(cb);
    unsigned fence = arcturus_engine_cb_fence(cb);
    printf("arc-test: %s fence %u status %d %s\n", label, fence, arcturus_engine_cb_status(cb), arcturus_engine_cb_error(cb));
    CHECK(fence && arcturus_engine_cb_status(cb) == ARCTURUS_ENGINE_COMPLETED);
    arcturus_engine_cb_free(cb);
}

static bool compute(arcturus_engine_device *device, arcturus_engine_queue *queue) {
    auto kernel = arcturus_engine_kernel_compile_bitcode(fill_id_bc, fill_id_bc_size);
    CHECK(kernel);
    constexpr unsigned count = 4096, seed = 0x42971u;
    arcturus_engine_buffer *buffers[] = {arcturus_engine_buffer_new(device, (count + 1) * 4),
                                         arcturus_engine_buffer_new(device, 4)};
    CHECK(buffers[0] && buffers[1]);
    auto words = static_cast<uint32_t *>(arcturus_engine_buffer_contents(buffers[0]));
    auto arg = static_cast<uint32_t *>(arcturus_engine_buffer_contents(buffers[1]));
    CHECK(words && arg);
    *arg = seed;
    words[count] = 0xfedcba98;
    const unsigned groups[] = {count / 64, 1, 1}, threads[] = {64, 1, 1};
    auto cb = arcturus_engine_cb_new(queue);
    CHECK(cb && !arcturus_engine_cb_dispatch(cb, kernel, groups, threads, buffers, nullptr, 2));
    printf("arc-test: AIR compute compiled\n");
    finish(cb, "compute");
    unsigned bad = 0;
    for (unsigned i = 0; i < count; ++i) {
        uint32_t expected = i * 0x9e3779b1u + seed;
        if (words[i] != expected && ++bad <= 3)
            printf("arc-test: word %u got %#x expected %#x\n", i, words[i], expected);
    }
    CHECK(words[count] == 0xfedcba98 && *arg == seed);
    printf("arc-test: compute mismatches %u/%u guard OK\n", bad, count);
    for (auto buffer : buffers) arcturus_engine_buffer_free(buffer);
    arcturus_engine_kernel_free(kernel);
    return bad == 0;
}

constexpr int side = 64;
static IOSurfaceRef surface() {
    auto props = CFDictionaryCreateMutable(nullptr, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CHECK(props);
    const CFStringRef keys[] = {kIOSurfaceWidth, kIOSurfaceHeight, kIOSurfaceBytesPerElement,
                                kIOSurfaceBytesPerRow, kIOSurfacePixelFormat};
    const int values[] = {side, side, 4, side * 4, 0x42475241};
    for (unsigned i = 0; i < sizeof(keys) / sizeof(*keys); ++i) {
        auto n = CFNumberCreate(nullptr, kCFNumberIntType, values + i);
        CHECK(n);
        CFDictionarySetValue(props, keys[i], n);
        CFRelease(n);
    }
    auto s = IOSurfaceCreate(props);
    CFRelease(props);
    CHECK(s && IOSurfaceGetBytesPerRow(s) == 4 * side && IOSurfaceGetAllocSize(s) >= side * side * 4);
    CHECK(!IOSurfaceLock(s, 0, nullptr));
    memset(IOSurfaceGetBaseAddress(s), 0x55, side * side * 4);
    CHECK(!IOSurfaceUnlock(s, 0, nullptr));
    return s;
}

// tri_color_vs.ll paints a square. Compare BGRA bytes to the analytic
// barycentric weights at each pixel centre. Either triangle can own an edge.
static bool matches(uint32_t pixel, int x, int y, bool lower) {
    const int r = lower ? y - x : y, g = lower ? x : x - y;
    const int bgra[] = {2 * side - r - g, g, r};
    if (pixel >> 24 != 255) return false;
    for (int c = 0; c < 3; ++c) {
        int want = (bgra[c] * 255 + side) / (2 * side);
        if (abs(int((pixel >> (8 * c)) & 255) - want) > 1) return false;
    }
    return true;
}

static bool exercise(arcturus_engine_device *device, arcturus_engine_queue *queue) {
    constexpr unsigned bgra8 = 80;
    auto program = arcturus_engine_program_new_bitcode(tri_color_vs_bc, tri_color_vs_bc_size,
                                                        tri_color_fs_bc, tri_color_fs_bc_size, bgra8);
    CHECK(program);
    IOSurfaceRef s = surface();
    unsigned id = IOSurfaceGetID(s);
    auto target = arcturus_engine_texture_new_iosurface(device, id, 0, bgra8, side, side, 5);
    CHECK(target);
    arcturus_engine_render_pass pass{};
    pass.color0 = target;
    pass.store_action = 1;
    auto cb = arcturus_engine_cb_new(queue);
    CHECK(cb && !arcturus_engine_cb_draw(cb, program, &pass, nullptr, nullptr, 3, 0, 6, 1,
                                         nullptr, nullptr, 0, nullptr, nullptr, 0));
    printf("arc-test: AIR vertex + fragment compiled, IOSurface %u BGRA8\n", id);
    finish(cb, "draw");
    // Cross a compute dispatch before sampling the first render target.
    // No CPU lock, staging copy or readback between GPU passes.
    bool computed = compute(device, queue);
    auto sample = arcturus_engine_program_new_bitcode(tri_color_vs_bc, tri_color_vs_bc_size,
                                                       tri_tex_fs_bc, tri_tex_fs_bc_size, bgra8);
    CHECK(sample);
    IOSurfaceRef dest = surface();
    unsigned destId = IOSurfaceGetID(dest);
    CHECK(destId != id);
    auto output = arcturus_engine_texture_new_iosurface(device, destId, 0, bgra8, side, side, 4);
    CHECK(output);
    arcturus_engine_sampler_desc desc{};
    desc.normalized_coordinates = 1;
    desc.max_anisotropy = 1;
    desc.compare_function = 7;
    auto sampler = arcturus_engine_sampler_new(device, &desc);
    CHECK(sampler);
    pass.color0 = output;
    cb = arcturus_engine_cb_new(queue);
    CHECK(cb && !arcturus_engine_cb_draw2(cb, sample, &pass, nullptr, nullptr, 3, 0, 6, 1,
                                          nullptr, nullptr, 0, nullptr, nullptr, 0, &target, 1, &sampler, 1));
    printf("arc-test: sample IOSurface %u into %u\n", id, destId);
    finish(cb, "sample");
    CHECK(!IOSurfaceLock(dest, kIOSurfaceLockReadOnly, nullptr));
    auto sampled = static_cast<const uint32_t *>(IOSurfaceGetBaseAddress(dest));
    CHECK(!IOSurfaceLock(s, kIOSurfaceLockReadOnly, nullptr));
    auto pixels = static_cast<const uint32_t *>(IOSurfaceGetBaseAddress(s));
    unsigned bad = 0;
    for (int j = 0; j < side; ++j) for (int i = 0; i < side; ++i) {
        uint32_t pixel = pixels[j * side + i];
        int x = 2 * i + 1, y = 2 * j + 1;
        if (matches(pixel, x, y, j > i) || (i == j && matches(pixel, x, y, true))) continue;
        if (++bad <= 3) printf("arc-test: pixel (%d,%d) got %#x\n", i, j, pixel);
    }
    // tri_tex_fs samples the interpolated red/green weights as (u,v).
    // For pixel centres and a 64x64 nearest sampler this maps to integers.
    unsigned wrong = 0;
    for (int j = 0; j < side; ++j) for (int i = 0; i < side; ++i) {
        uint32_t pixel = sampled[j * side + i];
        int u = j > i ? j - i : j;
        int v = j > i ? i : i - j;
        if (pixel == pixels[v * side + u] || (i == j && pixel == pixels[i * side])) continue;
        if (++wrong <= 3) printf("arc-test: sample (%d,%d) got %#x expected %#x\n", i, j, pixel, pixels[v * side + u]);
    }
    CHECK(!IOSurfaceUnlock(dest, kIOSurfaceLockReadOnly, nullptr));
    CHECK(!IOSurfaceUnlock(s, kIOSurfaceLockReadOnly, nullptr));
    printf("arc-test: sample mismatches %u/%d\n", wrong, side * side);
    arcturus_engine_sampler_free(sampler);
    arcturus_engine_texture_free(output);
    CFRelease(dest);
    arcturus_engine_program_free(sample);
    printf("arc-test: draw mismatches %u/%d\n", bad, side * side);
    arcturus_engine_texture_free(target);
    CFRelease(s);
    arcturus_engine_program_free(program);
    return computed && bad == 0 && wrong == 0;
}

int main() {
    setbuf(stdout, nullptr);
    printf("arc-test: opening HakiosGPU\n");
    auto device = arcturus_engine_open();
    CHECK(device && arcturus_engine_has_compiler());
    unsigned chip = unsigned(arcturus_engine_gpu_id(device));
    printf("arc-test: chip %#x compiler %s\n", chip, arcturus_engine_compiler_build());
    CHECK(chip == 0x07030002);
    auto queue = arcturus_engine_queue_new(device);
    CHECK(queue);
    bool passed = exercise(device, queue);
    arcturus_engine_queue_free(queue);
    arcturus_engine_close(device);
    CHECK(passed);
    printf("arc-test: PASS\n");
    return 0;
}
