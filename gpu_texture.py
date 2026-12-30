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


def verify(path):
    # Pillow is only needed for the screenshot check, never to build the disk.
    from PIL import Image
    with Image.open(path) as image:
        frame = image.convert('RGB')
    width, height = frame.size
    if min(width, height) < 768:
        raise ValueError('frame is too small for the render target')
    left = (width - WIDTH * SCALE) // 2
    top = (height - HEIGHT * SCALE) // 2
    source = texture()
    for y in range(height):
        v = (y - top) // SCALE
        for x in range(width):
            u = (x - left) // SCALE
            expected = (0, 0, 0)
            if 0 <= u < WIDTH and 0 <= v < HEIGHT:
                offset = 4 * (v * WIDTH + u)
                expected = tuple(source[offset:offset + 3][::-1])
            actual = frame.getpixel((x, y))
            if actual != expected:
                raise ValueError(f'pixel {x},{y}: expected {expected}, got {actual}')
    print(f'{width}x{height}: verified {WIDTH * HEIGHT * SCALE**2} textured pixels and black border')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Verify a bench screenshot from adreno7=8')
    parser.add_argument('screenshot')
    verify(parser.parse_args().screenshot)
