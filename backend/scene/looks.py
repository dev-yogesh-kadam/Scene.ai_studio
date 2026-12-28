"""Video looks (Task 21 Part 4): grades and effects, speed ramps, motion blur's one rule, and hiding a face, a number
plate or an email between two times. The background remover is matte.py.

- **Grades and effects** are HyperFrames 0.9.22's own colour grading: `data-color-grading` on a <video>, <img> or
  <canvas> (a JSON object: a preset, exposure, warmth, curves, wheels, HSL secondaries, vignette and grain, 18 effects
  from tape and film to ASCII and paint, a .cube LUT), or one grade for many clips with
  `<hf-color-group id="look" data-color-grading='...'>` and `data-color-group="look"` on each clip. check() reads every
  one of a page as HyperFrames' own contract does (keys, ranges, presets) before the render, and allows a LUT only as a
  file of the project. The film tool's grade op lays a grade on a clip (HyperFrames draws it; the clip's own sound is
  copied back untouched), and with "compare" makes one picture of two to four grades on a frame of the clip, so the
  agent chooses with its eyes. (HyperFrames' own grade-compare loads GSAP from its CDN, so the studio makes that picture
  itself, the same way, from local files.)
- **Speed ramps** are HyperFrames' `rate` lane (data-automation, 0.1x to 10x, the sound's pitch kept): the speed op
  works out how long the result is from the lane (HyperFrames' own integration: rates between points change
  geometrically) so the clip is played to its end, never cut short.
- **Motion blur** is `data-motion-blur="on"` on a page's root. Tested here on 27 Dec 2026: over a graded clip (WebGL)
  and a WebGPU item it keeps them moving, because this Chrome draws it with its filter (it has no html-in-canvas).
  The capture tier (`data-motion-blur-tier="capture"`) is the one that freezes WebGL and WebGPU canvases and loses what
  is in front of a mover: check() refuses it.
- **Hiding** a face (found by faces.py's finder five times a second, its box held over a missed look), a box that
  stays, or a box that moves in a line (a number plate, an email on a screen), between two times: blurred, pixelated or
  black, drawn with ffmpeg on a mask made from the clip's own frames, so it is on the right frames to the frame. Three
  check frames (the first, middle and last moment) come back with it.
"""

import html
import json
import math
import re
import shutil
import tempfile
from pathlib import Path

from . import media, sound

# ---------------------------------------------------------------------------------------------- HyperFrames' grading

# HyperFrames 0.9.22's colour-grading contract (COLOR_GRADING_* in its parsers, contract version 2) and its presets
# (`hyperframes media-treatment --capability presets`). tests/test_looks.py checks these against the installed package.
PRESETS = ("neutral", "warm-daylight", "clean-studio", "skin-soft", "food-pop", "night-lift", "muted-editorial",
           "vintage-wash", "mono-clean", "mono-fade", "soft-boost", "bright-pop", "deep-contrast", "creator-camcorder",
           "vhs-playback", "home-movie-8mm", "editorial-halftone", "two-ink-print")
TOP_KEYS = ("enabled", "preset", "intensity", "adjust", "wheels", "curves", "hueCurves", "secondaries", "details", "effects",
            "palette", "lut", "colorSpace")
ADJUST_KEYS = ("exposure", "contrast", "highlights", "shadows", "whites", "blacks", "temperature", "tint", "vibrance", "saturation")
DETAIL_KEYS = ("vignette", "vignetteMidpoint", "vignetteRoundness", "vignetteFeather", "grain", "grainSize", "grainRoughness")
EFFECT_KEYS = ("blur", "pixelate", "chromaBleed", "tapeDamage", "tapeTracking", "tapeNoise", "tapeSpeed", "filmArtifacts",
               "halftone", "halftoneSize", "twoInkPrint", "twoInkPrintSize", "ascii", "asciiSize", "asciiInvert", "asciiStyle",
               "asciiColor", "asciiRotation", "dither", "ditherSize", "bloom", "bloomRadius", "monoScreen", "monoScreenSize",
               "monoScreenAngle", "monoScreenSpread", "monoScreenShape", "monoScreenInvert", "scanlines", "scanlineCount",
               "scanlineSoftness", "chromaticAberration", "chromaticAngle", "crtCurvature", "digitalGlitch",
               "digitalGlitchColorSplit", "digitalGlitchLineTear", "digitalGlitchPixelate", "digitalGlitchBlockAmount",
               "digitalGlitchBlockDisplacement", "digitalGlitchBlockOpacity", "digitalGlitchSpeed", "engraving",
               "engravingSpacing", "engravingMinThickness", "engravingMaxThickness", "engravingAngle", "engravingContrast",
               "engravingSharpness", "engravingWave", "engravingWaveFrequency", "crosshatch", "crosshatchSpacing",
               "crosshatchThickness", "crosshatchAngle", "crosshatchContrast", "crosshatchEdges", "crosshatchLineWeight",
               "crosshatchWave", "crosshatchWaveFrequency", "kuwahara", "kuwaharaRadius", "kuwaharaSharpness", "kuwaharaSaturation")
EFFECT_LIMITS = {"asciiStyle": (0, 7), "bloom": (0, 3), "bloomRadius": (1, 100), "monoScreenShape": (0, 4)}
WHEEL_KEYS, WHEEL_CONTROLS = ("shadows", "midtones", "highlights"), ("hue", "amount", "level")
CURVE_KEYS, HUE_CURVE_KEYS = ("master", "red", "green", "blue"), ("hueVsHue", "hueVsSaturation", "hueVsLuma")
HUE_CURVE_LIMITS = {"hueVsHue": (-180, 180), "hueVsSaturation": (-1, 1), "hueVsLuma": (-1, 1)}
SECONDARY_KEYS, SECONDARY_KEY_KEYS = ("enabled", "key", "correction"), ("hue", "saturation", "luma")
CORRECTION_KEYS = ("hueShift", "saturation", "luma", "temperature", "tint")
HUE_KEY_KEYS, SOFT_RANGE_KEYS = ("center", "range", "softness"), ("min", "max", "softness")
CURVE_POINTS_MOST, SECONDARIES_MOST = 16, 4
VARIABLE = re.compile(r"^\$(?:\{[A-Za-z0-9_.:-]+\}|[A-Za-z0-9_.:-]+)$")   # a project variable stands for a value
HEX = re.compile(r"^#[0-9a-f]{6}$", re.IGNORECASE)
LUT_NAME = re.compile(r"^(?:assets/)?[A-Za-z0-9][\w.-]{0,80}\.cube$")
GRADING_CHARS = 8000
# The 18 effects, by the word a user says: (effect key, a working strength). For the agent's guide and the tests.
EFFECTS = {"blur": "blur", "pixelate": "pixelate", "bloom": "bloom", "colour bleed": "chromaBleed", "tape": "tapeDamage",
           "film": "filmArtifacts", "scanlines": "scanlines", "channel split": "chromaticAberration", "crt": "crtCurvature",
           "glitch": "digitalGlitch", "halftone": "halftone", "two-ink print": "twoInkPrint", "dither": "dither",
           "screen print": "monoScreen", "ascii": "ascii", "engraving": "engraving", "crosshatch": "crosshatch",
           "paint": "kuwahara"}


def _var(value):
    return isinstance(value, str) and bool(VARIABLE.match(value.strip()))


def _num(value, low, high, path, problems, below_high=False):
    if value is None or _var(value):
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < low or \
            (value >= high if below_high else value > high):
        problems.append("{} must be a number from {} {} {}".format(path, low, "up to" if below_high else "to", high))


def _object(value, path, keys, problems):
    """The object at `path` with only `keys` (None and a problem when it isn't one)."""
    if _var(value):
        return None
    if not isinstance(value, dict):
        problems.append("{} must be an object".format(path))
        return None
    unknown = [k for k in value if k not in keys]
    if unknown:
        problems.append("{} has {} it doesn't take (it takes {})".format(path, ", ".join(map(str, unknown[:6])), ", ".join(keys)))
    return value


def _key_problems(key, path, problems):
    """A secondary's key, as HyperFrames' contract has it (COLOR_GRADING_ADVANCED_LIMITS): hue {center 0-359, range
    0-180, softness 0-180, range + softness at most 180}; saturation and luma {min, max 0-1 with min < max, softness
    0-0.5}."""
    hue = _object(key.get("hue"), path + ".hue", HUE_KEY_KEYS, problems) if key.get("hue") is not None else None
    if hue:
        _num(hue.get("center"), 0, 360, path + ".hue.center", problems, below_high=True)
        _num(hue.get("range"), 0, 180, path + ".hue.range", problems)
        _num(hue.get("softness"), 0, 180, path + ".hue.softness", problems)
        both = [hue.get("range"), hue.get("softness")]
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in both) and sum(both) > 180:
            problems.append("{}.hue: range and softness add up to at most 180".format(path))
    for part in ("saturation", "luma"):
        soft = _object(key.get(part), "{}.{}".format(path, part), SOFT_RANGE_KEYS, problems) if key.get(part) is not None else None
        if not soft:
            continue
        for control, high in (("min", 1), ("max", 1), ("softness", 0.5)):
            _num(soft.get(control), 0, high, "{}.{}.{}".format(path, part, control), problems)
        low, high = soft.get("min"), soft.get("max")
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high)) and not low < high:
            problems.append("{}.{}: min is below max".format(path, part))


def grading_problems(grading, luts=None):
    """What is wrong with one grade (a parsed data-color-grading), as HyperFrames' contract reads it, and the studio's
    own rules: a preset it has, a LUT only as a .cube file of the project (luts: the names that are there, or None to
    accept any plain name). [] when nothing is."""
    problems = []
    top = _object(grading, "the grade", TOP_KEYS, problems)
    if top is None:
        return problems
    if "enabled" in top and not (isinstance(top["enabled"], bool) or _var(top["enabled"])):
        problems.append("enabled is true or false")
    _num(top.get("intensity"), 0, 1, "intensity", problems)
    preset = top.get("preset")
    if preset is not None and not _var(preset) and preset not in PRESETS:
        problems.append("the preset \"{}\" isn't one of HyperFrames': {}".format(str(preset)[:40], ", ".join(PRESETS)))
    if top.get("colorSpace") not in (None, "rec709") and not _var(top.get("colorSpace")):
        problems.append("colorSpace is \"rec709\"")
    for key, keys in (("adjust", ADJUST_KEYS), ("details", DETAIL_KEYS), ("effects", EFFECT_KEYS)):
        if top.get(key) is None:
            continue
        section = _object(top[key], key, keys, problems)
        for control, value in (section or {}).items():
            if control not in keys:
                continue
            if key == "adjust":
                low, high = (-2, 2) if control == "exposure" else (-1, 1)
            elif key == "details" and control == "vignetteRoundness":
                low, high = -1, 1
            else:
                low, high = EFFECT_LIMITS.get(control, (0, 1)) if key == "effects" else (0, 1)
            _num(value, low, high, "{}.{}".format(key, control), problems)
    if top.get("wheels") is not None:
        for wheel, controls in (_object(top["wheels"], "wheels", WHEEL_KEYS, problems) or {}).items():
            controls = _object(controls, "wheels." + wheel, WHEEL_CONTROLS, problems) if wheel in WHEEL_KEYS else None
            if controls:
                _num(controls.get("hue"), 0, 360, "wheels.{}.hue".format(wheel), problems, below_high=True)
                _num(controls.get("amount"), 0, 1, "wheels.{}.amount".format(wheel), problems)
                _num(controls.get("level"), -1, 1, "wheels.{}.level".format(wheel), problems)
    if top.get("curves") is not None:
        for key, points in (_object(top["curves"], "curves", CURVE_KEYS, problems) or {}).items():
            if key in CURVE_KEYS and not _var(points):
                if not isinstance(points, list) or not 2 <= len(points) <= CURVE_POINTS_MOST or not all(
                        isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool)
                                                                    and 0 <= c <= 1 for c in p) for p in points):
                    problems.append("curves.{} is 2 to {} [input, output] points, each from 0 to 1".format(key, CURVE_POINTS_MOST))
    if top.get("hueCurves") is not None:
        for key, points in (_object(top["hueCurves"], "hueCurves", HUE_CURVE_KEYS, problems) or {}).items():
            if key in HUE_CURVE_KEYS and not _var(points):
                low, high = HUE_CURVE_LIMITS[key]
                if not isinstance(points, list) or not 3 <= len(points) <= CURVE_POINTS_MOST or not all(
                        isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in p)
                        and 0 <= p[0] < 360 and low <= p[1] <= high for p in points):
                    problems.append("hueCurves.{} is 3 to {} [hue 0-359, change {} to {}] points".format(key, CURVE_POINTS_MOST, low, high))
    if top.get("secondaries") is not None and not _var(top["secondaries"]):
        if not isinstance(top["secondaries"], list) or len(top["secondaries"]) > SECONDARIES_MOST:
            problems.append("secondaries is a list of at most {}".format(SECONDARIES_MOST))
        else:
            for n, one in enumerate(top["secondaries"]):
                one = _object(one, "secondaries[{}]".format(n), SECONDARY_KEYS, problems)
                if one is None:
                    continue
                key = _object(one.get("key", {}), "secondaries[{}].key".format(n), SECONDARY_KEY_KEYS, problems)
                _key_problems(key or {}, "secondaries[{}].key".format(n), problems)
                correction = _object(one.get("correction", {}), "secondaries[{}].correction".format(n), CORRECTION_KEYS, problems)
                for control, value in (correction or {}).items():
                    if control in CORRECTION_KEYS:
                        _num(value, *((-180, 180) if control == "hueShift" else (-1, 1)), "secondaries[{}].correction.{}".format(n, control),
                             problems)
    palette = top.get("palette")
    if palette is not None and not _var(palette) and not (isinstance(palette, list) and 2 <= len(palette) <= 6 and
                                                          all(isinstance(c, str) and HEX.match(c) for c in palette)):
        problems.append("palette is 2 to 6 colours written #RRGGBB")
    if top.get("lut") is not None:
        lut = top["lut"]
        src = lut if isinstance(lut, str) else lut.get("src") if isinstance(lut, dict) else None
        if isinstance(lut, dict):
            _object(lut, "lut", ("src", "intensity"), problems)
            _num(lut.get("intensity"), 0, 1, "lut.intensity", problems)
        if not isinstance(src, str) or not (_var(src) or LUT_NAME.match(src.strip())):
            problems.append("lut.src is the name of a .cube file given with the page (assets/<name>.cube in a project), "
                            "never a link or a path")
        elif luts is not None and not _var(src) and src.strip().removeprefix("assets/") not in luts and src.strip() not in luts:
            problems.append("lut.src names {}, which isn't one of the files given".format(src[:60]))
    return problems


# Tags found in linear time (sound.tags): a page of "<img x <img x ..." with no ">" takes as long as one read of it.
GRADED = re.compile(r"<(video|img|canvas|hf-color-group)\b", re.IGNORECASE)
ANY_TAG = re.compile(r"<[a-zA-Z][\w-]*")
BLUR_ATTR = re.compile(r"\bdata-motion-blur[\w-]*\s*=", re.IGNORECASE)
CAPTURE_TIER = ("data-motion-blur-tier=\"capture\" freezes graded clips and WebGL and WebGPU drawings and loses what is in "
                "front of a mover: leave the tier out (motion blur here is drawn with the filter, which keeps them moving)")


def check(page, name="index.html", luts=None):
    """Every problem with the looks of one page ([] when none): each data-color-grading read as HyperFrames reads it
    (entities decoded), each data-color-group naming an <hf-color-group> of the page, a playback rate in range, and no
    capture-tier motion blur. luts: the .cube files given with it (None: any plain name)."""
    problems = []
    groups = set()
    graded = list(sound.tags(page or "", GRADED))
    for found, tag in graded:
        kind = found.group(1).lower()
        ident = sound.attr(tag, "id")
        label = "{} <{}{}>".format(name, kind, ' id="{}"'.format(ident[:40]) if ident else "")
        if kind == "hf-color-group":
            if ident:
                groups.add(ident)
            else:
                problems.append("{}: an <hf-color-group> needs an id, which its clips name in data-color-group".format(label))
        said = sound.attr(tag, "data-color-grading")
        if said is not None:
            if len(said) > GRADING_CHARS:
                problems.append("{}: its data-color-grading is longer than {:,} characters".format(label, GRADING_CHARS))
                continue
            try:
                grading = json.loads(said)
            except ValueError as error:
                problems.append("{}: its data-color-grading is not valid JSON ({})".format(label, str(error)[:80]))
                continue
            problems += ["{}: {}".format(label, p) for p in grading_problems(grading, luts)]
        rate = sound.attr(tag, "data-playback-rate")
        if rate is not None and not (sound._float(rate) is not None and sound.RATE[0] <= sound._float(rate) <= sound.RATE[1]):
            problems.append("{}: data-playback-rate is from 0.1 to 10".format(label))
    for _, tag in graded:
        group = sound.attr(tag, "data-color-group")
        if group is not None and group not in groups:
            problems.append("{}: data-color-group names \"{}\", which no <hf-color-group> of this page is".format(name, group[:40]))
    for _, tag in sound.tags(page or "", ANY_TAG) if "data-motion-blur" in (page or "").lower() else ():
        if not BLUR_ATTR.search(tag):
            continue
        tier = sound.attr(tag, "data-motion-blur-tier")
        if tier is not None and tier.strip().lower() == "capture":
            problems.append("{}: {}".format(name, CAPTURE_TIER))
        blur = sound.attr(tag, "data-motion-blur")
        if blur is not None and blur.strip().lower() not in ("on", "off"):
            problems.append("{}: data-motion-blur is \"on\" or \"off\"".format(name))
    return list(dict.fromkeys(problems))


# ---------------------------------------------------------------------------------------------- the pages the ops render

LOOK_FPS = (24, 25, 30, 50, 60)
GRADE_CANDIDATES = (2, 4)            # grades compared in one picture (the clip's own frame is the first cell)
CELL_WIDTH, PADDING, LABEL_HEIGHT = 560, 16, 32
LABEL_CHARS = 40
GSAP = '<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>'   # localised at the render


class LookError(Exception):
    pass


def nearest_fps(rate):
    return min(LOOK_FPS, key=lambda f: (abs(f - float(rate or 30)), f))


def _attr_json(value):
    """A JSON value for a single-quoted attribute: its quotes kept, nothing that ends the attribute or makes a tag."""
    return html.escape(json.dumps(value, ensure_ascii=False, separators=(",", ":")), quote=False).replace("'", "&#39;")


def _shell(width, height, seconds, body, script="", head=""):
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
{gsap}
<style>
html, body {{ margin: 0; width: {w}px; height: {h}px; overflow: hidden; background: #000; }}
#root {{ position: relative; width: {w}px; height: {h}px; overflow: hidden; }}
{head}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-width="{w}" data-height="{h}" data-duration="{d:g}">
{body}
</div>
<script>
window.__timelines = window.__timelines || {{}};
window.__timelines["main"] = gsap.timeline({{ paused: true }});
{script}
</script>
</body>
</html>
""".format(gsap=GSAP, w=width, h=height, d=seconds, head=head, body=body, script=script)


def grade_page(width, height, seconds, media_name, grading, kind="video"):
    """A page that plays one clip (or shows one picture) over the whole frame with a grade, muted."""
    fill = "position: absolute; left: 0; top: 0; width: {}px; height: {}px; object-fit: cover;".format(width, height)
    if kind == "image":
        body = '<img id="clip" class="clip" src="assets/{}" alt="" data-start="0" data-duration="{:g}" data-track-index="0" ' \
               'style="{}" data-color-grading=\'{}\'>'.format(media_name, seconds, fill, _attr_json(grading))
    else:
        body = '<video id="clip" class="clip" src="assets/{}" data-start="0" data-media-start="0" data-duration="{:g}" ' \
               'data-track-index="0" muted playsinline style="{}" data-color-grading=\'{}\'></video>'.format(
                   media_name, seconds, fill, _attr_json(grading))
    return _shell(width, height, seconds, body)


def compare_metrics(cells, frame_width, frame_height):
    """HyperFrames' grade-compare grid: (columns, rows, cell image width, its height, sheet width, sheet height)."""
    columns = max(1, min(4, math.ceil(math.sqrt(cells))))
    rows = math.ceil(cells / columns)
    image_height = max(1, round(CELL_WIDTH * frame_height / frame_width)) if frame_width and frame_height else round(CELL_WIDTH * 9 / 16)
    width = columns * CELL_WIDTH + (columns + 1) * PADDING
    height = rows * (image_height + LABEL_HEIGHT) + (rows + 1) * PADDING
    return columns, rows, image_height, width + width % 2, height + height % 2


def compare_page(cells, frame_name, frame_width, frame_height):
    """One picture of the same frame under each grade, labelled: cells [(label, grading or {} for the original)]."""
    columns, _, image_height, width, height = compare_metrics(len(cells), frame_width, frame_height)
    figures = []
    for n, (label, grading) in enumerate(cells):
        left = PADDING + (n % columns) * (CELL_WIDTH + PADDING)
        top = PADDING + (n // columns) * (image_height + LABEL_HEIGHT + PADDING)
        graded = " data-color-grading='{}'".format(_attr_json(grading)) if grading else ""
        figures.append('<figure class="cell" style="left:{}px;top:{}px"><figcaption>{}</figcaption><img src="assets/{}" alt=""{}>'
                       '</figure>'.format(left, top, html.escape(str(label)[:LABEL_CHARS]), frame_name, graded))
    head = ("@font-face {{ font-family: \"StudioLabel\"; src: url(\"assets/label.woff2\") format(\"woff2\"); font-weight: 700; }}\n"
            "#root {{ background: #191919; }}\n"
            ".cell {{ position: absolute; margin: 0; width: {cw}px; background: #0f0f0f; }}\n"
            ".cell figcaption {{ height: {lh}px; line-height: {lh}px; padding: 0 10px; color: #fff; background: #111; "
            "font: 700 15px StudioLabel, sans-serif; white-space: nowrap; overflow: hidden; }}\n"
            ".cell img {{ display: block; width: {cw}px; height: {ih}px; object-fit: contain; background: #000; }}").format(
                cw=CELL_WIDTH, lh=LABEL_HEIGHT, ih=image_height)
    return _shell(width, height, 1, "\n".join(figures), head=head), width, height


LUT_FILE = "look.cube"          # a .cube LUT given to an op, in its project
LUT_BYTES_MOST = 8_000_000      # a 65-point cube is about 7 MB of text


def with_lut(grading, lut):
    """The grade with the op's .cube file as its LUT (lut: the file, or None: no LUT)."""
    if lut is None:
        return grading
    given = grading.get("lut") if isinstance(grading.get("lut"), dict) else {}
    return dict(grading, lut={"src": "assets/" + LUT_FILE, "intensity": given.get("intensity", 1)})


LUT_SIZES = (2, 65)
NOT_A_LUT = "That .cube file isn't a 3D LUT of 2 to 65 points (LUT_3D_SIZE){}."


def check_lut_text(text):
    """A .cube LUT's text read as HyperFrames' parseCubeLut reads it: ASCII, one LUT_3D_SIZE of 2 to 65, no 1D LUT, and
    exactly size³ rows of three finite numbers. Returns the size; raises LookError with what is wrong."""
    if len(text) > LUT_BYTES_MOST or not text.isascii():
        raise LookError("A LUT is a plain-text (ASCII) .cube file of at most {} MB.".format(LUT_BYTES_MOST // 1_000_000))
    size, rows = None, 0
    for number, line in enumerate(text.lstrip("﻿").splitlines(), start=1):
        parts = line.split("#", 1)[0].split()
        if not parts:
            continue
        keyword = parts[0].upper()
        if keyword == "LUT_3D_SIZE":
            if size is not None or len(parts) != 2 or not parts[1].isdigit() or not LUT_SIZES[0] <= int(parts[1]) <= LUT_SIZES[1]:
                raise LookError(NOT_A_LUT.format(" (line {})".format(number)))
            size = int(parts[1])
            continue
        if keyword == "LUT_1D_SIZE":
            raise LookError("That .cube file is a 1D LUT; a grade takes a 3D one (LUT_3D_SIZE).")
        if not re.match(r"^[+-]?(?:\d|\.\d)", keyword):
            if keyword.startswith("LUT_") and keyword != "LUT_3D_INPUT_RANGE":
                raise LookError("That .cube file has {}, which HyperFrames doesn't read (line {}).".format(keyword[:30], number))
            continue
        if size is None:
            raise LookError(NOT_A_LUT.format(": its numbers come before LUT_3D_SIZE"))
        try:
            if len(parts) != 3 or not all(math.isfinite(float(p)) for p in parts):
                raise ValueError
        except ValueError:
            raise LookError("Line {} of that .cube file isn't three numbers.".format(number))
        rows += 1
    if size is None:
        raise LookError(NOT_A_LUT.format(""))
    if rows != size ** 3:
        raise LookError("That .cube file says LUT_3D_SIZE {} ({} rows) but has {} rows.".format(size, size ** 3, rows))
    return size


def check_lut(path):
    """A .cube file given as a LUT: small enough, and a 3D LUT HyperFrames can read at the render (check_lut_text).
    Raises LookError."""
    path = Path(path)
    if path.suffix.lower() != ".cube" or not path.is_file() or path.stat().st_size > LUT_BYTES_MOST:
        raise LookError("A LUT is a .cube file of at most {} MB.".format(LUT_BYTES_MOST // 1_000_000))
    return check_lut_text(path.read_bytes().decode("ascii", errors="replace"))


def check_grade(grading, lut=False):
    """A grade the op was given, checked: raises LookError with what is wrong. lut: a .cube file comes with it."""
    if not isinstance(grading, dict) or not grading:
        raise LookError("A grade is an object such as {\"preset\": \"warm-daylight\"} or {\"adjust\": {\"temperature\": 0.3}}.")
    if len(json.dumps(grading)) > GRADING_CHARS:
        raise LookError("That grade is too long.")
    problems = grading_problems(grading, luts={LUT_FILE} if lut else set())
    if problems:
        raise LookError("The grade can't be used: {}.".format("; ".join(problems[:6])))
    return grading


TOO_LONG = {
    "grade": "That clip is too long to grade in one go here ({:.0f} s at {}x{} and {} fps; at most {:.0f} s at that size): trim it "
             "first (the trim op) to the part that needs it, or grade the parts one by one and join them.",
    "speed": "At that speed the result is too long to make in one go here ({:.0f} s at {}x{} and {} fps; at most {:.0f} s at that "
             "size): use a shorter part of the clip (from and to), or change the speed of the parts one by one and join them.",
}


def fits(op, width, height, seconds, fps):
    """Whether a grade's or a speed change's render (seconds of result, at the clip's size and frames a second) fits
    one HyperFrames render (motion.project_budget, a page that plays a video). Raises LookError with what to do."""
    from . import motion
    try:
        motion.project_budget(width, height, seconds, fps, True)
    except motion.MotionError:
        most = motion.PROJECT_PIXELS_MOST // motion.VIDEO_SHARE / max(1, width * height * fps)
        raise LookError(TOO_LONG[op].format(seconds, width, height, fps, most))


def queue_check(op, path, settings):
    """A grade (a clip, not a picture) or a speed change checked against one render's budget before it is queued, so a
    long clip is refused now with what to do, not at the render (sync: the film tool's checks). Raises LookError."""
    from .media import MediaError, probe_now
    try:
        found = probe_now(path)
    except MediaError as error:
        raise LookError(str(error))
    width, height = found["display_width"] // 2 * 2, found["display_height"] // 2 * 2
    fps, seconds = nearest_fps(found["fps"]), found["seconds"]
    if not width or not height or seconds <= 0:
        raise LookError("That clip has no picture or no length.")
    if op == "speed":
        start = float(settings.get("from") or 0.0)
        end = min(float(settings["to"]), seconds) if settings.get("to") is not None else seconds
        if end - start < 0.2:
            raise LookError("The part of the clip to play is shorter than 0.2 s (the clip is {:.1f} s long).".format(seconds))
        points = [(p["at"], p["rate"]) for p in settings["points"]] if settings.get("points") else None
        _, seconds = speed_lane(end - start, settings.get("rate"), settings.get("preset"), points)
        if seconds > SPEED_SECONDS_MOST:
            raise LookError("At that speed the result would be {:.0f} s long; at most {:g} s. Speed up the slow part or use a "
                            "shorter part of the clip.".format(seconds, SPEED_SECONDS_MOST))
    fits(op, width, height, seconds, fps)


async def _clip_facts(source, kind):
    found = await media.probe(source)
    width, height = found["display_width"] // 2 * 2, found["display_height"] // 2 * 2
    if not width or not height:
        raise LookError("There is no picture in that file.")
    if kind == "image":
        return found, width, height, 0.0, 30
    if found["seconds"] <= 0:
        raise LookError("That clip has no length.")
    return found, width, height, found["seconds"], nearest_fps(await media.frame_rate(source))


def _work(work_dir):
    """The folder a job's temporary files go in, made when it isn't there (None: the system's)."""
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    return work_dir


def _media_name(source, stem="clip"):
    suffix = Path(source).suffix.lower()
    return stem + (suffix if re.fullmatch(r"\.[a-z0-9]{2,5}", suffix) else ".mp4")


async def _with_own_sound(graded, source, found, target):
    """The graded picture with the clip's own sound tracks, copied when an MP4 can hold them all (else AAC). Written
    beside the graded picture (the job's own temporary folder) and moved in whole, as hide and cutout do, so a stop
    leaves no half-written file where the result goes."""
    from .captions import MP4_AUDIO
    if not found["audio"]:
        shutil.move(str(graded), str(target))
        return
    audio = ["-c:a", "copy"] if all(c in MP4_AUDIO for c in found["audio_codecs"]) else ["-c:a", "aac", "-b:a", "192k"]
    joined = Path(graded).with_name("with_sound.mp4")
    await media._ffmpeg("-loglevel", "error", "-i", graded, "-i", source, "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", *audio,
                        "-shortest", "-movflags", "+faststart", joined, limit=1800)
    shutil.move(str(joined), str(target))


async def grade(source, kind, target, grading, node="", work_dir=None, lut=None):
    """`source` (a clip or a picture) with one grade, drawn by HyperFrames: a clip keeps its size, its frames a second
    (the nearest of 24, 25, 30, 50, 60) and its own sound, copied untouched; a picture comes back as a PNG
    (`<target stem>_graded.png`). Returns what edits.run files."""
    from . import motion
    check_grade(grading, lut is not None)
    found, width, height, seconds, fps = await _clip_facts(source, kind)
    if kind != "image":
        fits("grade", width, height, seconds, fps)   # said with what to do, not as a render too large for a film
    target = Path(target)
    name = _media_name(source, "picture" if kind == "image" else "clip")
    given = {name: source, **({LUT_FILE: lut} if lut is not None else {})}
    with tempfile.TemporaryDirectory(dir=_work(work_dir), ignore_cleanup_errors=True) as tmp:
        project = Path(tmp) / "grade"
        project.mkdir()
        (project / "index.html").write_text(grade_page(width, height, seconds or 1, name, grading, kind), encoding="utf-8")
        if kind == "image":
            made = await motion.render_project(project, Path(tmp) / "out" / "still.png", fps=30, media_files=given,
                                               frames=[0], review=False, node=node, work_dir=tmp)
            out = target.with_name(target.stem + "_graded.png")
            shutil.move(str(made["files"][0]), str(out))
            return {"seconds": 0, "width": width, "height": height, "files": [out], "each": [{"_kind": "image", "_name": "Graded picture"}],
                    "grade": grading}
        made = await motion.render_project(project, Path(tmp) / "out" / "graded.mp4", fps=fps, media_files=given,
                                           review=False, node=node, work_dir=tmp, level=False)
        await _with_own_sound(made["files"][0], source, found, target)
    done = await media.probe(target)
    return {"seconds": done["seconds"], "width": width, "height": height, "fps": fps, "grade": grading}


async def compare(source, kind, target, grades, at=None, node="", work_dir=None, lut=None):
    """One picture (`<target stem>_compare.png`): a frame of `source` (at `at` seconds, the middle by default) as it
    is and under each grade, labelled. grades: [{"label", "grade"}], 2 to 4. Returns what edits.run files."""
    from . import motion
    if not isinstance(grades, list) or not GRADE_CANDIDATES[0] <= len(grades) <= GRADE_CANDIDATES[1]:
        raise LookError("compare takes {} to {} grades, each {{\"label\", \"grade\"}}.".format(*GRADE_CANDIDATES))
    cells = [("original", {})]
    for n, entry in enumerate(grades):
        label = " ".join(str((entry or {}).get("label") or "grade {}".format(n + 1)).split())[:LABEL_CHARS]
        cells.append((label, check_grade((entry or {}).get("grade"), lut is not None)))
    found, width, height, seconds, _ = await _clip_facts(source, kind)
    target = Path(target)
    with tempfile.TemporaryDirectory(dir=_work(work_dir), ignore_cleanup_errors=True) as tmp:
        frame = Path(tmp) / "frame.png"
        moment = 0.0
        if kind == "image":
            await media._ffmpeg("-loglevel", "error", "-i", source, "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", frame)
        else:
            moment = min(max(0.0, float(seconds / 2 if at is None else at)), max(0.0, seconds - 0.05))
            if await media.frame_at(source, moment, frame, width=min(1280, width)) is None:
                raise LookError("No frame of the clip could be read at {:.2f} s.".format(moment))
        made_frame = await media.probe(frame)
        page, sheet_w, sheet_h = compare_page(cells, "frame.png", made_frame["width"], made_frame["height"])
        project = Path(tmp) / "compare"
        project.mkdir()
        (project / "index.html").write_text(page, encoding="utf-8")
        made = await motion.render_project(project, Path(tmp) / "out" / "sheet.png", fps=30,
                                           media_files={"frame.png": frame, "label.woff2": motion.FONT, **({LUT_FILE: lut} if lut else {})},
                                           frames=[0], review=False,
                                           node=node, work_dir=tmp)
        out = target.with_name(target.stem + "_compare.png")
        shutil.move(str(made["files"][0]), str(out))
    return {"seconds": 0, "width": sheet_w, "height": sheet_h, "files": [out],
            "each": [{"_kind": "image", "_name": "Grades compared · " + " / ".join(label for label, _ in cells)}],
            "at": round(moment, 2), "cells": [label for label, _ in cells], "grades": [g for _, g in cells[1:]]}


# ---------------------------------------------------------------------------------------------- speed ramps

# HyperFrames' speed presets (SPEED_PRESETS in its core): points over the result's length, 0 to 1.
SPEED_PRESETS = {
    "montage": [(0, 0.9), (0.15, 0.3), (0.5, 2.5), (0.85, 0.3), (1, 0.9)],
    "bullet": [(0, 3), (0.4, 3), (0.5, 0.15), (0.6, 3), (1, 3)],
    "jump-cut": [(0, 0.5), (0.24, 0.5), (0.26, 3), (0.5, 3), (0.52, 0.5), (0.74, 0.5), (0.76, 3), (1, 3)],
    "flash-in": [(0, 0.3), (0.6, 0.6), (1, 5)],
    "flash-out": [(0, 5), (0.4, 0.6), (1, 0.3)],
    "ramp-in": [(0, 0.5), (1, 1)],
    "ramp-out": [(0, 1), (1, 0.5)],
    "slowmo-middle": [(0, 1), (1 / 3, 0.35), (2 / 3, 0.35), (1, 1)],
}
SPEED_POINTS_MOST = 32
SPEED_SECONDS_MOST = 90.0        # the result's length
CELLS_PER_SEGMENT = 48           # HyperFrames' speedRamp: its table of clip time has 48 cells between two points


def _between(ts, t):
    """(lo, hi) of HyperFrames' binary search: ts[lo] <= t < ts[hi] (ts sorted, at least two)."""
    lo, hi = 0, len(ts) - 1
    while hi - lo > 1:
        mid = (lo + hi) >> 1
        if ts[mid] <= t:
            lo = mid
        else:
            hi = mid
    return lo, hi


def rate_at(points, t):
    """The rate at `t` of a lane [(t, rate)], as HyperFrames samples it (sampleAutomationLane, "log": geometric between
    two points)."""
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    lo, hi = _between([p[0] for p in points], t)
    (a, va), (b, vb) = points[lo], points[hi]
    if b - a <= 0:
        return vb
    x = (t - a) / (b - a)
    if va > 0 and vb > 0:
        return math.exp(math.log(va) + (math.log(vb) - math.log(va)) * x)
    return va + (vb - va) * x


def _table(points):
    """HyperFrames' own table of clip time (speedRamp buildTable): (result times, clip seconds played by then), the
    rate integrated by trapezoids over 48 cells between each two points. A few hundred steps, never a search."""
    ts, ss = [0.0], [0.0]

    def push(t):
        before = ts[-1]
        if t <= before:
            return
        ss.append(ss[-1] + (rate_at(points, before) + rate_at(points, t)) / 2 * (t - before))
        ts.append(t)
    push(max(0.0, points[0][0]))
    for (a, _), (b, _) in zip(points, points[1:]):
        if b <= 0:
            continue
        for k in range(1, CELLS_PER_SEGMENT + 1):
            push(max(a, 0.0) + (b - a) * k / CELLS_PER_SEGMENT)
    return ts, ss


def _interpolate(xs, ys, x):
    lo, hi = _between(xs, x)
    return ys[lo] + (ys[hi] - ys[lo]) * (x - xs[lo]) / (xs[hi] - xs[lo])


def source_time(points, t):
    """Seconds of the clip played after `t` seconds of the result (HyperFrames' sourceTimeAt)."""
    ts, ss = _table(points)
    if t <= 0:
        return t * points[0][1]
    if t >= ts[-1]:
        return ss[-1] + (t - ts[-1]) * points[-1][1]
    return _interpolate(ts, ss, t)


def result_length(points, length):
    """How long the result is when the lane plays `length` seconds of the clip to its end (HyperFrames'
    timeAtSourceTime, which is how it times the clip itself)."""
    ts, ss = _table(points)
    if length <= 0:
        return length / points[0][1]
    if length >= ss[-1]:
        return ts[-1] + (length - ss[-1]) / points[-1][1]
    return _interpolate(ss, ts, length)


def _lane(points):
    """A lane as the page gives it to HyperFrames: times and rates to 4 places (speed_page), in time order."""
    return sorted((round(float(t), 4), round(float(v), 4)) for t, v in points)


def speed_lane(length, rate=None, preset=None, points=None):
    """(the lane's points [(t, rate)] over the result, the result's length) for a clip part of `length` seconds,
    worked out as HyperFrames plays it. Raises LookError, before any arithmetic, when even the fastest rate of it
    makes the result longer than SPEED_SECONDS_MOST."""
    rates = [float(rate)] if rate is not None else [v for _, v in (SPEED_PRESETS[preset] if preset is not None else points)]
    if length / max(rates) > SPEED_SECONDS_MOST:
        raise LookError("At that speed the result would be over {:.0f} s long; at most {:g} s. Speed up the slow part or use a "
                        "shorter part of the clip.".format(length / max(rates), SPEED_SECONDS_MOST))
    if rate is not None:
        lane = _lane([(0.0, rate)])
        return lane, length / lane[0][1]
    if preset is not None:   # the preset's shape over its own length, stretched to the result's (the table scales with it)
        shape = SPEED_PRESETS[preset]
        lane = _lane((u * length / source_time(shape, 1.0), v) for u, v in shape)
        return lane, result_length(lane, length)
    lane = _lane(points)
    return lane, result_length(lane, length)


def speed_page(width, height, seconds, media_name, lane, start, has_audio):
    automation = {"version": 1, "lanes": [{"target": "rate", "points": [{"t": round(t, 4), "v": round(v, 4)} for t, v in lane]}]}
    body = ('<video id="clip" class="clip" src="assets/{}" data-start="0" data-media-start="{:g}" data-duration="{:g}" data-track-index="0" '
            '{} playsinline style="position: absolute; left: 0; top: 0; width: {}px; height: {}px; object-fit: cover;" '
            'data-automation=\'{}\'></video>').format(media_name, start, seconds, 'data-has-audio="true"' if has_audio else "muted",
                                                      width, height, _attr_json(automation))
    return _shell(width, height, seconds, body)


async def speed(source, target, rate=None, preset=None, points=None, start=0.0, end=None, node="", work_dir=None):
    """The clip from `start` to `end` played at a speed (rate), a preset ramp of HyperFrames' or a lane of points
    [(seconds of the result, rate)], drawn by HyperFrames: the sound follows with its pitch kept. Returns what
    edits.run files."""
    from . import motion
    found, width, height, seconds, fps = await _clip_facts(source, "video")
    end = seconds if end is None else min(float(end), seconds)
    start = max(0.0, float(start or 0.0))
    if end - start < 0.2:
        raise LookError("The part of the clip to play is shorter than 0.2 s.")
    lane, length = speed_lane(end - start, rate, preset, points)
    if length > SPEED_SECONDS_MOST:
        raise LookError("At that speed the result would be {:.0f} s long; at most {:g} s. Speed up the slow part or use a shorter "
                        "part of the clip.".format(length, SPEED_SECONDS_MOST))
    fits("speed", width, height, length, fps)
    length = round(length, 3)
    target = Path(target)
    name = _media_name(source)
    with tempfile.TemporaryDirectory(dir=_work(work_dir), ignore_cleanup_errors=True) as tmp:
        project = Path(tmp) / "speed"
        project.mkdir()
        (project / "index.html").write_text(speed_page(width, height, length, name, lane, start, found["audio"]), encoding="utf-8")
        made = await motion.render_project(project, Path(tmp) / "out" / "speed.mp4", fps=fps, media_files={name: source},
                                           review=False, node=node, work_dir=tmp, level=False)
        shutil.move(str(made["files"][0]), str(target))
    done = await media.probe(target)
    return {"seconds": done["seconds"], "width": width, "height": height, "fps": fps, "from": round(start, 3), "to": round(end, 3),
            "lane": [{"at": round(t, 3), "rate": round(v, 3)} for t, v in lane], **({"preset": preset} if preset else {})}


# ---------------------------------------------------------------------------------------------- hiding a face, a plate, an email

HIDE_STYLES = ("blur", "pixelate", "black")
HIDE_LOOKS_A_SECOND = 5          # face looks a second
HIDE_LOOKS_MOST = 300            # face looks in one span (a longer span is looked at less often)
HIDE_HOLD = 1.0                  # seconds a face's box is held over looks that missed it
HIDE_SECONDS_MOST = 600.0
FACE_GAP_MOST = 1.0              # seconds between two face looks at most: a face is never left uncovered for longer
FACE_SECONDS_MOST = HIDE_LOOKS_MOST * FACE_GAP_MOST   # so faces are hidden over 300 s at a time at most
HIDE_GROW = 0.18                 # a face's box grows this much of its size on each side (hair, chin, a turn)
BOXES_MOST = 2000                # drawn boxes in one job
MOVING = ("A moving subject needs a careful look: play the result through the whole span before it is shared, and say so "
          "to the user.")


def _box(value, what):
    if not isinstance(value, (list, tuple)) or len(value) != 4 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value):
        raise LookError("{} is [x, y, width, height] as shares of the frame (0 to 1).".format(what))
    x, y, w, h = (float(v) for v in value)
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        raise LookError("{} is [x, y, width, height] as shares of the frame (0 to 1).".format(what))
    return [x, y, min(w, 1 - x), min(h, 1 - y)]


def _grown(box, grow):
    x, y, w, h = box
    x0, y0 = max(0.0, x - w * grow), max(0.0, y - h * grow)
    x1, y1 = min(1.0, x + w * (1 + grow)), min(1.0, y + h * (1 + grow))
    return [x0, y0, x1 - x0, y1 - y0]


def _union(a, b):
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return [x0, y0, x1 - x0, y1 - y0]


def _near(a, b):
    """Whether two boxes are the same face a look later: their centres closer than the larger box's size."""
    return abs(a[0] + a[2] / 2 - b[0] - b[2] / 2) < max(a[2], b[2]) and abs(a[1] + a[3] / 2 - b[1] - b[3] / 2) < max(a[3], b[3])


def face_windows(times, found, sizes, start, end, grow=HIDE_GROW, hold=HIDE_HOLD, largest=False):
    """The boxes to draw over faces: [(from, to, [x, y, w, h] as shares)], one or more for each stretch between two
    looks. times: when each look was; found: faces.find's boxes for each (None when it couldn't look); sizes: each
    look's picture size. A face is covered from the look before it to the look after it (the union of both boxes when
    it is the same face there), and a look that missed it holds the boxes of the looks within `hold` seconds.
    largest: only the biggest face of each look (the one person the clip is about)."""
    looks = []
    for at, boxes, (w, h) in zip(times, found, sizes):
        boxes = sorted(boxes or [], key=lambda b: -b[2] * b[3])[:1 if largest else None]
        looks.append((at, [_grown([b[0] / w, b[1] / h, b[2] / w, b[3] / h], grow) for b in boxes] if w and h else []))
    filled = []
    for n, (at, boxes) in enumerate(looks):
        if not boxes:   # a missed look: the faces seen just before and just after, within hold
            near = [b for t, bs in looks if bs and abs(t - at) <= hold for b in bs]
            boxes = near
        filled.append((at, boxes))
    windows = []
    for n, (at, boxes) in enumerate(filled):
        a = start if n == 0 else at
        b = end if n == len(filled) - 1 else filled[n + 1][0]
        nxt = filled[n + 1][1] if n + 1 < len(filled) else []
        for box in boxes:   # each face, joined with the same face at the next look (it moved there)
            partner = min((o for o in nxt if _near(box, o)), default=None,
                          key=lambda o: abs(o[0] + o[2] / 2 - box[0] - box[2] / 2) + abs(o[1] + o[3] / 2 - box[1] - box[3] / 2))
            windows.append((a, b, _union(box, partner) if partner else box))
        for box in nxt:   # a face that appears at the next look is covered from this one
            if not any(_near(box, o) for o in boxes):
                windows.append((a, b, box))
    return [(round(a, 3), round(b, 3), [round(v, 4) for v in box]) for a, b, box in windows if b > a]


def box_windows(box, box_to, start, end, looks_a_second=HIDE_LOOKS_A_SECOND):
    """A box that stays (box_to None) or moves in a line to box_to at `end`: [(from, to, box)]."""
    if box_to is None:
        return [(round(start, 3), round(end, 3), box)]
    steps = max(1, math.ceil((end - start) * looks_a_second))
    at = lambda k: [box[i] + (box_to[i] - box[i]) * k / steps for i in range(4)]
    return [(round(start + (end - start) * k / steps, 3), round(start + (end - start) * (k + 1) / steps, 3),
             [round(v, 4) for v in _union(at(k), at(k + 1))]) for k in range(steps)]


def hide_graph(windows, width, height, style):
    """ffmpeg's filter graph: the clip at its played size, and over it, inside the boxes while each is on, a blurred,
    pixelated or black copy (a mask drawn on a black copy of the clip's own frames, so every box is on its frames)."""
    effect = {"blur": "gblur=sigma={:.1f}:steps=2".format(max(8.0, min(width, height) / 30)),
              "pixelate": "scale={}:{}:flags=area,scale={}:{}:flags=neighbor".format(
                  max(2, width // 40), max(2, height // 40), width, height),
              "black": "drawbox=x=0:y=0:w=iw:h=ih:c=black:t=fill"}[style]
    boxes = ",".join("drawbox=x={}:y={}:w={}:h={}:c=white:t=fill:enable='between(t\\,{:.3f}\\,{:.3f})'".format(
        int(b[0] * width), int(b[1] * height), max(2, math.ceil(b[2] * width)), max(2, math.ceil(b[3] * height)), a, z)
        for a, z, b in windows)
    return ("[0:v]scale={w}:{h}:flags=bicubic,setsar=1,format=yuv420p,split=3[base][fx][mk];"
            "[mk]format=gray,drawbox=x=0:y=0:w=iw:h=ih:c=black:t=fill,{boxes}[m];"
            "[fx]{effect}[fxo];[fxo][m]alphamerge[top];[base][top]overlay=0:0:format=auto,format=yuv420p[v]").format(
                w=width, h=height, boxes=boxes, effect=effect)


FACES_TOO_LONG = ("Hide faces over at most {:g} s at a time (they are looked for at least once a second, so none is left "
                  "uncovered for longer): hide the rest in another go.")


def look_rate(span):
    """Face looks a second over a span: five, fewer in a long span (HIDE_LOOKS_MOST in all), never fewer than one every
    FACE_GAP_MOST seconds (a span is at most FACE_SECONDS_MOST)."""
    return max(1.0 / FACE_GAP_MOST, min(float(HIDE_LOOKS_A_SECOND), HIDE_LOOKS_MOST / max(0.2, span)))


async def _face_looks(source, start, end, work):
    """(times, faces.find's boxes, sizes) of the faces in `source` from start to end, looked at five times a second
    (less often in a long span). None when the face finder isn't installed here."""
    from . import faces
    from PIL import Image
    if not faces.ready():
        return None
    rate = look_rate(end - start)
    folder = Path(work) / "looks"
    folder.mkdir()
    await media._ffmpeg("-loglevel", "error", "-ss", "{:.3f}".format(start), "-i", source, "-t", "{:.3f}".format(end - start),
                        "-vf", "fps={:.4f},scale='min(640,iw)':-2".format(rate), "-q:v", "3", folder / "look_%05d.jpg", limit=900)
    paths = sorted(folder.glob("look_*.jpg"))[:HIDE_LOOKS_MOST]
    if not paths:
        raise LookError("No frame could be read between {:g} s and {:g} s.".format(start, end))
    sizes = []
    for path in paths:
        with Image.open(path) as picture:
            sizes.append(picture.size)
    why = {}
    found = await faces.find(paths, why)
    if found is None:
        if why.get("why") == "timed out":
            raise LookError("The face finder took longer than {} s on {} frames and was stopped. Hide a shorter span at a time, "
                            "or give the face's box instead (what \"box\").".format(faces.LIMIT, len(paths)))
        if why.get("why") == "failed":
            raise LookError("The face finder stopped with an error on these frames. Give the face's box instead (what \"box\").")
        return None
    times = [start + (n + 0.5) / rate for n in range(len(paths))]
    return times, found, sizes


async def hide(source, target, start, end, what="faces", box=None, box_to=None, style="blur", work_dir=None):
    """The clip with faces (what "faces": every face found; "face": the biggest in each look), a box that stays, or a box
    that moves in a line to box_to,
    hidden from `start` to `end` (blurred, pixelated or black). Three check frames come back with it: the first, middle
    and last moment of the span. Returns what edits.run files."""
    from .captions import MP4_AUDIO
    if style not in HIDE_STYLES:
        raise LookError("style is one of: {}.".format(", ".join(HIDE_STYLES)))
    found, width, height, seconds, _ = await _clip_facts(source, "video")
    start, end = max(0.0, float(start)), min(float(end), seconds)
    if end - start < 0.04:
        raise LookError("The span to hide is outside the clip ({:.1f} s long) or shorter than a frame.".format(seconds))
    if end - start > HIDE_SECONDS_MOST:
        raise LookError("Hide at most {:g} s at a time.".format(HIDE_SECONDS_MOST))
    if what in ("faces", "face") and end - start > FACE_SECONDS_MOST:
        raise LookError(FACES_TOO_LONG.format(FACE_SECONDS_MOST))
    target = Path(target)
    facts = {}
    with tempfile.TemporaryDirectory(dir=_work(work_dir), ignore_cleanup_errors=True) as work:
        if what in ("faces", "face"):
            looked = await _face_looks(source, start, end, work)
            if looked is None:
                raise LookError("The face finder isn't installed on this studio (scripts/install_vision.py): give the face's box "
                                "instead (what \"box\").")
            times, boxes, sizes = looked
            windows = face_windows(times, boxes, sizes, start, end, largest=what == "face")
            seen = sum(1 for b in boxes if b)
            facts = {"looks": len(times), "looks_with_a_face": seen, "faces_most": max((len(b or []) for b in boxes), default=0),
                     "missed_at": [round(t, 2) for t, b in zip(times, boxes) if not b][:20]}
            if not seen:
                raise LookError("No face was found between {:g} s and {:g} s (looked {} times). Give its box instead (what \"box\").".format(
                    round(start, 2), round(end, 2), len(times)))
        else:
            windows = box_windows(_box(box, "box"), _box(box_to, "box_to") if box_to is not None else None, start, end)
        if len(windows) > BOXES_MOST:
            raise LookError("That is {} boxes to draw; at most {}. Hide a shorter span at a time.".format(len(windows), BOXES_MOST))
        script = Path(work) / "hide.txt"
        script.write_text(hide_graph(windows, width, height, style), encoding="utf-8")
        audio = ["-c:a", "copy"] if all(c in MP4_AUDIO for c in found["audio_codecs"]) else ["-c:a", "aac", "-b:a", "192k"]
        made = Path(work) / "hidden.mp4"
        await media._ffmpeg("-loglevel", "error", "-i", source, "-/filter_complex", script, "-map", "[v]", "-map", "0:a?",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", *audio, "-movflags", "+faststart", made, limit=3600)
        shutil.move(str(made), str(target))
    files, each = [target], [{"style": style, "what": what, "from": round(start, 3), "to": round(end, 3), "boxes": len(windows), **facts}]
    span = end - start
    for word, at in (("first", start + min(0.02, span / 3)), ("middle", start + span / 2), ("last", end - min(0.05, span / 3))):
        still = target.with_name("{}_check_{}.jpg".format(target.stem, word))
        try:
            await media.frame_at(target, at, still, width=min(1280, width))
        except media.MediaError:
            continue
        files.append(still)
        each.append({"_kind": "image", "_name": "Check · {} moment · {:.2f} s".format(word, at), "at": round(at, 2)})
    return {"seconds": (await media.probe(target))["seconds"], "width": width, "height": height, "files": files, "each": each,
            "note": MOVING if what != "box" or box_to is not None else "Look at the three check frames: the box must cover it in each."}
