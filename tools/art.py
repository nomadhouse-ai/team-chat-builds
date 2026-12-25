#!/usr/bin/env python3
"""Draw the plain placeholder pictures of the layer. Standard library only.

Writes only the pictures that are missing, so a picture from a designer stays.
Delete a file to draw it again.
"""
import math
import struct
import zlib
from pathlib import Path

FILES = Path(__file__).resolve().parent.parent / "mobile" / "files"
ASSETS = "ios/Runner/Assets.xcassets"
DARK = (30, 32, 40)
LIGHT = (236, 238, 242)
INK = (40, 42, 48)
ROWS = 4  # samples per pixel row


def segment(a, b, width):
    """A line of the given width with round ends, as convex polygons."""
    length = math.dist(a, b)
    nx, ny = (a[1] - b[1]) / length * width / 2, (b[0] - a[0]) / length * width / 2
    body = [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]
    return [body, disc(a, width / 2), disc(b, width / 2)]


def disc(centre, radius):
    steps = 48
    return [
        (centre[0] + radius * math.cos(2 * math.pi * i / steps), centre[1] + radius * math.sin(2 * math.pi * i / steps))
        for i in range(steps)
    ]


def line(width, *points):
    return [shape for a, b in zip(points, points[1:]) for shape in segment(a, b, width)]


def arc(cx, cy, radius, start, end):
    steps = 32
    angles = (math.radians(start + (end - start) * i / steps) for i in range(steps + 1))
    return [(cx + radius * math.cos(t), cy + radius * math.sin(t)) for t in angles]


def coverage(width, height, shapes):
    """How much of every pixel the union of the shapes covers, 0..255."""
    rows = []
    for y in range(height):
        row = [0.0] * width
        for sample in range(ROWS):
            level = y + (sample + 0.5) / ROWS
            spans = []
            for shape in shapes:
                cuts = [
                    x1 + (level - y1) * (x2 - x1) / (y2 - y1)
                    for (x1, y1), (x2, y2) in zip(shape, shape[1:] + shape[:1])
                    if (y1 <= level) != (y2 <= level)
                ]
                if cuts:
                    spans.append((min(cuts), max(cuts)))
            spans.sort()
            merged = []
            for start, end in spans:
                if merged and start <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], end)
                else:
                    merged.append([start, end])
            for start, end in merged:
                start, end = max(start, 0), min(end, width)
                for x in range(int(start), math.ceil(end)):
                    row[x] += (min(end, x + 1) - max(start, x)) / ROWS
        rows.append([round(min(value, 1) * 255) for value in row])
    return rows


def png(path, pixels, channels):
    """pixels: rows of bytes; channels 3 is RGB, 4 is RGBA."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    width, height = len(pixels[0]) // channels, len(pixels)
    header = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    data = zlib.compress(b"".join(b"\0" + row for row in pixels), 9)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", data) + chunk(b"IEND", b""))


def on_background(path, size, shapes, ink, background):
    blend = lambda a: bytes(round(b + (i - b) * a / 255) for i, b in zip(ink, background))
    png(path, [b"".join(map(blend, row)) for row in coverage(*size, shapes)], 3)


def transparent(path, size, shapes, ink):
    png(path, [b"".join(bytes((*ink, a)) for a in row) for row in coverage(*size, shapes)], 4)


def letter_n(width, height, share):
    """A letter N in the middle of the canvas; share is its height against the canvas."""
    tall = height * share
    wide, stroke = tall * 0.78, tall * 0.17
    left, top = (width - wide) / 2, (height - tall) / 2 + stroke / 2
    right, bottom = left + wide, top + tall - stroke
    return line(stroke, (left, bottom), (left, top), (right, bottom), (right, top))


def wordmark(width, height):
    """The word NomadHub built from strokes and arcs."""
    cap, small, stroke, gap = 150, 100, 26, 48
    half = small / 2

    def bowl(x):
        return line(stroke, *arc(x + half, -half, half, 0, 360))

    def stem(x, top):
        return line(stroke, (x, -top), (x, 0))

    def arch(x, span):
        return line(stroke, (x, 0), *arc(x + span / 2, -small + span / 2, span / 2, 180, 360), (x + span, 0))

    letters = [
        (105, lambda x: line(stroke, (x, 0), (x, -cap), (x + 105, 0), (x + 105, -cap))),
        (small, bowl),
        (140, lambda x: stem(x, small) + arch(x, 70) + arch(x + 70, 70)),
        (small, lambda x: bowl(x) + stem(x + small, small)),
        (small, lambda x: bowl(x) + stem(x + small, cap)),
        (105, lambda x: stem(x, cap) + stem(x + 105, cap) + line(stroke, (x, -cap / 2), (x + 105, -cap / 2))),
        (85, lambda x: stem(x + 85, small) + line(stroke, (x, -small), *arc(x + 42.5, -42.5, 42.5, 180, 0), (x + 85, -small))),
        (small, lambda x: bowl(x) + stem(x, cap)),
    ]
    total = sum(advance for advance, _ in letters) + gap * (len(letters) - 1)
    scale = (width - 2 * gap) / total
    shapes, x = [], 0
    for advance, draw in letters:
        shapes += draw(x)
        x += advance + gap
    base = height / 2 + cap * scale / 2
    return [[(gap + px * scale, base + py * scale) for px, py in shape] for shape in shapes]


def main():
    wanted = {
        f"{ASSETS}/AppIcon.appiconset/AppIcon-1024.png": lambda path: on_background(
            path, (1024, 1024), letter_n(1024, 1024, 0.52), LIGHT, DARK
        ),
        "assets/images/buzz-icon.png": lambda path: transparent(path, (294, 197), letter_n(294, 197, 0.8), INK),
        "assets/images/buzz-wordmark.png": lambda path: transparent(path, (777, 326), wordmark(777, 326), INK),
        "assets/images/welcome-bee.svg": lambda path: path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 466 309">'
            '<circle cx="233" cy="154.5" r="70" fill="#282a30"/></svg>\n'
        ),
    }
    for suffix, size in (("", 168), ("@2x", 336), ("@3x", 504)):
        wanted[f"{ASSETS}/LaunchImage.imageset/LaunchImage{suffix}.png"] = (
            lambda path, size=size: transparent(path, (size, size), letter_n(size, size, 0.5), LIGHT)
        )
    for name, draw in wanted.items():
        path = FILES / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            draw(path)
            print(name)


if __name__ == "__main__":
    main()
