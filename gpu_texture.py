"""Generate the raw Gen7 test texture, or verify its on-device screenshot."""
import struct

WIDTH, HEIGHT = 96, 64
SCALE = 7


def texture():
    """An asymmetric sunset, in top-down BGRA8 rows without GPU padding."""
    pixels = bytearray(WIDTH * HEIGHT * 4)

    def put(x, y, rgb):
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            struct.pack_into('<I', pixels, (y * WIDTH + x) * 4, 0xff000000 | rgb)

    def gradient(y, length, a, b):
        return sum((((a >> s & 255) * (length - y) + (b >> s & 255) * y) // length) << s
                   for s in (0, 8, 16))

    # Off-centre sun, reflections and staggered ridges make a UV flip obvious.
    for y in range(HEIGHT):
        if y < 22:
            color = gradient(y, 22, 0x201657, 0xdc537f)
        elif y < 40:
            color = gradient(y - 22, 18, 0xdc537f, 0xffb565)
        else:
            color = gradient(y - 40, 23, 0xbe5683, 0x282465)
        for x in range(WIDTH):
            put(x, y, color)
            if (x - 63)**2 + (y - 26)**2 <= 11**2:
                put(x, y, gradient(y - 15, 22, 0xfff9c2, 0xff9a41))
            if y >= 40:
                if (x + y * 13) % 29 < 5 and y % 3:
                    put(x, y, 0xe57393 if y < 49 else 0x855195)
                if abs(x - 63 + (y * 7 % 5) - 2) <= (64 - y) // 2 and y % 3 != 1:
                    put(x, y, 0xffbf6a if y < 49 else 0xfa8174)

    for x, y in [(5, 10), (14, 5), (21, 13), (31, 8), (41, 15), (50, 3),
                 (58, 11), (73, 6), (86, 13), (91, 4)]:
        put(x, y, 0xfff1bc)
        if x in (14, 73):
            for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
                put(x + dx, y + dy, 0xff9ca7)

    def ridge(points, color, bottom):
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            for x in range(x0, x1):
                top = y0 + (y1 - y0) * (x - x0) // (x1 - x0)
                for y in range(top, bottom):
                    put(x, y, color)

    ridge([(0, 33), (17, 18), (30, 29), (40, 24), (58, 37), (78, 28), (96, 35)], 0x8c407e, 40)
    ridge([(0, 22), (13, 30), (19, 27), (42, 38), (62, 40), (79, 33),
           (90, 23), (96, 27)], 0x4b2b71, 40)
    ridge([(0, 32), (22, 39), (46, 44), (47, 45)], 0x261d51, 45)
    ridge([(0, 47), (12, 49), (25, 58), (53, 64), (73, 60), (96, 46)], 0x100f32, 64)
    for x, base, size in [(1, 51, 23), (9, 54, 32), (18, 57, 19), (25, 60, 12),
                          (79, 59, 10), (86, 57, 17), (94, 52, 23)]:
        for i in range(size):
            branch = (i // 3 - (i // 6)) if i < size - 3 else 0
            if i % 6 == 5:
                branch += 1
            for dx in range(-branch, branch + 1):
                put(x + dx, base - size + i, 0x100f32)
    return bytes(pixels)


def overlay():
    """Second draw for adreno7=10. All RGB values are premultiplied by alpha."""
    pixels = bytearray(WIDTH * HEIGHT * 4)

    def put(x, y, rgb, alpha=255):
        offset = 4 * (y * WIDTH + x)
        for channel in range(3):
            value = (rgb >> (8 * channel)) & 255
            pixels[offset + channel] = (value * alpha + 127) // 255
        pixels[offset + 3] = alpha

    # Overlap both the bright sun and dark foothills. The untouched sky
    # supplies fully transparent samples for checking destination retention.
    for cx, cy, radius, alpha in [(51, 22, 10, 64), (73, 28, 15, 128), (24, 35, 18, 96)]:
        for dy in range(-4, 2):
            for dx in range(-radius, radius + 1):
                if (dy == 0 or (dy == 1 and abs(dx) <= radius - 4)
                        or dx * dx + dy * dy <= 16
                        or (abs(dx) - 5)**2 + dy * dy <= 6):
                    put(cx + dx, cy + dy, 0xffe6ce, alpha)

    # Balloon with opaque vertical panels, translucent highlights and ropes.
    for y, radius in enumerate((3, 5, 6, 7, 8, 8, 9, 9, 9, 9, 9, 8, 8, 7, 6, 5, 4, 3, 2), 7):
        for dx in range(-radius, radius + 1):
            t = abs(dx) * 10 // radius
            rgb = 0xffedb5 if 3 <= t < 7 else (0x0b7795 if dx < 0 else 0x20cfc4)
            if y >= 23:
                rgb = 0x114165
            put(27 + dx, y, rgb, 192 if t == 10 and y < 23 else 255)
    for y in range(26, 29):
        for x in (25, 29):
            put(x, y, 0x261d51, 192)
    for y in range(29, 32):
        for x in range(25, 30):
            put(x, y, 0xf3a34e if y == 29 else 0x53224a)
    return bytes(pixels)


def _axis(length):
    # Map output pixel centres back to normalised texture coordinates.
    for i in range(length * SCALE):
        pos = max(0.0, min((i + 0.5) / SCALE - 0.5, length - 1))
        lo = int(pos)
        yield lo, min(lo + 1, length - 1), pos - lo


def _sample(source, x, y):
    x0, x1, fx = x
    y0, y1, fy = y
    a, b = source[y0 * WIDTH + x0], source[y0 * WIDTH + x1]
    c, d = source[y1 * WIDTH + x0], source[y1 * WIDTH + x1]
    return tuple(((1 - fx) * a[i] + fx * b[i]) * (1 - fy) +
                 ((1 - fx) * c[i] + fx * d[i]) * fy for i in range(4))


def _position(pixel, layer):
    """Find the foreground by its opaque texel centres, then check the whole frame separately."""
    anchors = [(i % WIDTH * SCALE + SCALE // 2, i // WIDTH * SCALE + SCALE // 2, p[2::-1])
               for i, p in enumerate(layer) if p[3] == 255]
    matches = []
    for t in range(61):
        right, up = 4 * t, round(40 * (1 - ((t - 30) / 30)**2))
        if all(abs(a - b) <= 2 for x, y, rgb in anchors if y >= up and x + right < WIDTH * SCALE
               for a, b in zip(pixel(x + right, y - up), rgb)):
            matches.append((right, up))
    if len(matches) != 1:
        raise ValueError('cannot identify a unique balloon position')
    return matches[0]


def verify(path, mode='nearest'):
    # Pillow reads the screenshot. The reference uses floating-point weights
    # and keeps the foreground unrounded until after source-over.
    from PIL import Image
    with Image.open(path) as image:
        frame = image.convert('RGB')
    width, height = frame.size
    if min(width, height) < 768:
        raise ValueError('frame is too small for the render target')
    w, h = WIDTH * SCALE, HEIGHT * SCALE
    left, top = (width - w) // 2, (height - h) // 2
    bounds = frame.getbbox()
    if not bounds or bounds[0] < left or bounds[1] < top or bounds[2] > left + w or bounds[3] > top + h:
        raise ValueError('empty frame or non-black border')
    base = list(struct.iter_unpack('4B', texture()))
    layer = list(struct.iter_unpack('4B', overlay())) if mode in ('blend', 'animation') else None
    right = up = 0
    if mode == 'animation':
        right, up = _position(lambda x, y: frame.getpixel((left + x, top + y)), layer)
        print(f'foreground moved {right} pixels right and {up} up')
    limit = 0 if mode == 'nearest' else 2
    xs = list(_axis(WIDTH))
    ys = list(_axis(HEIGHT))
    peak = over_one = 0
    for v, y in enumerate(ys):
        for u, x in enumerate(xs):
            if mode == 'nearest':
                bg = base[(v // SCALE) * WIDTH + u // SCALE]
            else:
                bg = _sample(base, x, y)
            if layer and u >= right and v + up < h:
                fg = _sample(layer, xs[u - right], ys[v + up])
                bg = tuple(fg[i] + round(bg[i]) * (1 - fg[3] / 255) for i in range(3))
            expected = tuple(round(bg[i]) for i in (2, 1, 0))
            actual = frame.getpixel((left + u, top + v))
            error = max(abs(a - b) for a, b in zip(expected, actual))
            peak = max(peak, error)
            over_one += error > 1
            if error > limit:
                raise ValueError(f'pixel {left + u},{top + v}: expected {expected}, got {actual}')
    print(f'{width}x{height}: verified {w * h} {mode} pixels and black border, '
          f'max RGB error {peak}, {over_one} pixels over 1')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Verify a bench screenshot from adreno7=8 through 11')
    parser.add_argument('--mode', choices=('nearest', 'linear', 'blend', 'animation'), default='nearest')
    parser.add_argument('screenshot')
    args = parser.parse_args()
    verify(args.screenshot, args.mode)
