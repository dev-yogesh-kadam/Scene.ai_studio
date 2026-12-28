"""A module's brand (Task 21 Part 5), kept in its NeuralCore: no second place for brands. A brand is

- the "Brand" style entry: its palette (the colours, the main one first), its notes (a few rules, " · " between them) and
  its facts ({"brand": {"fonts", "ground", "text"}}): the fonts by family name, the ground and text colours;
- the logo: a style entry that is a picture marked as the brand's logo (facts {"brand_logo": true}, or "logo" in its name);
- the user's own font files, each a style entry of kind "font", kept only when the user said they may use it (the
  NeuralCore panel asks, POST /api/kit/font). A font file is a woff2, ttf or otf of at most FONT_MOST bytes, checked
  here by hand (its signature, its table directory and the tables a font needs, with every offset inside the file;
  a WOFF2 decompressed with brotli, at most WOFF2_MOST bytes, and the font inside it checked the same way),
  and served at the render from the project's own lib/fonts/brand/, as fonts.py serves the studio's 57 families.

Every motion project and single page of the module takes the brand by itself at the render (stage: CSS variables
--brand-1, --brand-2 ..., --brand-ground, --brand-text, --brand-font; the own fonts' @font-face; the logo as
assets/brand-logo.<type>), the page writer is told it with every brief (brief), and a library item's colour and font
variables the agent left empty are filled from it (item_values). A module with nothing of this has no brand.
"""

import hashlib
import json
import logging
import re
import shutil
import struct
import time
from pathlib import Path

from . import fonts, kit

log = logging.getLogger(__name__)

BRAND_NAME = "Brand"
FONT_MOST = 10 * 1024 * 1024        # bytes of one font file
FONTS_MOST = 6                      # font files of one module's brand
COLOURS_MOST = 8
RULES_MOST = 6
RULE_CHARS = 160
HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
FAMILY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{0,58}[A-Za-z0-9]$|^[A-Za-z0-9]$")
FORMATS = {"woff2": ("woff2", ".woff2"), "truetype": ("truetype", ".ttf"), "opentype": ("opentype", ".otf")}
WOFF2_MOST = 32 * 1024 * 1024    # bytes a WOFF2's tables may come to, decompressed (and its glyphs rebuilt)
WOFF2_RATIO = 200                 # times smaller its compressed tables may be (a font's are a few times; a bomb's thousands)
POINTS_MOST = 8_000_000           # points in all a WOFF2's glyphs may have (a big CJK font has 7.4 million)
POINTS_PER_BYTE = 3               # and per byte of the file (real fonts have at most 1.5; a CPU bomb dozens)
GLYPH_POINTS_MOST = 30_000        # points one glyph may have (the most found in a real font: 13,667)
NEEDED = (b"cmap", b"head", b"hhea", b"hmtx", b"maxp", b"name")
# WOFF2's known table tags, by their index in a table directory entry's flags (the WOFF2 specification, 5.1)
WOFF2_TAGS = [t.encode("latin-1") for t in (
    "cmap", "head", "hhea", "hmtx", "maxp", "name", "OS/2", "post", "cvt ", "fpgm", "glyf", "loca", "prep", "CFF ", "VORG",
    "EBDT", "EBLC", "gasp", "hdmx", "kern", "LTSH", "PCLT", "VDMX", "vhea", "vmtx", "BASE", "GDEF", "GPOS", "GSUB", "EBSC",
    "JSTF", "MATH", "CBDT", "CBLC", "COLR", "CPAL", "SVG ", "sbix", "acnt", "avar", "bdat", "bloc", "bsln", "cvar", "fdsc",
    "feat", "fmtx", "fvar", "gvar", "hsty", "just", "lcar", "mort", "morx", "opbd", "prop", "trak", "Zapf", "Silf", "Glat",
    "Gloc", "Feat", "Sill")]


class BrandError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- a font file, checked

def _base128(data, at):
    """WOFF2's UIntBase128 at `at`: (value, next offset). Raises BrandError when it is not one."""
    value = 0
    for n in range(5):
        if at >= len(data):
            raise BrandError("The font file ends inside its table directory.")
        byte = data[at]
        at += 1
        if n == 0 and byte == 0x80:
            raise BrandError("The font file's table directory is not well formed.")
        if value & 0xFE000000:
            raise BrandError("The font file's table directory is not well formed.")
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, at
    raise BrandError("The font file's table directory is not well formed.")


class _Stream:
    """One of a transformed glyf table's streams, read with every read inside it (BrandError when one isn't)."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        if n < 0 or self.at + n > len(self.data):
            raise BrandError("The font file's glyphs run past their data.")
        self.at += n
        return self.data[self.at - n:self.at]

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack(">H", self.take(2))[0]

    def i16(self):
        return struct.unpack(">h", self.take(2))[0]

    def u255(self):
        """WOFF2's 255UInt16."""
        code = self.u8()
        return self.u16() if code == 253 else self.u8() + 253 if code == 255 else self.u8() + 506 if code == 254 else code


def _signed(flag, value):
    return value if flag & 1 else -value


def _triplet(flag, b):
    """(dx, dy) of one point of a transformed simple glyph: its flag (on-curve bit off) and its data bytes (WOFF2 5.2)."""
    if flag < 10:
        return 0, _signed(flag, ((flag & 14) << 7) + b[0])
    if flag < 20:
        return _signed(flag, (((flag - 10) & 14) << 7) + b[0]), 0
    if flag < 84:
        f = flag - 20
        return _signed(flag, 1 + (f & 0x30) + (b[0] >> 4)), _signed(flag >> 1, 1 + ((f & 0x0C) << 2) + (b[0] & 0x0F))
    if flag < 120:
        f = flag - 84
        return _signed(flag, 1 + ((f // 12) << 8) + b[0]), _signed(flag >> 1, 1 + (((f % 12) >> 2) << 8) + b[1])
    if flag < 124:
        return _signed(flag, (b[0] << 4) + (b[1] >> 4)), _signed(flag >> 1, ((b[1] & 0x0F) << 8) + b[2])
    return _signed(flag, (b[0] << 8) + b[1]), _signed(flag >> 1, (b[2] << 8) + b[3])


def _points(points, overlap):
    """A simple glyph's flags, x and y bytes as a TrueType glyf table keeps them (short forms and repeats used)."""
    flags, xs, ys = [], bytearray(), bytearray()
    last_x = last_y = 0
    for n, (x, y, on) in enumerate(points):
        flag = (1 if on else 0) | (0x40 if overlap and n == 0 else 0)
        dx, dy = x - last_x, y - last_y
        last_x, last_y = x, y
        if dx == 0:
            flag |= 0x10
        elif -256 < dx < 256:
            flag |= 0x02 | (0x10 if dx > 0 else 0)
            xs.append(abs(dx))
        else:
            xs += struct.pack(">h", dx)
        if dy == 0:
            flag |= 0x20
        elif -256 < dy < 256:
            flag |= 0x04 | (0x20 if dy > 0 else 0)
            ys.append(abs(dy))
        else:
            ys += struct.pack(">h", dy)
        flags.append(flag)
    out, n = bytearray(), 0
    while n < len(flags):
        repeat = 0
        while n + repeat + 1 < len(flags) and flags[n + repeat + 1] == flags[n] and repeat < 255:
            repeat += 1
        out += bytes([flags[n] | 0x08, repeat]) if repeat else bytes([flags[n]])
        n += repeat + 1
    return bytes(out) + bytes(xs) + bytes(ys)


def _count_points(contours, npoints, count, most, flag_bytes, glyph_bytes):
    """Every glyph's points added up from the nContour and nPoints streams alone (no point is read). Raises BrandError
    when a glyph has more than GLYPH_POINTS_MOST, all more than `most`, or the flag and glyph streams can't hold them
    (each point takes a flag byte and at least one byte of its own)."""
    contours, npoints, total = _Stream(contours), _Stream(npoints), 0
    for _ in range(count):
        n = contours.i16()
        if n <= 0:
            continue
        points = 0
        for _ in range(n):
            points += npoints.u255()
            if points > GLYPH_POINTS_MOST:
                raise BrandError("The font file has a glyph with more than {:,} points.".format(GLYPH_POINTS_MOST))
        total += points
        if total > most:
            raise BrandError("The font file has more points than a font its size has.")
    if total > flag_bytes or total > glyph_bytes:
        raise BrandError("The font file's glyphs run past their data.")


def _glyf(data, glyphs, loca_format, points_most=POINTS_MOST):
    """A transformed glyf table rebuilt as TrueType's glyf and loca (WOFF2 5.1-5.3): (glyf, loca, each glyph's xMin).
    Every stream is read inside its bounds; raises BrandError when the data doesn't make the glyphs it says it does.
    The points are counted first, before any is rebuilt: at most GLYPH_POINTS_MOST in a glyph, `points_most` in all
    (else a small file of zero-length points takes the CPU for long)."""
    if len(data) < 36:
        raise BrandError("The font file's glyph table is too short.")
    _, options, count, index_format = struct.unpack(">HHHH", data[:8])
    sizes = struct.unpack(">7I", data[8:36])
    if count != glyphs or index_format != loca_format:
        raise BrandError("The font file's glyph table doesn't match its head and maxp tables.")
    streams, at = [], 36
    for size in sizes:
        if at + size > len(data):
            raise BrandError("The font file's glyph table runs past its data.")
        streams.append(_Stream(data[at:at + size]))
        at += size
    contours, npoints, flagst, glyphst, composite, bbox, instructions = streams
    _count_points(contours.data, npoints.data, count, points_most, len(flagst.data), len(glyphst.data))
    bitmap = bbox.take(4 * ((count + 31) // 32))
    overlap = data[at:at + (count + 7) // 8] if options & 1 else b""
    if options & 1 and len(overlap) != (count + 7) // 8:
        raise BrandError("The font file's glyph table runs past its data.")
    glyf, offsets, x_mins = bytearray(), [], []
    for g in range(count):
        offsets.append(len(glyf))
        has_box = bitmap[g >> 3] & (0x80 >> (g & 7))
        n = contours.i16()
        if n == 0:
            if has_box:
                raise BrandError("The font file gives an empty glyph a box.")
            x_mins.append(0)
            continue
        if n == -1:
            if not has_box:
                raise BrandError("The font file's composite glyph has no box.")
            start, more, hinted = composite.at, True, False
            while more:
                flags = composite.u16()
                if composite.u16() >= count:
                    raise BrandError("The font file's composite glyph names a glyph it hasn't.")
                composite.take((4 if flags & 0x0001 else 2) + (2 if flags & 0x0008 else 4 if flags & 0x0040 else 8 if flags & 0x0080 else 0))
                more, hinted = bool(flags & 0x0020), hinted or bool(flags & 0x0100)
            box = bbox.take(8)
            body = struct.pack(">h", -1) + box + composite.data[start:composite.at]
            if hinted:
                size = glyphst.u255()
                body += struct.pack(">H", size) + instructions.take(size)
        elif n > 0:
            ends, total = [], 0
            for _ in range(n):
                total += npoints.u255()
                ends.append(total - 1)
            if total > 0xFFFF:
                raise BrandError("The font file has a glyph with too many points.")
            points, x, y = [], 0, 0
            for _ in range(total):
                flag = flagst.u8()
                low = flag & 0x7F
                dx, dy = _triplet(low, glyphst.take(1 if low < 84 else 2 if low < 120 else 3 if low < 124 else 4))
                x, y = x + dx, y + dy
                points.append((x, y, not flag >> 7))
            size = glyphst.u255()
            hints = instructions.take(size)
            if has_box:
                box = bbox.take(8)
            elif points:
                box = struct.pack(">hhhh", min(p[0] for p in points), min(p[1] for p in points),
                                  max(p[0] for p in points), max(p[1] for p in points))
            else:
                box = bytes(8)
            first = bool(overlap) and bool(overlap[g >> 3] & (0x80 >> (g & 7)))
            body = (struct.pack(">h", n) + box + struct.pack(">{}H".format(n), *ends) + struct.pack(">H", size) + hints
                    + _points(points, first))
        else:
            raise BrandError("The font file has a glyph that isn't one.")
        x_mins.append(struct.unpack(">h", box[:2])[0])
        glyf += body + b"\x00" * (-len(body) % 4)
        if len(glyf) > WOFF2_MOST:
            raise BrandError("The font file's glyphs come to more than {} MB.".format(WOFF2_MOST // (1024 * 1024)))
    offsets.append(len(glyf))
    if loca_format == 0:
        if offsets[-1] >= 0x20000:
            raise BrandError("The font file's glyphs don't fit its short glyph index.")
        loca = struct.pack(">{}H".format(len(offsets)), *(o // 2 for o in offsets))
    else:
        loca = struct.pack(">{}I".format(len(offsets)), *offsets)
    return bytes(glyf), loca, x_mins


def _hmtx(data, glyphs, metrics, x_mins):
    """A transformed hmtx table rebuilt (WOFF2 5.4): the left side bearings it left out are the glyphs' xMin."""
    if not 1 <= metrics <= glyphs:
        raise BrandError("The font file's hhea and maxp tables don't agree.")
    stream = _Stream(data)
    flags = stream.u8()
    if flags & 0xFC or not flags & 0x03:
        raise BrandError("The font file's hmtx table is not well formed.")
    advances = [stream.u16() for _ in range(metrics)]
    bearings = x_mins[:metrics] if flags & 1 else [stream.i16() for _ in range(metrics)]
    rest = x_mins[metrics:] if flags & 2 else [stream.i16() for _ in range(glyphs - metrics)]
    if stream.at != len(data):
        raise BrandError("The font file's hmtx table is not well formed.")
    return b"".join(struct.pack(">Hh", a, b) for a, b in zip(advances, bearings)) + struct.pack(">{}h".format(len(rest)), *rest)


def _unbrotli(stream, size):
    """A WOFF2's brotli stream decompressed to exactly `size` bytes (at most WOFF2_MOST): never more is made, so a
    stream that would come to more (a bomb) is refused, as is one that ends early or isn't brotli."""
    try:
        import brotli
    except ImportError:
        raise BrandError("The studio can't read a .woff2 just now: give the .ttf or .otf.")
    unpack = brotli.Decompressor()
    try:
        out = unpack.process(stream, output_buffer_limit=size + 1)
        done = unpack.is_finished()
    except brotli.error:
        raise BrandError("The font file's compressed tables are damaged.")
    if len(out) > size or (not done and len(out) == size):
        raise BrandError("The font file's compressed tables come to more than it says.")
    if not done or len(out) != size:
        raise BrandError("The font file's compressed tables end early.")
    return out


def _woff2(data):
    """The TrueType or OpenType font inside a WOFF2 file, rebuilt from its brotli-compressed tables with its header,
    directory and sizes checked (transformed glyf, loca and hmtx tables rebuilt too). Raises BrandError."""
    if len(data) < 48:
        raise BrandError("That is not a font file: it is too short.")
    (_, flavor, length, count, reserved, total_sfnt, compressed, _, _, meta_at, meta_size, _, private_at,
     private_size) = struct.unpack(">4sIIHHIIHHIIIII", data[:48])
    if length != len(data):
        raise BrandError("The font file's length doesn't match what it says it is.")
    if flavor not in (0x00010000, 0x4F54544F) or reserved or not 1 <= count <= 128:
        raise BrandError("The font file's header is not a font's.")
    at, tables = 48, []
    for _ in range(count):
        if at >= len(data):
            raise BrandError("The font file ends inside its table directory.")
        flags = data[at]
        at += 1
        index, version = flags & 0x3F, flags >> 6
        if index == 63:
            tag = data[at:at + 4]
            at += 4
            if len(tag) != 4 or not all(32 <= b < 127 for b in tag):
                raise BrandError("The font file names a table that isn't one.")
        else:
            if index >= len(WOFF2_TAGS):
                raise BrandError("The font file names a table that isn't one.")
            tag = WOFF2_TAGS[index]
        size, at = _base128(data, at)
        stored = size
        transformed = (tag in (b"glyf", b"loca") and version == 0) or (tag not in (b"glyf", b"loca") and version != 0)
        if transformed:
            stored, at = _base128(data, at)
            if (tag in (b"glyf", b"loca") and version != 0) or (tag not in (b"glyf", b"loca", b"hmtx")) or version > 1:
                raise BrandError("The font file's table {} uses a transform browsers don't know.".format(tag.decode("latin-1").strip()))
        elif tag in (b"glyf", b"loca") and version != 3:
            raise BrandError("The font file's table {} uses a transform browsers don't know.".format(tag.decode("latin-1").strip()))
        if any(t[0] == tag for t in tables):
            raise BrandError("The font file has the table {} twice.".format(tag.decode("latin-1")))
        tables.append((tag, transformed, size, stored))
    flags = {t[0]: t[1] for t in tables}
    if flags.get(b"glyf") != flags.get(b"loca") or (b"glyf" in flags) != (b"loca" in flags):
        raise BrandError("The font file's glyf and loca tables must both be transformed or neither.")
    if flags.get(b"hmtx") and not flags.get(b"glyf"):
        raise BrandError("The font file's hmtx table is transformed without its glyphs.")
    if flags.get(b"loca") and next(t[3] for t in tables if t[0] == b"loca"):
        raise BrandError("The font file's loca table is not well formed.")
    unpacked = sum(t[3] for t in tables)
    if at + compressed > len(data) or not compressed or not total_sfnt:
        raise BrandError("The font file's tables don't fit in it.")
    for start, size in ((meta_at, meta_size), (private_at, private_size)):
        if (start or size) and (start < at + compressed or start + size > len(data)):
            raise BrandError("The font file's extra data doesn't fit in it.")
    end = at + compressed   # the file ends where the font does: its blocks one after another, at most 3 bytes of
    for start, size in sorted(b for b in ((meta_at, meta_size), (private_at, private_size)) if b[0] or b[1]):   # padding
        if start < end or start - end > 3:
            raise BrandError("The font file has more in it than its font.")
        end = start + size
    if len(data) - end > 3:
        raise BrandError("The font file has more after its font: it isn't only a font.")
    sfnt_size = 12 + 16 * count + sum(t[2] + (-t[2] % 4) for t in tables)
    if max(unpacked, sfnt_size, total_sfnt) > WOFF2_MOST:
        raise BrandError("The font file's tables come to more than {} MB.".format(WOFF2_MOST // (1024 * 1024)))
    if unpacked > compressed * WOFF2_RATIO:
        raise BrandError("The font file's tables are compressed far more than a font's are.")
    if total_sfnt != sfnt_size:
        raise BrandError("The font file's size of its tables doesn't match its table directory.")
    raw = _unbrotli(data[at:at + compressed], unpacked)
    found, at = {}, 0
    for tag, transformed, size, stored in tables:
        found[tag] = raw[at:at + stored]
        at += stored
    if flags.get(b"glyf"):
        head, maxp, hhea = found.get(b"head", b""), found.get(b"maxp", b""), found.get(b"hhea", b"")
        if len(head) < 54 or len(maxp) < 6:
            raise BrandError("The font file lacks tables every font has (head, maxp).")
        glyphs = struct.unpack(">H", maxp[4:6])[0]
        found[b"glyf"], found[b"loca"], x_mins = _glyf(found[b"glyf"], glyphs, struct.unpack(">h", head[50:52])[0],
                                                     min(POINTS_MOST, POINTS_PER_BYTE * len(data)))
        if len(found[b"loca"]) != next(t[2] for t in tables if t[0] == b"loca"):
            raise BrandError("The font file's loca table is not the size it says.")
        if flags.get(b"hmtx"):
            if len(hhea) < 36:
                raise BrandError("The font file lacks tables every font has (hhea).")
            found[b"hmtx"] = _hmtx(found[b"hmtx"], glyphs, struct.unpack(">H", hhea[34:36])[0], x_mins)
            if len(found[b"hmtx"]) != next(t[2] for t in tables if t[0] == b"hmtx"):
                raise BrandError("The font file's hmtx table is not the size it says.")
    tags = sorted(found)
    out, body, offset = bytearray(), bytearray(), 12 + 16 * len(tags)
    power = 1 << (len(tags).bit_length() - 1)
    out += struct.pack(">IHHHH", flavor, len(tags), power * 16, power.bit_length() - 1, len(tags) * 16 - power * 16)
    for tag in tags:
        table = found[tag]
        out += struct.pack(">4sIII", tag, 0, offset + len(body), len(table))
        body += table + b"\x00" * (-len(table) % 4)
    return bytes(out + body)


def _sfnt(data):
    """{tag: (offset, length)} of a TrueType or OpenType file, its directory checked. Raises BrandError."""
    if len(data) < 12:
        raise BrandError("That is not a font file: it is too short.")
    version, count = struct.unpack(">IH", data[:6])
    if version not in (0x00010000, 0x4F54544F, 0x74727565):
        raise BrandError("That is not a TrueType or OpenType font (a font collection isn't taken).")
    if not 1 <= count <= 128 or 12 + 16 * count > len(data):
        raise BrandError("The font file's table directory doesn't fit in it.")
    tables = {}
    for n in range(count):
        tag, _, offset, length = struct.unpack(">4sIII", data[12 + 16 * n:28 + 16 * n])
        if not all(32 <= b < 127 for b in tag):
            raise BrandError("The font file names a table that isn't one.")
        if offset < 12 + 16 * count or offset + length > len(data) or tag in tables:
            raise BrandError("The font file's table {} doesn't fit in it.".format(tag.decode("latin-1").strip()))
        tables[tag] = (offset, length)
    head = tables.get(b"head")
    if head and (head[1] < 54 or struct.unpack(">I", data[head[0] + 12:head[0] + 16])[0] != 0x5F0F3CF5):
        raise BrandError("The font file's head table is not a font's.")
    return tables, version


def _family_in(data, tables):
    """The family a TrueType or OpenType file names in its name table (its typographic family, else its family), or ""."""
    if b"name" not in tables:
        return ""
    offset, length = tables[b"name"]
    table = data[offset:offset + length]
    if len(table) < 6:
        return ""
    _, count, strings = struct.unpack(">HHH", table[:6])
    found = {}
    for n in range(count):
        record = table[6 + 12 * n:18 + 12 * n]
        if len(record) < 12:
            break
        platform, encoding, _, name_id, size, at = struct.unpack(">HHHHHH", record)
        raw = table[strings + at:strings + at + size]
        if name_id not in (1, 16) or len(raw) != size:
            continue
        try:
            text = raw.decode("utf-16-be") if platform in (0, 3) else raw.decode("mac_roman") if platform == 1 else ""
        except UnicodeDecodeError:
            continue
        text = " ".join(text.split())
        if text and (name_id, platform == 3) not in found:
            found[(name_id, platform == 3)] = text
    for key in ((16, True), (16, False), (1, True), (1, False)):
        if key in found:
            return found[key][:60]
    return ""


def check_font(data, filename=""):
    """A font file the user gave, checked: {"format": woff2 | truetype | opentype, "family": the family its name table
    gives, "sha256"}. Raises BrandError with what is wrong: too large, not a woff2, ttf or otf by its own bytes
    (whatever it is called), a table directory that doesn't fit, a font that lacks the tables every font has. A WOFF2
    is decompressed (at most WOFF2_MOST bytes) and the font inside it checked by the same rules as a .ttf or .otf."""
    data = bytes(data or b"")
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix and suffix not in (".woff2", ".ttf", ".otf"):
        raise BrandError("Only a .woff2, .ttf or .otf font file is taken.")
    if len(data) > FONT_MOST:
        raise BrandError("The font file is larger than {} MB.".format(FONT_MOST // (1024 * 1024)))
    if data[:4] == b"wOF2":
        try:
            font = _woff2(data)
        except struct.error:      # a point or box outside what a glyph can hold
            raise BrandError("The font file has a glyph that isn't one.")
    elif data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        font = data
    else:
        raise BrandError("That is not a font file (a .woff2, .ttf or .otf), whatever its name says.")
    tables, version = _sfnt(font)
    fmt = "woff2" if font is not data else "opentype" if version == 0x4F54544F else "truetype"
    family = _family_in(font, tables)
    glyphs = (b"CFF " in tables or b"CFF2" in tables) if version == 0x4F54544F else (b"glyf" in tables and b"loca" in tables)
    missing = [t.decode("latin-1").strip() for t in NEEDED if t not in tables]
    if missing or not glyphs:
        raise BrandError("The font file lacks tables every font has ({}).".format(", ".join(missing) or "its glyphs"))
    return {"format": fmt, "family": family, "sha256": hashlib.sha256(data).hexdigest()}


def clean_family(name):
    """A family name as a page names it: letters, digits, spaces and hyphens. Raises BrandError."""
    name = " ".join(str(name or "").split())
    if not FAMILY.match(name):
        raise BrandError("Name the font by its family: letters, digits, spaces and hyphens (\"Kesar Display\").")
    if name.lower() in fonts.FAMILY_OF or name.lower() in fonts.GENERIC:
        raise BrandError("\"{}\" is one of the studio's own fonts: give yours a name of its own.".format(name))
    return name


# ---------------------------------------------------------------------------------------------- the brand in NeuralCore

def _facts(row):
    found = (row or {}).get("facts") or "{}"
    try:
        found = found if isinstance(found, dict) else json.loads(found)
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _entry(rows):
    return next((r for r in rows if r["tag"] == "style" and isinstance(_facts(r).get("brand"), dict)), None)


def _is_logo(row):
    return row["tag"] == "style" and row["kind"] == "image" and (_facts(row).get("brand_logo") is True or
                                                                 re.search(r"\blogo\b", row["name"], re.IGNORECASE))


def colours_in(text):
    """The hex colours in a text, each as #rrggbb, in order, once each."""
    out = []
    for found in HEX.findall(str(text or "")):
        h = found[1:]
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        if "#" + h.lower() not in out:
            out.append("#" + h.lower())
    return out


def of_module(db, user_id, module, assets_dir):
    """The module's brand as the renders take it, or None when the module has none: {"colours", "ground", "text",
    "fonts" (family names), "rules", "logo": {"asset", "path"} or None, "font_files": [{"family", "format", "path",
    "sha256", "asset"}]}. Only this module's NeuralCore is read (kept under its keeper, kit.keeper_of); a file whose
    hash is no longer the one checked when it came in is left out."""
    if not module:
        return None
    rows = kit.entries(db, user_id, module)
    if not rows:
        return None
    keeper = kit.keeper_of(db, user_id, module)
    folder = Path(assets_dir) / str(keeper)
    entry = _entry(rows)
    said = _facts(entry).get("brand", {}) if entry else {}
    logo = next((r for r in sorted(rows, key=lambda r: -float(r.get("created") or 0)) if _is_logo(r)), None)
    files = []
    for row in rows:
        facts = _facts(row).get("font")
        if row["kind"] != "font" or not isinstance(facts, dict) or len(files) >= FONTS_MOST:
            continue
        path = folder / row["filename"]
        if path.is_file() and path.resolve().is_relative_to(folder.resolve()):
            files.append({"family": facts.get("family") or row["name"], "format": facts.get("format", "woff2"), "path": path,
                          "sha256": facts.get("sha256", ""), "asset": row["id"]})
    brand = {"colours": colours_in(entry.get("palette")) if entry else [],
             "ground": said.get("ground") if HEX.fullmatch(str(said.get("ground") or "")) else "",
             "text": said.get("text") if HEX.fullmatch(str(said.get("text") or "")) else "",
             "fonts": [f for f in said.get("fonts") or [] if isinstance(f, str) and FAMILY.match(f)][:4] +
                      [f["family"] for f in files if f["family"] not in (said.get("fonts") or [])],
             "rules": [r.strip() for r in re.split(r"\s+·\s+|\n|;", entry.get("use_note") or "") if r.strip()][:RULES_MOST] if entry else [],
             "logo": None, "font_files": files}
    if logo is not None and (folder / logo["filename"]).is_file():
        brand["logo"] = {"asset": logo["id"], "path": folder / logo["filename"]}
    if not (brand["colours"] or brand["fonts"] or brand["rules"] or brand["logo"]):
        return None
    return brand


def save(db, assets_dir, user_id, module, colours=None, fonts_named=None, rules=None, ground=None, text=None):
    """Keep the module's brand in its NeuralCore (the "Brand" style entry, made or changed). Values left None stay as
    they are. Returns the entry's id. Raises BrandError for a value that isn't one."""
    if not module:
        raise BrandError("A brand belongs to a module: there is none outside a project.")
    keeper = kit.keeper_of(db, user_id, module)
    rows = kit.entries(db, user_id, module)
    entry = _entry(rows)
    said = dict(_facts(entry).get("brand", {})) if entry else {}
    palette = entry.get("palette") if entry else ""
    if colours is not None:
        if not isinstance(colours, list) or not all(isinstance(c, str) and HEX.fullmatch(c.strip()) for c in colours):
            raise BrandError("colours is a list of #rrggbb colours, the main one first.")
        palette = " ".join(colours_in(" ".join(colours))[:COLOURS_MOST])
    for key, value in (("ground", ground), ("text", text)):
        if value is not None:
            if value and not HEX.fullmatch(str(value).strip()):
                raise BrandError("{} is a #rrggbb colour.".format(key))
            said[key] = colours_in(value)[0] if value else ""
    if fonts_named is not None:
        if not isinstance(fonts_named, list) or len(fonts_named) > 4:
            raise BrandError("fonts is a list of up to 4 family names, the titles' first.")
        named = []
        for name in fonts_named:
            name = " ".join(str(name or "").split())
            if not FAMILY.match(name):
                raise BrandError("A font is named by its family (\"Archivo\"), letters, digits, spaces and hyphens.")
            named.append(name)
        said["fonts"] = named
    note = entry.get("use_note") if entry else ""
    if rules is not None:
        if not isinstance(rules, list) or len(rules) > RULES_MOST:
            raise BrandError("rules is a list of up to {} short rules.".format(RULES_MOST))
        cleaned = [" ".join(str(r or "").split())[:RULE_CHARS] for r in rules]
        if any(re.search(r"[<>]", r) for r in cleaned):
            raise BrandError("A rule is plain words.")
        note = " · ".join(r for r in cleaned if r)
    folder = Path(assets_dir) / str(keeper)
    if entry is None:
        asset = kit.add(db, folder, keeper, module, "This module's brand: its colours are the palette, its rules the notes."
                        .encode("utf-8"), "brand.txt", "text", BRAND_NAME, "style", named=True)
    else:
        asset = entry["id"]
    facts = dict(_facts(kit.entry(db, keeper, asset) or {}), brand=said)
    db.run("UPDATE assets SET palette = ?, use_note = ?, facts = ? WHERE id = ? AND user_id = ?",
           (str(palette or "")[:kit.PALETTE_CHARS], kit.clean_note(note), json.dumps(facts), asset, keeper))
    return asset


def mark_logo(db, assets_dir, outputs_folder, user_id, module, item):
    """A library item of the module (a row kit.item_in_module gave: the logo op's cut-out PNG, or the picture the user
    gave) kept as the brand's logo: a style entry marked {"brand_logo": true}. Returns its id."""
    source = Path(outputs_folder) / item["filename"]
    if item["kind"] != "image" or not source.is_file():
        raise BrandError("The logo is a picture of this module (the logo op's cut-out PNG is best).")
    keeper = kit.keeper_of(db, user_id, module)
    asset = kit.add(db, Path(assets_dir) / str(keeper), keeper, module, source.read_bytes(), source.name, "image",
                    "Brand logo", "style", made_from=item["id"])
    facts = dict(_facts(kit.entry(db, keeper, asset) or {}), brand_logo=True)
    db.run("UPDATE assets SET facts = ? WHERE id = ? AND user_id = ?", (json.dumps(facts), asset, keeper))
    return asset


def add_font(db, assets_dir, user_id, module, data, filename, family="", allowed=False):
    """The user's own font file kept for the module's brand, only when they said they may use it (`allowed`).
    Returns {"asset", "family", "format"}. Raises BrandError."""
    if allowed is not True:
        raise BrandError("A font file is used only when you say you may use it (its licence lets you).")
    if not module:
        raise BrandError("A brand belongs to a module: open a project first.")
    found = check_font(data, filename)
    name = clean_family(family or found["family"])
    rows = kit.entries(db, user_id, module)
    if sum(1 for r in rows if r["kind"] == "font") >= FONTS_MOST:
        raise BrandError("A brand keeps at most {} font files.".format(FONTS_MOST))
    keeper = kit.keeper_of(db, user_id, module)
    suffix = FORMATS[found["format"]][1]
    asset = kit.add(db, Path(assets_dir) / str(keeper), keeper, module, bytes(data), re.sub(r"[^\w-]+", "-", name) + suffix, "font",
                    name, "style", use_note="The brand's own font; the user said they may use it.")
    facts = {"font": {"family": name, "format": found["format"], "sha256": found["sha256"], "allowed_by": int(user_id),
                      "allowed_at": round(time.time())}}
    db.run("UPDATE assets SET facts = ?, name = ? WHERE id = ? AND user_id = ?", (json.dumps(facts), name, asset, keeper))
    return {"asset": asset, "family": name, "format": found["format"]}


# ---------------------------------------------------------------------------------------------- the brand in a render

HEAD = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)


def first_in_head(page, block):
    """`page` with `block` first in its head; with no head, first after its <!doctype> (never before it: that would
    put the page in quirks mode), else first of all. motion.sealed, the brand's and a template's styles all use it."""
    found = HEAD.search(page)
    if found:
        return page[:found.end()] + block + page[found.end():]
    doctype = re.match(r"\s*<!doctype[^>]*>", page, re.IGNORECASE)
    at = doctype.end() if doctype else 0
    return page[:at] + block + page[at:]


def css(brand):
    """The brand as CSS custom properties on :root (only checked #rrggbb colours and family names go in)."""
    if not brand:
        return ""
    props = ["--brand-{}:{}".format(n, c) for n, c in enumerate(brand.get("colours") or [], start=1)]
    for key in ("ground", "text"):
        if brand.get(key):
            props.append("--brand-{}:{}".format(key, brand[key]))
    if brand.get("fonts"):
        props.append("--brand-font:{}".format(",".join('"{}"'.format(f) for f in brand["fonts"][:2])))
    return ":root{{{}}}".format(";".join(props)) if props else ""


def stage(project, brand, words=None):
    """Put the module's brand in a staged project or page folder: its CSS variables and the @font-face of each own font
    the pages name (files in lib/fonts/brand/) first in index.html's head, and the logo as assets/brand-logo.<type>
    unless the project has one. Safe to run again. File work: callers run it off the event loop.

    An own font goes in only when its bytes still have the SHA-256 kept when it was checked at upload (check_font):
    it is not parsed again here, so a font kept under an older check, or a WOFF2 while brotli is missing, still
    renders. One that is missing, changed or has no hash kept is left out with a warning in the log, never silently."""
    if not brand:
        return
    project = Path(project)
    index = project / "index.html"
    if not index.is_file():
        return
    texts = " ".join([words or ""] + [p.read_text(encoding="utf-8", errors="replace") for p in project.rglob("*")
                                       if p.is_file() and p.suffix.lower() in (".html", ".css", ".js")
                                       and p.relative_to(project).parts[0] != "lib"])
    named = {n.lower() for n in fonts.named_in(texts)}
    by_variable = "var(--brand-font" in texts.replace(" ", "")   # the page names the brand's font by its variable
    rules = []
    for face in brand.get("font_files") or []:
        if face["family"].lower() not in named and not (by_variable and face["family"] in (brand.get("fonts") or [])[:2]):
            continue
        try:
            data = Path(face["path"]).read_bytes()
        except OSError as error:
            log.warning("Brand font %r (asset %s) left out of %s: its file can't be read (%s).", face["family"],
                        face.get("asset"), project, type(error).__name__)
            continue
        digest = hashlib.sha256(data).hexdigest()
        if not face.get("sha256") or digest != face["sha256"] or face.get("format") not in FORMATS:
            log.warning("Brand font %r (asset %s) left out of %s: %s.", face["family"], face.get("asset"), project,
                        "it has changed since it was checked" if face.get("sha256") else "no checked hash is kept for it")
            continue   # changed since it was checked (or never checked): never used
        fmt, suffix = FORMATS[face["format"]]
        target = "lib/fonts/brand/{}{}".format(digest[:16], suffix)
        (project / target).parent.mkdir(parents=True, exist_ok=True)
        (project / target).write_bytes(data)
        rules.append('@font-face{{font-family:"{}";font-display:block;src:url("{}") format("{}");}}'.format(face["family"], target, fmt))
    block = "<style data-studio-brand>\n{}\n{}\n</style>".format(css(brand), "\n".join(rules))
    page = index.read_text(encoding="utf-8", errors="replace")
    page = re.sub(r"<style data-studio-brand>.*?</style>", "", page, flags=re.DOTALL)
    page = first_in_head(page, block)
    index.write_text(page, encoding="utf-8")
    logo = brand.get("logo")
    if logo and Path(logo["path"]).is_file():
        suffix = Path(logo["path"]).suffix.lower() if Path(logo["path"]).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".svg") else ".png"
        target = project / "assets" / ("brand-logo" + suffix)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(logo["path"], target)


def logo_name(brand):
    """The logo's name in a render's assets (brand-logo.png), or ""."""
    logo = (brand or {}).get("logo")
    if not logo:
        return ""
    suffix = Path(logo["path"]).suffix.lower()
    return "brand-logo" + (suffix if suffix in (".png", ".jpg", ".jpeg", ".webp", ".svg") else ".png")


def brief(brand):
    """The brand in words for the page writer, given with every brief of the module's films ("" for none)."""
    if not brand:
        return ""
    parts = []
    if brand["colours"]:
        parts.append("colours {} (CSS var(--brand-1) ... in that order, the main one first)".format(", ".join(brand["colours"])))
    if brand.get("ground"):
        parts.append("ground {} (var(--brand-ground))".format(brand["ground"]))
    if brand.get("text"):
        parts.append("text {} (var(--brand-text))".format(brand["text"]))
    if brand["fonts"]:
        parts.append("fonts {} (by family name: they are here)".format(", ".join('"{}"'.format(f) for f in brand["fonts"])))
    if brand.get("logo"):
        parts.append("the logo is assets/{} (put in at the render; never redraw it)".format(logo_name(brand)))
    if brand["rules"]:
        parts.append("rules: " + "; ".join(brand["rules"]))
    return "The module's brand (from NeuralCore; use it unless the brief says otherwise): " + "; ".join(parts) + "."


FONT_VARS = re.compile(r"font", re.IGNORECASE)
GROUND_VARS = re.compile(r"background|\bbg\b|^bg|ground|backdrop", re.IGNORECASE)
TEXT_VARS = re.compile(r"text|foreground|\bfg\b|ink|label", re.IGNORECASE)


def item_values(item, brand, given=None):
    """A library item's colour and font variables the agent left out, filled from the module's brand: a background's
    from its ground, a text's from its text colour, the others from its colours in order; a font variable from its
    first font. The agent's own values always win. Returns {variable: value}."""
    if not brand:
        return {}
    given = given or {}
    out, colours = {}, list(brand.get("colours") or [])
    for var in item.get("variables") or []:
        key, kind = str(var.get("id") or ""), var.get("type", "string")
        if not key or key in given:
            continue
        if kind == "color":
            if GROUND_VARS.search(key) and brand.get("ground"):
                out[key] = brand["ground"]
            elif TEXT_VARS.search(key) and brand.get("text"):
                out[key] = brand["text"]
            elif colours:
                out[key] = colours.pop(0)
        elif kind == "string" and FONT_VARS.search(key) and brand.get("fonts"):
            out[key] = brand["fonts"][0]
    return out


def shown(brand):
    """The brand as the agent is shown it (no paths)."""
    if not brand:
        return {"brand": None}
    return {"colours": brand["colours"], "ground": brand.get("ground") or "", "text": brand.get("text") or "",
            "fonts": brand["fonts"], "rules": brand["rules"], "logo": brand["logo"]["asset"] if brand.get("logo") else None,
            "own_font_files": [f["family"] for f in brand.get("font_files") or []]}
