"""Render supported native Rnote pages locally for handwriting transcription."""

import base64
import gzip
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw
import rnote_job as job


_OUTPUT_SCALE = 2
_PAINT_SCALE = 4
_SUPPORTED_VERSION = re.compile(r"0\.(?:13|14)\.\d+")
_MAX_DOCUMENT_BYTES = 192 * 1024 * 1024
_MAX_PAGE_COUNT = 300
_MAX_PAINT_PIXELS = 66_000_000
_LAYERS = {"document": 0, "image": 1, "highlighter": 2}
_PRESSURE_EXPONENT = {"const": 0, "linear": 1, "sqrt": 0.5, "cbrt": 1 / 3, "pow2": 2, "pow3": 3}
_CONTINUOUS_LAYOUTS = ("continuous_vertical", "endless_vertical")


def _point(value):
    x, y = value
    point = float(x), float(y)
    if not all(math.isfinite(axis) for axis in point):
        raise ValueError("Invalid Rnote point.")
    return point


def _variant(value, description):
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError(f"Unrecognized Rnote {description}.")
    return next(iter(value.items()))


def _color(value):
    if value is None:
        return (0, 0, 0, 0)
    return tuple(round(max(0, min(1, float(value[key]))) * 255) for key in "rgba")


def _layer(value):
    if isinstance(value, str) and value.lower() in _LAYERS:
        return _LAYERS[value.lower()], 0
    kind, index = _variant(value, "layer")
    if kind in ("user_layer", "UserLayer"):
        return 3, int(index)
    raise ValueError(f"Unsupported Rnote layer {kind}.")


def _document(source):
    with gzip.open(source, "rb") as stream:
        data = stream.read(_MAX_DOCUMENT_BYTES + 1)
    if len(data) > _MAX_DOCUMENT_BYTES:
        raise ValueError("The decompressed Rnote document is too large to render.")
    wrapper = json.loads(data)
    version = wrapper.get("version")
    if not isinstance(version, str) or not _SUPPORTED_VERSION.fullmatch(version):
        raise ValueError(f"Unsupported Rnote file version {version!r}. This renderer supports 0.13 and 0.14.")
    return wrapper["data"]["engine_snapshot"]


def _intersects(page, bounds):
    x, y, width, height = page
    left, top, right, bottom = bounds
    return right > x and bottom > y and left < x + width and top < y + height


def _pages(document, strokes):
    config = document["config"]
    layout = config["layout"]
    if layout not in ("fixed_size", *_CONTINUOUS_LAYOUTS):
        raise ValueError(f"Unsupported Rnote page layout {layout!r}. Use a fixed-size or continuous vertical document.")

    width = float(config["format"]["width"])
    height = float(config["format"]["height"])
    document_width = float(document["width"])
    document_height = float(document["height"])
    dimensions = (width, height, document_width, document_height)
    if not all(math.isfinite(value) and value > 0 for value in dimensions):
        raise ValueError("Invalid Rnote page dimensions.")
    if min(width, height) * _OUTPUT_SCALE < 1:
        raise ValueError("The Rnote page dimensions are too small to render.")
    if math.ceil(width * _PAINT_SCALE) * math.ceil(height * _PAINT_SCALE) > _MAX_PAINT_PIXELS:
        raise ValueError("The Rnote page dimensions exceed the renderer's working size.")
    if not math.isclose(width, document_width, rel_tol=0, abs_tol=0.005):
        raise ValueError("The renderer requires a single column of Rnote pages.")
    count = math.ceil((document_height - 0.002) / height)
    if not 1 <= count <= _MAX_PAGE_COUNT:
        raise ValueError(f"Rnote page count {count} is out of range.")
    x, y = _point((document["x"], document["y"]))
    pages = [(x, y + row * height, width, height) for row in range(count)]
    if layout in _CONTINUOUS_LAYOUTS:
        # Rnote keeps extra empty canvas after the last mark on a continuous sheet.
        while len(pages) > 1 and not any(_intersects(pages[-1], bounds) for bounds, _, _ in strokes):
            pages.pop()
    return pages


def _entries(snapshot):
    entries = []
    strokes = snapshot["stroke_components"]
    chrono = snapshot["chrono_components"]
    if len(strokes) != len(chrono):
        raise ValueError("Rnote stroke and layer records have different lengths.")
    for index, (stroke, order) in enumerate(zip(strokes, chrono)):
        job.checkpoint()
        if stroke["value"] is None:
            continue
        if order["value"] is None or order["version"] != stroke["version"]:
            raise ValueError(f"Rnote stroke {index} has a missing or mismatched layer.")
        kind, payload = _variant(stroke["value"], "stroke")
        layer = order["value"]["layer"]
        entries.append((_layer(layer), order["value"]["t"], index, kind, payload))
    return sorted(entries, key=lambda entry: entry[:3])


def _bezier(anchors):
    """Sample a quadratic or cubic to subpixel accuracy at the render scale."""
    perimeter = sum(math.dist(a, b) for a, b in zip(anchors, anchors[1:]))
    steps = max(3, min(400, math.ceil(perimeter / 2)))
    for index in range(1, steps + 1):
        t = index / steps
        points = anchors
        while len(points) > 1:
            points = [
                (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
                for (x1, y1), (x2, y2) in zip(points, points[1:])
            ]
        yield points[0], t


def _brush_points(path):
    initial = path["start"]
    first = start = _point(initial["pos"])
    pressure = float(initial["pressure"])
    yield start, pressure
    for segment in path["segments"]:
        kind, value = _variant(segment, "pen segment")
        end = _point(value["end"]["pos"])
        end_pressure = float(value["end"]["pressure"])
        if end == first:
            continue
        if kind in ("lineto", "line"):
            yield end, end_pressure
        elif kind in ("quadbezto", "quadbez"):
            for point, t in _bezier([start, _point(value["cp"]), end]):
                yield point, pressure + (end_pressure - pressure) * t
        elif kind in ("cubbezto", "cubbez"):
            controls = [_point(value["cp1"]), _point(value["cp2"])]
            for point, t in _bezier([start, *controls, end]):
                yield point, pressure + (end_pressure - pressure) * t
        else:
            raise ValueError(f"Unsupported Rnote pen segment {kind!r}.")
        start, pressure = end, end_pressure


def _width_for_pressure(width, curve, pressure):
    if curve not in _PRESSURE_EXPONENT:
        raise ValueError(f"Unsupported Rnote pressure curve {curve!r}.")
    return width * max(0, min(1, pressure)) ** _PRESSURE_EXPONENT[curve]


def _rectangle_outline(shape):
    half_x, half_y = _point(shape["cuboid"]["half_extents"])
    affine = shape["transform"]["affine"]
    a, d, p, b, e, q, c, f, r = affine
    if min(half_x, half_y) < 0 or not all(math.isfinite(value) for value in affine):
        raise ValueError("Invalid Rnote rectangle dimensions or transform.")
    if (p, q, r) != (0, 0, 1):
        raise ValueError("Unsupported Rnote rectangle transform.")
    if half_x == half_y == 0:
        return []
    corners = [(-half_x, -half_y), (half_x, -half_y), (half_x, half_y), (-half_x, half_y)]
    return [(a * x + b * y + c, d * x + e * y + f) for x, y in (*corners, corners[0])]


def _stroke_kind(kind, payload):
    style_kind, style = _variant(payload["style"], "stroke style")
    if style_kind != "smooth" or style.get("line_style", "solid") != "solid":
        raise ValueError(f"Unsupported Rnote stroke style {style_kind!r} or non-solid line.")
    width = float(style["stroke_width"])
    if not math.isfinite(width) or not 0 <= width <= 1500:
        raise ValueError("Invalid Rnote stroke width.")
    color = _color(style["stroke_color"])
    if kind == "brushstroke":
        pressure_curve = style.get("pressure_curve", "linear")
        points = [
            (point, _width_for_pressure(width, pressure_curve, pressure))
            for point, pressure in _brush_points(payload["path"])
        ]
        return points, color, width, True, None
    shape_kind, shape = _variant(payload["shape"], "shape")
    start = _point(shape["start"]) if "start" in shape else None
    cap = style.get("line_cap", "straight")
    if cap not in ("straight", "rounded"):
        raise ValueError(f"Unsupported Rnote line cap {cap!r}.")
    fill = None
    if shape_kind == "line":
        paths = [[start, _point(shape["end"])]]
    elif shape_kind == "arrow":
        tip = _point(shape["tip"])
        angle = math.atan2(tip[1] - start[1], tip[0] - start[0])
        length = 10 * (1 + 0.18 * width)
        heads = [
            (tip[0] + length * math.cos(angle + rotation), tip[1] + length * math.sin(angle + rotation))
            for rotation in (13 * math.pi / 16, -13 * math.pi / 16)
        ]
        paths = [[start, tip], [heads[0], tip, heads[1]]]
    elif shape_kind == "rect":
        outline = _rectangle_outline(shape)
        paths = [outline] if outline else []
        fill = _color(style.get("fill_color"))
    elif shape_kind == "quadbez":
        if _color(style.get("fill_color"))[3]:
            raise ValueError("Filled Rnote Bézier shapes are unsupported.")
        paths = [[start, *(point for point, _ in _bezier([start, _point(shape["cp"]), _point(shape["end"])]))]]
    elif shape_kind == "cubbez":
        if _color(style.get("fill_color"))[3]:
            raise ValueError("Filled Rnote Bézier shapes are unsupported.")
        controls = [_point(shape["cp1"]), _point(shape["cp2"])]
        paths = [[start, *(point for point, _ in _bezier([start, *controls, _point(shape["end"])]))]]
    else:
        raise ValueError(f"Unsupported Rnote drawn shape {shape_kind!r}.")
    return paths, color, width, cap == "rounded", fill


def _bounds(points, margin):
    return (
        min(x for x, _ in points) - margin,
        min(y for _, y in points) - margin,
        max(x for x, _ in points) + margin,
        max(y for _, y in points) + margin,
    )


def _bitmap(payload):
    embedded = payload["image"]
    size = int(embedded["pixel_width"]), int(embedded["pixel_height"])
    if min(size) < 1 or math.prod(size) > _MAX_PAINT_PIXELS:
        raise ValueError("Invalid or oversized embedded Rnote image.")
    memory_format = embedded["memory_format"]
    formats = {"R8g8b8a8Premultiplied": "RGBa", "R8g8b8a8": "RGBA", "R8g8b8": "RGB"}
    if memory_format not in formats:
        raise ValueError(f"Unsupported Rnote image pixel format {memory_format!r}.")
    mode = formats[memory_format]
    contents = base64.b64decode(embedded["data"], validate=True)
    if len(contents) != math.prod(size) * len(mode):
        raise ValueError("The embedded Rnote image size does not match its pixel data.")
    image = Image.frombytes(mode, size, contents).convert("RGBA")

    rectangle = payload["rectangle"]
    half_x, half_y = _point(rectangle["cuboid"]["half_extents"])
    a, d, p, b, e, q, c, f, r = rectangle["transform"]["affine"]
    determinant = a * e - b * d
    if p != 0 or q != 0 or r != 1 or determinant == 0 or min(half_x, half_y) <= 0:
        raise ValueError("Unsupported or non-invertible embedded Rnote image transform.")
    margin = 1
    points = [
        (a * x + b * y + c, d * x + e * y + f)
        for x in (-half_x, half_x) for y in (-half_y, half_y)
    ]
    return _bounds(points, margin), (image, half_x, half_y, a, b, c, d, e, f, determinant)


def _prepare(snapshot):
    sorted_strokes = []
    for _, _, index, kind, payload in _entries(snapshot):
        job.checkpoint()
        try:
            if kind in ("brushstroke", "shapestroke"):
                pen = _stroke_kind(kind, payload)
                data, _, width, _, _ = pen
                points = [point for point, _ in data] if kind == "brushstroke" else [
                    point for path in data for point in path
                ]
                if not points:
                    continue
                bounds = _bounds(points, width + 1)
                sorted_strokes.append((bounds, kind, pen))
            elif kind == "bitmapimage":
                bounds, bitmap = _bitmap(payload)
                sorted_strokes.append((bounds, kind, bitmap))
            else:
                raise ValueError(f"Unsupported Rnote stroke type {kind!r}.")
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise ValueError(f"Rnote item {index}: {exc}") from exc
    return sorted_strokes


def _draw_taper(draw, start, end, start_width, end_width, ink):
    x0, y0 = start
    x1, y1 = end
    length = math.hypot(x1 - x0, y1 - y0)
    if length == 0:
        return
    cx = (y1 - y0) / length / 2
    cy = (x0 - x1) / length / 2
    draw.polygon(
        [
            (x0 + cx * start_width, y0 + cy * start_width),
            (x1 + cx * end_width, y1 + cy * end_width),
            (x1 - cx * end_width, y1 - cy * end_width),
            (x0 - cx * start_width, y0 - cy * start_width),
        ],
        fill=ink,
    )


def _draw_disk(draw, center, width, ink):
    if width > 0:
        x, y = center
        radius = width / 2
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ink)


def _pen(page, page_origin, bounds, kind, payload):
    data, color, width, rounded, fill = payload
    has_outline = color[3] != 0 and width > 0
    has_fill = fill is not None and fill[3] != 0
    if not has_outline and not has_fill:
        return
    x, y = page_origin
    left = max(0, math.floor((bounds[0] - x) * _PAINT_SCALE))
    top = max(0, math.floor((bounds[1] - y) * _PAINT_SCALE))
    right = min(page.width, math.ceil((bounds[2] - x) * _PAINT_SCALE))
    bottom = min(page.height, math.ceil((bounds[3] - y) * _PAINT_SCALE))
    if left >= right or top >= bottom:
        return

    if has_fill:
        surface = Image.new("RGBA", (right - left, bottom - top))
        points = [((px - x) * _PAINT_SCALE - left, (py - y) * _PAINT_SCALE - top) for px, py in data[0]]
        ImageDraw.Draw(surface).polygon(points, fill=fill)
        page.alpha_composite(surface, (left, top))
    if not has_outline:
        return

    direct = color[3] == 255
    surface = page if direct else Image.new("RGBA", (right - left, bottom - top))
    draw = ImageDraw.Draw(surface)
    offset_x, offset_y = (0, 0) if direct else (left, top)

    def at(point):
        return (point[0] - x) * _PAINT_SCALE - offset_x, (point[1] - y) * _PAINT_SCALE - offset_y

    if kind == "brushstroke":
        points = [(at(point), diameter * _PAINT_SCALE) for point, diameter in data]
        for (start, width_start), (end, width_end) in zip(points, points[1:]):
            _draw_taper(draw, start, end, width_start, width_end, color)
        for point, diameter in points:
            _draw_disk(draw, point, diameter, color)
    else:
        diameter = width * _PAINT_SCALE
        for path in data:
            points = list(map(at, path))
            for start, end in zip(points, points[1:]):
                _draw_taper(draw, start, end, diameter, diameter, color)
            joints = points if rounded or points[0] == points[-1] else points[1:-1]
            for point in joints:
                _draw_disk(draw, point, diameter, color)
    if not direct:
        page.alpha_composite(surface, (left, top))


def _paint_bitmap(page, page_origin, bounds, bitmap):
    image, half_x, half_y, a, b, c, d, e, f, determinant = bitmap
    scale = _PAINT_SCALE
    x, y = page_origin
    left = max(0, math.floor((bounds[0] - x) * scale))
    top = max(0, math.floor((bounds[1] - y) * scale))
    right = min(page.width, math.ceil((bounds[2] - x) * scale))
    bottom = min(page.height, math.ceil((bounds[3] - y) * scale))
    if left >= right or top >= bottom:
        return

    # Pillow samples destination pixels through the inverse of the native transform.
    tx = x + left / scale - c
    ty = y + top / scale - f
    sx = image.width / (2 * half_x)
    sy = image.height / (2 * half_y)
    inverse = (
        sx * e / (scale * determinant),
        -sx * b / (scale * determinant),
        sx * ((e * tx - b * ty) / determinant + half_x),
        -sy * d / (scale * determinant),
        sy * a / (scale * determinant),
        sy * ((a * ty - d * tx) / determinant + half_y),
    )
    transformed = image.transform(
        (right - left, bottom - top), Image.Transform.AFFINE, inverse, Image.Resampling.BILINEAR
    )
    page.alpha_composite(transformed, (left, top))


def render_rnote(source: Path, destination: Path, *, report=None, ink=None) -> list[Path]:
    """Create page-1.png, page-2.png, etc. on white without the Rnote ruling."""
    source = Path(source)
    destination = Path(destination)
    try:
        job.checkpoint()
        snapshot = _document(source)
        job.checkpoint()
        strokes = _prepare(snapshot)
        pages = _pages(snapshot["document"], strokes)
    except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"Could not render {source.name}: {exc}") from exc

    destination.mkdir(parents=True, exist_ok=True)
    result = []
    remaining = 600_000
    for index, rectangle in enumerate(pages, 1):
        job.checkpoint()
        if report:
            report(f"Rendering page {index} of {len(pages)}…")
        x, y, width, height = rectangle
        traces = []
        page = Image.new("RGBA", (round(width * _PAINT_SCALE), round(height * _PAINT_SCALE)), "white")
        for bounds, kind, payload in strokes:
            job.checkpoint()
            if not _intersects(rectangle, bounds):
                continue
            if ink is not None and remaining > 0:
                # Retain geometry only while the sheet is open. Do not retain decoded bitmaps.
                if kind == "brushstroke" and len(payload[0]) <= min(6000, remaining):
                    traces.append((bounds, payload[0], payload[1]))
                    remaining -= len(payload[0])
                else:
                    traces.append((bounds, None, None))
            if kind == "bitmapimage":
                _paint_bitmap(page, (x, y), bounds, payload)
            else:
                _pen(page, (x, y), bounds, kind, payload)
        page = page.convert("RGB").resize(
            (round(width * _OUTPUT_SCALE), round(height * _OUTPUT_SCALE)), Image.Resampling.LANCZOS
        )
        job.checkpoint()
        path = destination / f"page-{index}.png"
        page.save(path, dpi=(192, 192))
        if ink is not None and remaining > 0:
            ink[path] = (rectangle, traces)
        result.append(path)
    job.checkpoint()
    return result
