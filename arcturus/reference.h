#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

// Both the engine C ABI and the Metal client use these shaders at 64x64.
enum { side = 64 };

// tri_color_vs.ll paints a square. Compare BGRA bytes to the analytic
// barycentric weights at each pixel centre. Either triangle can own an edge.
static bool matches(uint32_t pixel, int x, int y, bool lower) {
    const int r = lower ? y - x : y, g = lower ? x : x - y;
    const int bgra[] = {2 * side - r - g, g, r};
    if (pixel >> 24 != 255) return false;
    for (int c = 0; c < 3; ++c) {
        int want = (bgra[c] * 255 + side) / (2 * side);
        if (abs((int)((pixel >> (8 * c)) & 255) - want) > 1) return false;
    }
    return true;
}

// tri_tex_fs samples the interpolated red/green weights as (u,v).
// The diagonal can belong to either triangle.
static bool sample_matches(const uint32_t *pixels, uint32_t pixel, int i, int j) {
    int u = j > i ? j - i : j;
    int v = j > i ? i : i - j;
    return pixel == pixels[v * side + u] || (i == j && pixel == pixels[i * side]);
}
