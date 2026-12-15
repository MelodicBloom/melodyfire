"""Deterministic image evidence. All measurements describe decoded image pixels."""
from hashlib import sha256
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 24 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_EDGE = 8192
GRID = 256
FORMATS = {"PNG", "JPEG", "WEBP", "TIFF"}


def _decode(data, max_bytes=MAX_BYTES):
    if not data or len(data) > max_bytes:
        raise ValueError("Image is empty or exceeds the byte limit.")
    try:
        with Image.open(BytesIO(data)) as raw:
            if raw.format not in FORMATS:
                raise ValueError("Use a PNG, JPEG, WebP, or TIFF image.")
            w, h = raw.size
            if not (0 < w <= MAX_EDGE and 0 < h <= MAX_EDGE and w * h <= MAX_PIXELS):
                raise ValueError("Image exceeds the decoded dimension limit.")
            if getattr(raw, "n_frames", 1) != 1:
                raise ValueError("Only single-frame images are supported.")
            image = ImageOps.exif_transpose(raw).convert("RGBA")
            # A fresh image prevents copying metadata from the source.
            return Image.frombytes("RGBA", image.size, image.tobytes())
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("Image could not be decoded safely.") from exc


def _png(image):
    result = BytesIO()
    image.save(result, "PNG")
    return result.getvalue()


def _rgb(image):
    bg = Image.new("RGBA", image.size, (255, 255, 255, 255))
    return Image.alpha_composite(bg, image).convert("RGB")


def _unit(image):
    return np.asarray(image, dtype=np.float32) / 255.0


def _luminance(rgb):
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    return linear @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def _r(value):
    return round(float(value), 6)


def _edges(luma):
    x, y = np.diff(luma, axis=1), np.diff(luma, axis=0)
    return [d for d in (x, y) if d.size]


def _semantic_hue(rgb):
    red, green, blue = rgb
    mx, mn = max(rgb), min(rgb)
    if mx < 45:
        return "charcoal"
    if mn > 225:
        return "white"
    if mx - mn < 24:
        return "neutral gray"
    if mx == red:
        hue = (60 * (green - blue) / (mx - mn)) % 360
    elif mx == green:
        hue = 60 * (2 + (blue - red) / (mx - mn))
    else:
        hue = 60 * (4 + (red - green) / (mx - mn))
    return next(label for stop, label in [(16, "red"), (42, "orange"), (68, "yellow"),
        (156, "green"), (197, "cyan"), (252, "blue"), (292, "violet"),
        (344, "magenta"), (361, "red")] if hue < stop)


def analyze_image(data: bytes) -> dict:
    image = _decode(data)
    w, h = image.size
    alpha_hist = image.getchannel("A").histogram()
    # Preserve aspect, and never enlarge for measurements.
    rgb = _rgb(image)
    rgb.thumbnail((GRID, GRID), Image.Resampling.LANCZOS)
    a = _unit(rgb)
    luma = _luminance(a)
    edges = _edges(luma)
    detail = sum(np.count_nonzero(np.abs(d) >= .08) for d in edges) / max(1, sum(d.size for d in edges))
    p05, p95 = np.percentile(luma, [5, 95])
    mirror_lr = 1 - np.mean(np.abs(luma - luma[:, ::-1]))
    mirror_tb = 1 - np.mean(np.abs(luma - luma[::-1, :]))
    q = rgb.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    p = q.getpalette()
    palette = []
    for count, index in sorted(q.getcolors(), key=lambda entry: (-entry[0], entry[1])):
        color = p[index*3:index*3+3]
        palette.append({"rgb": color, "hex": "#" + "".join(f"{c:02x}" for c in color),
                        "fraction": _r(count / luma.size), "hue_family": _semantic_hue(color)})
    orientation = "square" if w == h else ("landscape" if w > h else "portrait")
    tonal = "low tonal contrast" if p95-p05 < 0.25 else ("high tonal contrast" if p95-p05 >= 0.65 else "moderate tonal contrast")
    density = "fine-edge dense" if detail >= .15 else ("few strong local edges" if detail < .045 else "moderate local edge activity")
    color_names = list(dict.fromkeys(entry["hue_family"] for entry in palette if entry["fraction"] >= .045)) or [palette[0]["hue_family"]]
    observations = [
        {"text": f"{w} × {h} pixels, {orientation} orientation.", "evidence": ["width", "height"]},
        {"text": f"Most frequent sampled color family is {palette[0]['hue_family']}.", "evidence": ["palette"]},
        {"text": f"Left/right reflection agreement is {mirror_lr:.3f} on linear luminance.", "evidence": ["symmetry_lr"]},
    ]
    interpretations = [
        {"text": f"The sampled image suggests {tonal} and {density}. These labels depend on fixed thresholds.", "evidence": ["contrast_p95_p05", "edge_density"], "confidence": "heuristic"},
        {"text": "High mirror agreement alone does not establish a deliberately symmetric composition; a uniform canvas can score 1.", "evidence": ["symmetry_lr", "symmetry_tb"], "confidence": "qualified"},
    ]
    inferences = [
        {"text": "Referenced palette and tonal organization can guide reconstruction; material, lighting setup, layers, and physical scale are not identified by pixel statistics.", "evidence": ["palette", "contrast_p95_p05"], "confidence": "uncertain"},
    ]
    tokens = {
        "composition_roles": [orientation],
        "color_roles": [{"role": "primary", "semantic_description": f"Most frequent sampled hue family: {color_names[0]}."}]
            + [{"role": "secondary", "semantic_description": f"Also present in the sampled palette: {name}."} for name in color_names[1:]],
        "shading_roles": [tonal], "texture_roles": [density],
        "lighting_roles": ["source illumination unknown"],
    }
    return {
        "source_sha256": sha256(data).hexdigest(),
        "measurements": {
            "width": w, "height": h, "aspect_ratio": _r(w/h), "sample_width": rgb.width, "sample_height": rgb.height,
            "transparent_fraction": _r(sum(alpha_hist[:255]) / (w*h)),
            "mean_luminance": _r(luma.mean()), "p05_luminance": _r(p05), "p95_luminance": _r(p95),
            "contrast_p95_p05": _r(p95-p05), "edge_density": _r(detail),
            "symmetry_lr": _r(mirror_lr), "symmetry_tb": _r(mirror_tb), "palette": palette,
        },
        "measurement_definitions": {
            "sample": "EXIF oriented, alpha composited on white, Lanczos thumbnail at most 256 × 256; decoded RGB channels assumed sRGB, embedded ICC not applied.",
            "luminance": "Linearized sRGB relative luminance, weighted RGB coefficients 0.2126 / 0.7152 / 0.0722.",
            "contrast_p95_p05": "Difference of sampled relative luminance percentiles 95 and 5.",
            "edge_density": "Fraction of horizontal and vertical adjacent samples differing in relative luminance by at least 0.08.",
            "symmetry_lr": "One minus mean absolute linear luminance difference under left/right reflection.",
            "symmetry_tb": "One minus mean absolute linear luminance difference under top/bottom reflection.",
            "palette": "Up to six median-cut display RGB colors and sample fractions; white matte can affect palette.",
        },
        "observations": observations, "interpretations": interpretations, "inferences": inferences,
        "tokens": tokens,
        "description": f"{orientation.capitalize()} {w} × {h} reference with {', '.join(color_names)} sampled tones, {tonal}, and {density}. Preserve the reference framing and check inferred detail against the source.",
        "_png": _png(image),
    }


def compare_images(source_png, candidate_png) -> dict:
    s, c = (_decode(data, max_bytes=4 * MAX_PIXELS + 1024 * 1024) for data in (source_png, candidate_png))
    match = s.size == c.size
    s_ratio, c_ratio = s.width / s.height, c.width / c.height
    sa, ca = (_unit(_rgb(im).resize((GRID, GRID), Image.Resampling.LANCZOS)) for im in (s,c))
    sl, cl = _luminance(sa), _luminance(ca)
    sd, cd = _edges(sl), _edges(cl)
    edge_mae = sum(np.sum(np.abs(abs(x)-abs(y))) for x,y in zip(sd,cd)) / sum(x.size for x in sd)
    changed = None
    if match:
        # Sweep rows so a large valid pair does not require full array copies.
        changed = sum(int(np.count_nonzero(np.any(np.asarray(s.crop((0,y,s.width,min(y+128,s.height)))) !=
                    np.asarray(c.crop((0,y,c.width,min(y+128,c.height)))), axis=2))) for y in range(0,s.height,128))
    return {
        "source_size": list(s.size), "candidate_size": list(c.size), "same_dimensions": match,
        "aspect_ratio_equal": s.width*c.height == c.width*s.height,
        "aspect_ratio_relative_difference": _r(abs(c_ratio/s_ratio-1)),
        "normalized_grid": [GRID, GRID],
        "geometry": {"luminance_mae": _r(np.mean(np.abs(sl-cl))), "edge_gradient_mae": _r(edge_mae)},
        "color": {"display_rgb_mae": _r(np.mean(np.abs(sa-ca))),
                  "channel_mae": [_r(x) for x in np.mean(np.abs(sa-ca),axis=(0,1))]},
        "exact_rgba_changed_pixels": changed,
        "exact_match": changed == 0 if match else False,
        "notes": "Normalized comparisons stretch both white-matted images to 256 × 256 without registration; luma edges are a structure proxy, not isolated shape. Exact pixel count uses oriented RGBA and is only available for matching dimensions. No physical tolerance or material measurement is inferred.",
    }


def reference_generate(png) -> bytes:
    """Pixel-preserving PNG re-encode for the offline reference control, not AI."""
    return _png(_decode(png, max_bytes=4 * MAX_PIXELS + 1024 * 1024))
