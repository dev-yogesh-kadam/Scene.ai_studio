"""A film made as a page or a motion project (edit/html), separated for Premiere (premiere.py, Task 10): its shots,
a clean film without its text and graphics, the text and graphics alone (see-through), and each sound on its own.

1. The film's parts are read from the page itself: a copy is staged as its render was (motion._stage, or a page's own
   files) and HyperFrames' `timeline --json` lists every clip with its kind, times, source, trim, speed and volume.
   HyperFrames reads one level of nesting; what is deeper is said in the notes.
2. Two more renders are made from copies, never from the project's own folder: the clean film (its text and graphics
   hidden with data-hidden) and the text and graphics (its videos and sounds taken out, its backgrounds see-through),
   as ProRes 4444 with alpha (--format mov), which Premiere reads.
3. The two put back together are compared with the finished film (SSIM, at the middle of every title and transition and
   once a second). A stretch under PASS is given the finished film on V2 and loses its graphics there, named in the
   notes: layers never silently look different. A film older than its saved copy whose page was changed since (most of
   it fails) is exported as one clip, said so.
4. The sequence runs at the film's own rate, with the film's own number of frames.

A finished set of layers is kept (`cache`) and reused when the same film is exported again."""

import asyncio
import csv
import hashlib
import html
import io
import json
import os
import re
import shutil
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from . import film, media, motion, premiere
from .premiere import ExportError, Names, media_name, part

PASS = 0.97            # SSIM (luma and colour, at 360 px wide) a moment must reach to be given as layers: see docs/motion.md
SAMPLE_WIDTH = 360
TEXT_KINDS = ("graphics", "captions")
JOINED = premiere.JOINS
KEPT_SETS = 2          # finished layer sets kept per person, to export again without rendering again
STEPS = 6
ATTRS_GONE = re.compile(r"""\s(?:src|muted|autoplay|loop|controls|playsinline|preload|poster)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?""",
                        re.IGNORECASE)


class Mismatch(Exception):
    """The layers don't match the finished film (an older film whose page was changed since)."""


def rendered_dir(folder, item_id):
    """Where the version of a project that made a finished video is kept: beside the owner's videos (outputs), for the
    owner only, deleted with the video (api/library.py) and backed up with the outputs."""
    return Path(folder) / ".rendered" / str(int(item_id))


def keep_rendered(folder, item_id, project_dir):
    """Keep a copy of a project's text files (the version just rendered) for item `item_id`."""
    return _copy_texts(project_dir, rendered_dir(folder, item_id))


def forget_rendered(folder, item_id):
    shutil.rmtree(rendered_dir(folder, item_id), ignore_errors=True)


def snapshot(project_dir, work):
    """A copy of a project's text files taken as its render starts (`work`), kept for the film once it is filed
    (keep_snapshot): the version that made the film, even when the project is changed while it renders."""
    return _copy_texts(project_dir, work)


def _copy_texts(source, target):
    source, target = Path(source), Path(target)
    if not source.is_dir():
        return None
    shutil.rmtree(target, ignore_errors=True)
    for path in source.rglob("*"):
        rel = path.relative_to(source)
        if (path.is_file() and not path.is_symlink() and path.suffix.lower() in motion.TEXT_FILES
                and rel.parts[0] not in (".hyperframes", "renders", "lib")):
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / rel)
    return target


def keep_snapshot(folder, item_id, taken):
    """The copy taken at the start of a render, kept beside the film it made (owner only, deleted with it)."""
    target = rendered_dir(folder, item_id)
    shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(taken, target)
    return target


KEPT_DAYS = 7   # a finished set of layers is kept at most this long for exporting again


def prune(cache):
    """A person's finished layer sets: the newest KEPT_SETS, none older than KEPT_DAYS."""
    import time
    sets = sorted((p for p in Path(cache).iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    for i, old in enumerate(sets):
        if i >= KEPT_SETS or time.time() - old.stat().st_mtime > KEPT_DAYS * 86400:
            shutil.rmtree(old, ignore_errors=True)


def forget_layers(cache_root, owner, item_id=None):
    """The finished layer sets of an item (deleted with it), or all of a person's (their account deleted)."""
    folder = Path(cache_root) / str(int(owner))
    if not folder.is_dir():
        return
    if item_id is None:
        shutil.rmtree(folder, ignore_errors=True)
        return
    for kept in folder.glob("{}-*".format(int(item_id))):
        shutil.rmtree(kept, ignore_errors=True)


# ---------------------------------------------------------------- the page

def _link(source, target):
    """A hard link where the disk allows it (the window's look at a film copies no media), else a copy."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy(source, target)


async def stage(base, lookup, tmp, owner_folder, link=False):
    """A renderable copy of the film's page in `tmp`/film. Returns (project, files {name: row}, prefix of media in
    the page, older: the saved version was not there (today's project folder was used), source folder or None).
    link: its media hard-linked, not copied (for a look at it, never for a render that may change them)."""
    settings = base["settings"]
    place = _link if link else shutil.copy
    files = {}
    for m in settings.get("media") or []:
        files[m["name"]] = await lookup(m["item"])
    project = Path(tmp) / "film"
    older, source = False, None
    if settings.get("project_dir"):
        source, older = source_of(base, owner_folder)
        if not (source / "index.html").is_file():
            raise ExportError("The motion project this film was made from is no longer there, so its layers can't be "
                              "made. Choose Quick, one clip.")
        await asyncio.to_thread(shutil.copytree, source, project, ignore=shutil.ignore_patterns(".hyperframes", "renders"))
        await asyncio.to_thread(motion._stage, project, {n: r["path"] for n, r in files.items()}, place)
        try:
            await asyncio.to_thread(motion.check_project, project)
        except motion.MotionError as problem:
            raise ExportError("The film's project can't be read now: {}".format(problem))
        for page in project.rglob("*.html"):
            if page.relative_to(project).parts[0] != "lib":
                page.write_text(motion.sealed(page.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        prefix = "assets/"
    else:
        project.mkdir(parents=True)
        page = settings["html"]
        # As render_page staged it, and more: its GSAP (and any library) links pointed at the copies here, with the
        # Devanagari fonts its words need (motion.localise: the page as kept may name GSAP on its CDN, which HyperFrames
        # would download), then the policy first in its head.
        (project / "index.html").write_text(page, encoding="utf-8")
        motion.localise(project)
        (project / "index.html").write_text(motion.sealed((project / "index.html").read_text(encoding="utf-8")), encoding="utf-8")
        for name in motion.gsap_files():
            if re.search(r"[\"'/]" + re.escape(name) + r"[\"']", page):
                shutil.copy(motion.GSAP_DIST / name, project / name)
        for name, row in files.items():
            place(row["path"], project / name)
        prefix = ""
    (project / "meta.json").write_text(json.dumps({"id": "motion", "name": "Film"}), encoding="utf-8")
    (project / "variables.json").write_text("{}", encoding="utf-8")
    if not (project / "gsap.min.js").is_file() and (motion.GSAP_DIST / "gsap.min.js").is_file():
        shutil.copy(motion.GSAP_DIST / "gsap.min.js", project / "gsap.min.js")
    if motion.FONT.is_file():
        shutil.copy(motion.FONT, project / "Archivo.woff2")
    return project, files, prefix, older, source


async def timeline(project, tmp, node=""):
    """Every clip of the page, as HyperFrames reads it: [{kind, trackKind, id, absStart, absEnd, src, mediaStart,
    playbackRate, volume, file, children, parentRow, hostRow, nested, host, sourceFile, ...}], each with its track
    ("group") and its place in it ("_index": what children and parentRow name), and what the page says of it
    (classify)."""
    async with _reading:   # one HyperFrames at a time for the window's look at a film (it starts its own browser)
        said = await motion._run([motion.node_path(node), str(motion.CLI), "timeline", str(project), "--json"], project.parent,
                                 check=False, timeout=motion.CHECK_TIMEOUT, scratch=tmp)
    try:
        found = json.loads(said[said.index("{"):said.rindex("}") + 1])
        tracks = found["timeline"]["tracks"]
    except (ValueError, KeyError, TypeError):
        raise ExportError("HyperFrames could not read the film's parts.")
    rows = [dict(row, group=track.get("kind"), _index=i) for track in tracks for i, row in enumerate(track.get("rows") or [])]
    classify(project, rows)
    return rows


_reading = asyncio.Semaphore(1)


def is_container(row):
    """A scene: it holds other clips (HyperFrames' children) or hosts a sub-composition (data-composition-src)."""
    return bool(row.get("children")) or bool(row.get("sourceFile"))


def is_text(row):
    """A title or a graphic of its own: a timed element HyperFrames puts on a graphics or captions track that is not a
    scene, not a picture and holds no picture or clip inside it (HyperFrames 0.9.22 calls every timed element but
    <video> and <audio> "graphics", scenes and pictures too)."""
    return ((row.get("trackKind") or row.get("group")) in TEXT_KINDS and row.get("kind") not in ("video", "audio", "img")
            and not is_container(row) and not row.get("_has_media"))


def is_picture(row):
    """An <img> that acts as a shot: full frame by its CSS, or marked data-track-kind="video"."""
    return row.get("kind") == "img" and bool(row.get("_picture"))


def is_graphic(row):
    """What goes on the text and graphics layer: titles and graphics, and pictures that aren't shots (a logo)."""
    return is_text(row) or (row.get("kind") == "img" and not row.get("_picture"))


def is_title(row):
    return is_text(row) and bool(row.get("_words"))


def is_shot(row):
    return row.get("kind") == "video" and bool(row.get("src"))


def is_sound(row):
    return row.get("kind") == "audio" and bool(row.get("src"))


def _element(text, element_id):
    """The opening tag of the element with this id, as a regex match, or None."""
    return re.search(r"<([a-zA-Z][\w-]*)\b[^>]*\bid\s*=\s*[\"']" + re.escape(element_id) + r"[\"'][^>]*>", text)


def _attribute(tag, name):
    """An attribute of an opening tag: its value, "" when it is there without one (muted), None when it isn't."""
    found = re.search(r"\s" + re.escape(name) + r"""(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?(?=[\s/>])""", tag,
                      re.IGNORECASE)
    return next((g for g in found.groups() if g is not None), "") if found else None


FULL = re.compile(r"inset\s*:\s*0|width\s*:\s*100%[^}]*height\s*:\s*100%|height\s*:\s*100%[^}]*width\s*:\s*100%", re.IGNORECASE)


def _full_frame(text, tag):
    """Whether an element covers the frame, by its own style or a CSS rule for its id or one of its classes."""
    style = _attribute(tag, "style") or ""
    if FULL.search(style):
        return True
    names = ["#" + (_attribute(tag, "id") or "")] + ["." + c for c in (_attribute(tag, "class") or "").split()]
    for name in names:
        if len(name) < 2:
            continue
        for rule in re.finditer(r"(?:^|[},\s])" + re.escape(name) + r"\b[^{]*\{([^}]*)\}", text):
            if FULL.search(rule.group(1)):
                return True
    return False


class _Inside(HTMLParser):
    """Whether the element with `element_id` holds a picture or a clip, and its words."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, element_id):
        super().__init__(convert_charrefs=True)
        self.want, self.depth, self.media, self.words = element_id, 0, False, []

    def handle_starttag(self, tag, attrs):
        if self.depth:
            if tag in ("img", "video", "picture", "canvas", "iframe"):
                self.media = True
            if tag == "br":
                self.words.append("\n")
            if tag not in self.VOID:
                self.depth += 1
        elif dict(attrs).get("id") == self.want and tag not in self.VOID:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.words.append(data)


def classify(project, rows):
    """What the page says of each clip: a picture or a logo (_picture), a title's words (_words), whether a leaf holds a
    picture or a clip (_has_media), and for a clip and a sound whether it is heard (_heard) and its fades."""
    texts = {}
    for row in rows:
        file = project / (row.get("file") or "index.html")
        if not row.get("elementId"):
            continue
        if file not in texts:
            texts[file] = file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""
        text = texts[file]
        found = _element(text, row["elementId"])
        tag = found.group(0) if found else ""
        if row.get("kind") == "img":
            row["_picture"] = (_attribute(tag, "data-track-kind") or "").lower() == "video" or _full_frame(text, tag)
        elif row.get("kind") == "video":
            muted = _attribute(tag, "muted") is not None
            row["_heard"] = (_attribute(tag, "data-has-audio") or "").lower() == "true" and not muted
        elif row.get("kind") == "audio":
            row["_heard"] = True
        else:
            inside = _Inside(row["elementId"])
            try:
                inside.feed(text)
            except Exception:
                pass
            row["_has_media"] = inside.media
            row["_words"] = re.sub(r"[ \t\r\f\v]+", " ", "".join(inside.words)).strip()
        for key, name in (("_fade_in", "data-fade-in"), ("_fade_out", "data-fade-out")):
            try:
                row[key] = max(0.0, float(_attribute(tag, name) or 0))
            except ValueError:
                row[key] = 0.0


def _mark(project, rows, attribute):
    """Put `attribute` on the elements of these rows, in the files they are in."""
    for row in rows:
        file = project / (row.get("file") or "index.html")
        if not row.get("elementId") or not file.is_file():
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        found = _element(text, row["elementId"])
        if found:
            at = found.start() + 1 + len(found.group(1))
            text = text[:at] + " " + attribute + text[at:]
            file.write_text(text, encoding="utf-8")


SEE_THROUGH = ("<style>html,body{background:transparent!important}"
               "[data-composition-id]{background:transparent!important}__SCENES__</style>")


def _without_pictures(project, rows):
    """The text and graphics alone: every <video> becomes an empty element with the same id and times (a script that
    moves it still finds it; a hidden video would hold the render up waiting for it), every sound goes, the pictures
    that act as shots go, and the page's own background and its scenes' backgrounds are see-through (a scene's ground
    is behind its shots, so it is the clean film's)."""
    pictures = [r["elementId"] for r in rows if is_picture(r) and r.get("elementId")]
    scenes = "".join("#{}{{background:transparent!important}}".format(r["elementId"]) for r in rows
                     if is_container(r) and r.get("elementId") and re.fullmatch(r"[\w-]+", r["elementId"]))
    for page in project.rglob("*.html"):
        if page.relative_to(project).parts[0] == "lib":
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"<video\b([^>]*)>(.*?)</video\s*>", lambda m: "<div" + ATTRS_GONE.sub("", m.group(1)) + "></div>",
                      text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<video\b([^>]*?)/>", lambda m: "<div" + ATTRS_GONE.sub("", m.group(1)) + "></div>", text, flags=re.IGNORECASE)
        text = re.sub(r"<audio\b[^>]*>.*?</audio\s*>|<audio\b[^>]*/>", "", text, flags=re.IGNORECASE | re.DOTALL)
        for element_id in pictures:
            text = re.sub(r"<img\b([^>]*\bid\s*=\s*[\"']" + re.escape(element_id) + r"[\"'][^>]*)>",
                          lambda m: "<div" + ATTRS_GONE.sub("", m.group(1)).rstrip("/") + "></div>", text, flags=re.IGNORECASE)
        if page.name == "index.html" and page.parent == project:
            style = SEE_THROUGH.replace("__SCENES__", scenes)
            text = re.sub(r"(</head\s*>)", lambda m: style + m.group(1), text, count=1, flags=re.IGNORECASE) if re.search(
                r"</head\s*>", text, re.IGNORECASE) else style + text
        page.write_text(text, encoding="utf-8")


async def _render(project, out, fps, fmt, node, tmp):
    async with motion._one_at_a_time:
        await motion._run([motion.node_path(node), str(motion.CLI), "render", str(project), "--output", str(out), "--fps", str(fps),
                           *(["--format", fmt] if fmt != "mp4" else []), "--quiet"],
                          project.parent, timeout=motion.PROJECT_TIMEOUT, scratch=tmp)
    if not out.is_file() or not out.stat().st_size:
        raise ExportError("HyperFrames made no {} layer.".format("text and graphics" if fmt == "mov" else "clean"))


async def compare(finished, clean, graphics, tmp):
    """SSIM of the two layers put back together against the finished film, frame by frame: [value per frame]."""
    stats = Path(tmp) / "ssim.txt"
    graph = ("[0:v]scale={w}:-2,setsar=1,format=yuv420p[a];[1:v][2:v]overlay=format=auto,scale={w}:-2,setsar=1,format=yuv420p[b];"
             "[b][a]ssim=stats_file=ssim.txt").format(w=SAMPLE_WIDTH)
    process = await asyncio.create_subprocess_exec(media.ffmpeg_path(), "-loglevel", "error", "-i", str(finished), "-i", str(clean),
                                                   "-i", str(graphics), "-filter_complex", graph, "-an", "-f", "null", "-",
                                                   cwd=str(tmp), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, said = await process.communicate()
    except asyncio.CancelledError:
        process.kill()
        raise
    if process.returncode or not stats.is_file():
        raise ExportError("The layers could not be compared with the finished film: " + said.decode("utf-8", "replace")[-200:])
    return [float(m.group(1)) for m in re.finditer(r"All:([\d.]+)", stats.read_text())]


def samples(rows, seconds):
    """The moments the check looks at: the middle of every title, every cut between two shots, and one a second."""
    found = {float(t) for t in range(int(seconds) + 1) if t < seconds}
    for row in rows:
        if is_graphic(row):
            found.add((row["absStart"] + row["absEnd"]) / 2)
    shots = sorted((r for r in rows if is_shot(r)), key=lambda r: r["absStart"])
    for a, b in zip(shots, shots[1:]):
        found.add(min(a["absEnd"], b["absStart"]) if b["absStart"] < a["absEnd"] else b["absStart"])
    return sorted(t for t in found if 0 <= t < seconds)


def failing(rows, values, fps, seconds):
    """The stretches where the layers don't give the finished film: [(start, end)] in seconds, merged."""
    spans = []
    for t in samples(rows, seconds):
        n = min(len(values) - 1, max(0, round(t * fps)))
        if values and values[n] >= PASS:
            continue
        lo, hi = max(0.0, t - 0.5), min(seconds, t + 0.5)
        for row in rows:
            if is_graphic(row) and row["absStart"] <= t < row["absEnd"]:
                lo, hi = min(lo, row["absStart"]), max(hi, row["absEnd"])
        spans.append([lo, hi])
    merged = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


def minus(spans, cuts):
    """Spans [(a, b)] with the stretches `cuts` taken out of them."""
    left = []
    for a, b in spans:
        pieces = [(a, b)]
        for lo, hi in cuts:
            pieces = [p for x, y in pieces for p in ((x, min(y, lo)), (max(x, hi), y)) if p[1] - p[0] > 1e-6]
        left.extend(pieces)
    return left


def merged_spans(rows):
    """The times of the text and graphics, two that overlap in time kept as one."""
    spans = []
    for row in sorted((r for r in rows if is_graphic(r)), key=lambda r: r["absStart"]):
        if spans and row["absStart"] < spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], row["absEnd"])
        else:
            spans.append([row["absStart"], row["absEnd"]])
    return [(a, b) for a, b in spans]


# ---------------------------------------------------------------- titles: words, font, size, colour

class _Words(HTMLParser):
    """The words inside the element with `element_id` (its text, never its markup)."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, element_id):
        super().__init__(convert_charrefs=True)
        self.want, self.depth, self.words = element_id, 0, []

    def handle_starttag(self, tag, attrs):
        if self.depth:
            if tag == "br":
                self.words.append("\n")
            if tag not in self.VOID:
                self.depth += 1
        elif dict(attrs).get("id") == self.want and tag not in self.VOID:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.words.append(data)


def words_of(text, element_id):
    reader = _Words(element_id)
    try:
        reader.feed(text)
    except Exception:
        return ""
    return re.sub(r"[ \t\r\f\v]+", " ", "".join(reader.words)).strip()


def look_of(text, element_id):
    """Font, size and colour of an element: from its own style, else from a CSS rule for its id."""
    found = {}
    tag = _element(text, element_id)
    style = re.search(r"""\bstyle\s*=\s*["']([^"']*)["']""", tag.group(0)) if tag else None
    rules = [m.group(1) for m in re.finditer(r"#" + re.escape(element_id) + r"\s*\{([^}]*)\}", text)]
    for block in rules + ([style.group(1)] if style else []):
        for key, value in re.findall(r"(font-family|font-size|color|font)\s*:\s*([^;]+)", block, re.IGNORECASE):
            key = key.lower()
            if key == "font":
                size = re.search(r"\b(\d+(?:\.\d+)?(?:px|pt|rem|em|vw|vh))", value)
                if size:
                    found["size"] = size.group(1)
                family = value.split(size.group(1))[-1].strip() if size else ""
                if "/" in family:
                    family = family.split(" ", 1)[-1]
                if family:
                    found["font"] = family.strip(" '\"")
            elif key == "font-family":
                found["font"] = value.strip().strip("'\"")
            elif key == "font-size":
                found["size"] = value.strip()
            else:
                found["colour"] = value.strip()
    return found


def titles(project, rows):
    """[(start, end, words, look)] of every text row that has words, in time order."""
    found = []
    for row in sorted((r for r in rows if is_title(r) and r.get("elementId")), key=lambda r: r["absStart"]):
        file = project / (row.get("file") or "index.html")
        if not file.is_file():
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        words = words_of(text, row["elementId"])
        if words:
            found.append((row["absStart"], row["absEnd"], words, look_of(text, row["elementId"])))
    return found


def _cell(value):
    """A cell a spreadsheet would run as a formula (= + - @ first) written as plain text instead (as admin._cell)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def titles_csv(found):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["start", "end", "words", "font", "size", "colour"])
    for start, end, words, look in found:
        writer.writerow([premiere.timestamp(start), premiere.timestamp(end), _cell(words), _cell(look.get("font", "")),
                         _cell(look.get("size", "")), _cell(look.get("colour", ""))])
    return out.getvalue()


# ---------------------------------------------------------------- what comes out

def sound_kind(row, files):
    """voice, music or effect: an effect is one of HyperFrames' sound effects; a voice says so in its name."""
    src = str(row.get("src") or "")
    if "sfx/" in src:
        return "effect"
    named = files.get(Path(src).name)
    words = (named["name"] if named else "") + " " + src + " " + str(row.get("id") or "")
    if re.search(r"voice|narrat|\bvo\b|speech|dialog", words, re.IGNORECASE):
        return "voice"
    if re.search(r"sfx|effect|whoosh|swoosh|\bhit\b|\bpop\b|riser|click|impact", words, re.IGNORECASE):
        return "effect"
    return "music"


def summary(rows, files):
    """What will come out, in words: "6 shots, 9 titles, music, 3 sound effects"."""
    shots = [r for r in rows if is_shot(r)]
    texts = [r for r in rows if is_title(r)]
    sounds = [sound_kind(r, files) for r in rows if is_sound(r)]
    parts = []
    if shots:
        parts.append("{} shot{}".format(len(shots), "" if len(shots) == 1 else "s"))
    if texts:
        parts.append("{} title{}".format(len(texts), "" if len(texts) == 1 else "s"))
    voices = sounds.count("voice")
    if voices:
        parts.append("a voice" if voices == 1 else "{} voices".format(voices))
    if "music" in sounds:
        parts.append("music")
    effects = sounds.count("effect")
    if effects:
        parts.append("{} sound effect{}".format(effects, "" if effects == 1 else "s"))
    return ", ".join(parts) or "one picture layer"


def _source_of(row, files, prefix):
    src = str(row.get("src") or "")
    name = src[len(prefix):] if prefix and src.startswith(prefix) else src
    return files.get(name) or files.get(Path(src).name)


async def plan(target, lookup, owner_folder=None, node=""):
    """What a layered export of this film will hold, before it is made: {"summary", "shots", "titles", "sounds",
    "layers": bool, "notes"}. Read once for a film as it is (kept by its fingerprint); its media are linked, not
    copied, for the look."""
    base = target
    for _ in range(12):
        if base["workflow"] not in premiere.LAYERED:
            break
        base = await lookup(base["settings"]["video"])
    if base["workflow"] in premiere.JOINS:
        clips = base["settings"].get("clips") or []
        count = len(clips)
        return {"layers": True, "summary": "{} shot{}".format(count, "" if count == 1 else "s"), "notes": []}
    if base["workflow"] == "edit/motion":
        return await plain_plan(base, lookup)
    if not separable(base):
        return {"layers": False, "summary": "one clip", "notes": ["This is one flat video. Studio has no separate parts for it."]}
    files = {m["name"]: await lookup(m["item"]) for m in base["settings"].get("media") or []}
    source, older = source_of(base, owner_folder)
    key = fingerprint(base, files, source)
    if key in _plans:
        return _plans[key]
    with tempfile.TemporaryDirectory(prefix="scene-plan-") as tmp:
        project, files, prefix, older, _ = await stage(base, lookup, tmp, owner_folder, link=True)
        rows = await timeline(project, tmp, node)
        notes = await _honest(rows, files, prefix, project)
    if older:
        notes.append("This film was made before Studio kept the version it was made from: today's project is used, and "
                     "checked against the film.")
    found = {"layers": True, "summary": summary(rows, files), "shots": sum(map(is_shot, rows)),
             "titles": sum(map(is_title, rows)), "sounds": sum(map(is_sound, rows)), "notes": notes}
    _plans[key] = found
    while len(_plans) > 64:
        _plans.pop(next(iter(_plans)))
    return found


_plans = {}


def separable(base):
    """A film made as a page or a motion project, rendered as a video (not stills, a GIF or a see-through WebM)."""
    settings = base["settings"]
    return (base["workflow"] == "edit/html" and settings.get("format", "mp4") == "mp4" and not settings.get("frames")
            and (settings.get("html") or settings.get("project_dir")))


def source_of(base, owner_folder):
    """(the folder of the version a project film was made from, older: it is today's project, not the kept one)."""
    settings = base["settings"]
    if not settings.get("project_dir"):
        return None, False
    kept = rendered_dir(owner_folder, base["id"]) if owner_folder else None
    if kept and (kept / "index.html").is_file():
        return kept, False
    return Path(settings["project_dir"]), True


MIX_NOTE = ("The film's sound has a mix of its own (music that dips under the voice, or effects such as EQ, a compressor "
            "or reverb): the final mix on A1 has it, but the separate voice, music and effect tracks are as recorded, without "
            "it. Use A1, or redo the dips and effects in Premiere.")
MIX = re.compile(r"<(?:audio|video)\b[^>]*\bdata-(?:automation|fx-chain|fx-carve|duck-under)\s*=", re.IGNORECASE)


def has_mix(project):
    """Whether a film's page mixes its sound in its own attributes (Part 3): lanes, effects, a carve or a duck."""
    for page in Path(project).rglob("*.html") if project else []:
        if page.relative_to(project).parts[0] != "lib" and MIX.search(page.read_text(encoding="utf-8", errors="replace")):
            return True
    return False


# Video looks (Task 21 Part 4) that Premiere can't be given as separate parts: they stay in the clean film, said so.
GRADE_NOTE = ("The film's grade or effect (HyperFrames' colour grading) is in the clean film on V2 and in the finished film; the "
              "original shots on V1 are as they were filmed. Use V2, or grade V1 again in Premiere.")
RATE_NOTE = ("{}: its speed ramp is in the clean film on V2; on V1 it plays at its own speed. Use V2, or redo the ramp "
             "with Time Remapping in Premiere.")
BEHIND_NOTE = ("\"{}\" sits behind the person (a cutout over it): it stays in the clean film on V2 and is not on V3, as "
               "Premiere can't put a title between two parts of one shot.")
CUTOUT_NOTE = "{}: a cutout of the person over the shot; it is in the clean film on V2, not on V1."
LOOKS_IN_PAGE = re.compile(r"data-color-grading\s*=|<hf-color-group\b", re.IGNORECASE)
RAMP = re.compile(r"""data-automation\s*=\s*(?:"[^"]*(?:&quot;|")target(?:&quot;|")\s*:\s*(?:&quot;|")rate|'[^']*"target"\s*:\s*"rate)""",
                  re.IGNORECASE)


def _page_texts(project):
    for page in Path(project).rglob("*.html") if project else []:
        if page.relative_to(project).parts[0] != "lib":
            yield page.read_text(encoding="utf-8", errors="replace")


def is_cutout_row(row, files, prefix):
    """A video of the page that is a person cut out (the film tool's cutout op): see-through, over another shot."""
    source = _source_of(row, files, prefix) if is_shot(row) else None
    return bool(source) and source.get("workflow") == "edit/cutout"


def behind_titles(rows, files, prefix):
    """The titles and graphics a cutout of a person covers (they overlap it in time): they sit between two parts of one
    shot, so they stay in the clean film and off V3."""
    cutouts = [r for r in rows if is_cutout_row(r, files, prefix)]
    return [r for r in rows if is_graphic(r) and any(r["absStart"] < c["absEnd"] and c["absStart"] < r["absEnd"] for c in cutouts)]


def _ramped(project, row):
    """Whether a shot of the page has a speed ramp (a rate lane) on its element."""
    for text in _page_texts(project):
        found = _element(text, row["elementId"]) if row.get("elementId") else None
        if found and RAMP.search(found.group(0)):
            return True
    return False


async def _honest(rows, files, prefix, project=None):
    notes = []
    if project is not None and any(is_sound(r) for r in rows) and has_mix(project):
        notes.append(MIX_NOTE)
    if project is not None and any(LOOKS_IN_PAGE.search(text) for text in _page_texts(project)):
        notes.append(GRADE_NOTE)
    for row in rows:
        if is_shot(row) and project is not None and _ramped(project, row):
            notes.append(RATE_NOTE.format(media_name(str(row.get("src") or "a clip"))))
        if is_cutout_row(row, files, prefix):
            notes.append(CUTOUT_NOTE.format(media_name(str(row.get("src") or "a clip"))))
    for row in behind_titles(rows, files, prefix):
        notes.append(BEHIND_NOTE.format((row.get("_words") or row.get("elementId") or "a title")[:60]))
    if any(is_graphic(r) for r in rows):
        notes.append("Text on V3 is a see-through video. To change words, use Titles.srt, or ask the agent to change the film "
                     "and export again.")
    for row in rows:
        if not (is_shot(row) and row.get("_heard")):
            continue
        source = _source_of(row, files, prefix)
        if not source or source["workflow"].startswith(("upload/", "edit/")):
            continue
        has = source["context"].get("audio")
        if not isinstance(has, bool):
            has = (await media.probe(source["path"]))["audio"]
        if has:
            notes.append("{}: this shot's voice and music were generated as one sound, so they can't be separated here."
                         .format(source["name"]))
    if any(r.get("sourceFile") and r.get("nested") and not r.get("children") for r in rows):
        notes.append("Some scenes are nested more than one level deep: what is inside them stays in the clean film.")
    return notes


def fingerprint(base, files, source):
    """The film's layers depend on its page, its media and the version of HyperFrames: one key for all of them."""
    digest = hashlib.sha256()
    digest.update(json.dumps(base["settings"], sort_keys=True, default=str).encode())
    digest.update(str(base["id"]).encode())
    for name, row in sorted(files.items()):
        stat = row["path"].stat()
        digest.update(f"{name}:{row['id']}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    if source:
        for path in sorted(Path(source).rglob("*")):
            if path.is_file():
                stat = path.stat()
                digest.update(f"{path.relative_to(source)}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    try:
        digest.update((motion.CLI.parent.parent / "package.json").read_bytes())
    except OSError:
        pass
    return digest.hexdigest()[:24]


async def export(directory, target, lookup, say, owner_folder=None, node="", cache=None):
    """The layered export, written to `directory`/Premiere.zip. Returns what premiere.build returns."""
    names = Names()
    say(1, STEPS, "Reading the film's parts")
    base, cues, extras, comps = target, [], [], []
    while base["workflow"] in premiere.LAYERED:
        settings = base["settings"]
        if base["workflow"] == "edit/subtitles":
            cues = [c[:3] for c in (base["context"].get("cue_list") or film.subtitle_cues(settings["lines"], settings["narrator"]))]
        elif base["workflow"] == "edit/composite":
            comps.append(settings)
        else:
            extras.append(settings["audio"])
        base = await lookup(settings["video"])
    settings = base["settings"]
    fps = int(settings.get("fps") or 30)
    measured = await media.frame_rate(base["path"])
    if abs(measured - fps) > 0.05:
        fps = next((r for r in premiere.RATES if abs(measured - r) < 0.05), fps)
    info = await media.probe(base["path"])
    w, h = info["width"], info["height"]
    total = await film.frames_of(base["path"])
    seconds = total / fps
    with tempfile.TemporaryDirectory(dir=directory, prefix="layers-") as tmp:
        project, files, prefix, older, source = await stage(base, lookup, tmp, owner_folder)
        key = fingerprint(base, files, source)
        kept = Path(cache) / "{}-{}".format(int(target["id"]), key) if cache else None   # by item: deleted with it
        if kept and (kept / "done.json").is_file():   # the same film exported before: its layers again
            rows = json.loads((kept / "timeline.json").read_text(encoding="utf-8"))
            os.utime(kept)   # used: kept the longest
            clean_file, graphics_file = kept / "clean.mp4", kept / "graphics.mov"
            values = json.loads((kept / "ssim.json").read_text())
            say(4, STEPS, "Using the layers made last time")
        else:
            rows = await timeline(project, tmp, node)
            behind = behind_titles(rows, files, prefix)   # a title a cutout of a person covers stays in the clean film
            texts = [r for r in rows if is_graphic(r) and r not in behind]
            work = Path(tmp) / "layers"
            work.mkdir()
            clean_dir, graphics_dir = Path(tmp) / "clean", Path(tmp) / "graphics"
            await asyncio.to_thread(shutil.copytree, project, clean_dir)
            await asyncio.to_thread(shutil.copytree, project, graphics_dir)
            _mark(clean_dir, texts, "data-hidden")
            _mark(graphics_dir, behind, "data-hidden")
            _without_pictures(graphics_dir, rows)
            clean_file, graphics_file = work / "clean.mp4", work / "graphics.mov"
            say(2, STEPS, "Rendering the clean film")
            await _render(clean_dir, clean_file, fps, "mp4", node, tmp)
            # ProRes 4444 is large (about half a byte a pixel a frame): room for it, and the ZIP, first
            need = int(w * h * total * 0.6) + 512 * 1024 ** 2
            if premiere.free_bytes(directory) < need:
                raise ExportError("There isn't enough free disk space for the see-through text layer ({:.1f} GB needed). "
                                  "Free some space or choose Quick, one clip.".format(need / 1024 ** 3))
            say(3, STEPS, "Rendering the text and graphics")
            await _render(graphics_dir, graphics_file, fps, "mov", node, tmp)
            say(4, STEPS, "Checking the layers against the film")
            values = await compare(base["path"], clean_file, graphics_file, tmp)
            if kept:
                shutil.rmtree(kept, ignore_errors=True)
                kept.mkdir(parents=True)
                shutil.move(str(clean_file), kept / "clean.mp4")
                shutil.move(str(graphics_file), kept / "graphics.mov")
                (kept / "timeline.json").write_text(json.dumps(rows), encoding="utf-8")
                (kept / "ssim.json").write_text(json.dumps(values))
                (kept / "done.json").write_text("{}")
                clean_file, graphics_file = kept / "clean.mp4", kept / "graphics.mov"
                prune(cache)
        bad = failing(rows, values, fps, seconds)
        checked = samples(rows, seconds)
        # An older film (no kept version) that doesn't match its project anywhere: the page was changed since. It is
        # exported as it was rendered, said so, rather than in layers that are partly of another page.
        if older and (bad or not values):
            raise Mismatch()
        return await _assemble(directory, target, base, lookup, say, names, project, rows, files, prefix, fps, w, h, total,
                               clean_file, graphics_file, bad, values, checked, cues, extras, comps, source, older)


async def _assemble(directory, target, base, lookup, say, names, project, rows, files, prefix, fps, w, h, total,
                    clean_file, graphics_file, bad, values, checked, cues, extras, comps, source, older):
    f = lambda seconds: max(0, min(total, round(seconds * fps)))
    assets, warnings = {}, await _honest(rows, files, prefix, project)
    say(5, STEPS, "Cutting the shots and the sounds")
    finished = names("Media/Finished film" + target["path"].suffix.lower())
    assets[finished] = target["path"]
    page_film = finished
    if base["id"] != target["id"]:   # subtitles, sound or an overlay on top: the page's own render under them
        page_film = names("Media/Film without the layers on top" + base["path"].suffix.lower())
        assets[page_film] = base["path"]
    clean = names("Media/Clean film.mp4")
    graphics = names("Media/Text and graphics.mov")
    assets[clean], assets[graphics] = clean_file, graphics_file
    clean_frames = await film.frames_of(clean_file)
    graphics_frames = await film.frames_of(graphics_file)
    if clean_frames < total:
        raise ExportError("The clean film came out shorter than the film ({} of {} frames).".format(clean_frames, total))
    base_frames = total

    # V1: the original shots, each at its time in the film
    shots, n = [], 0
    for row in sorted((r for r in rows if is_shot(r) and not is_cutout_row(r, files, prefix)), key=lambda r: r["absStart"]):
        source_row = _source_of(row, files, prefix)
        if not source_row:
            warnings.append("A video in the page ({}) is not from the library: it stays in the clean film.".format(row.get("src")))
            continue
        n += 1
        label = "Shot {:02} - {}".format(n, media_name(source_row["name"]))
        start, end = f(row["absStart"]), f(row["absEnd"])
        speed = float(row.get("playbackRate") or 1)
        offset = float(row.get("mediaStart") or 0)
        if source_row["workflow"] in JOINED and abs(speed - 1) < 1e-3 and source_row["context"].get("parts"):
            shots.extend(await _cut_parts(directory, source_row, lookup, names, assets, fps, start, end, offset, label, warnings))
            continue
        if source_row["workflow"] == "edit/ffmpeg":
            for i, given in enumerate(source_row["settings"].get("inputs") or [], 1):
                try:
                    original = await lookup(given["item"])
                except Exception:
                    continue
                assets[names(f"Media/originals/{label} - input {i}{original['path'].suffix.lower()}")] = original["path"]
            warnings.append(f"{label} was made by an ffmpeg command: its cut times aren't known, so its inputs are in "
                            "Media/originals.")
        path = source_row["path"]
        fits = (abs(speed - 1) < 1e-3 and path.suffix.lower() in (".mp4", ".mov")
                and abs(await media.frame_rate(path) - fps) < 0.01)
        if fits:
            file = names(f"Media/{label}{path.suffix.lower()}")
            assets[file] = path
            frames = await film.frames_of(path)
            first = f(offset)
        else:   # trimmed to what the film uses, at the film's rate and speed
            premiere.reserve(directory)
            file = names(f"Media/{label}.mp4")
            out = directory / Path(file).name
            await media._ffmpeg("-loglevel", "error", *(["-ss", f"{offset:.6f}"] if offset > 0 else []), "-i", path, "-an",
                                "-t", f"{(end - start) / fps * speed:.6f}", "-vf", f"setpts=PTS/{speed:.6f},fps={fps}",
                                "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", out)
            assets[file] = out
            frames, first = await film.frames_of(out), 0
            if abs(speed - 1) >= 1e-3:
                warnings.append(f"{label} plays at {speed:g}x in the film: Media holds it at that speed.")
        end = min(end, start + frames - first)
        if end > start and first < frames:
            shots.append(dict(part(label, file, frames, start, end, first)))

    # V2: the clean film; where the layers don't give the finished film, the finished film itself
    v2, at = [], 0
    for lo, hi in bad:
        a, b = f(lo), f(hi)
        if a > at:
            v2.append(part("Clean film", clean, clean_frames, at, a, at))
        if b > a:
            v2.append(part("Finished film (not separated here)", page_film, base_frames, a, b, a))
        at = max(at, b)
    if at < total:
        v2.append(part("Clean film", clean, clean_frames, at, total, at))
    for lo, hi in bad:
        warnings.append("{} to {}: the text and graphics here depend on the picture behind them (a blend, glass or a "
                        "shader), so this stretch is the finished film on V2 and has no separate graphics."
                        .format(premiere.timestamp(lo), premiere.timestamp(hi)))

    # V3: the text and graphics, a clip for each scene or title (two that overlap in time are one)
    v3 = []
    for a, b in minus(merged_spans(rows), bad):
        s, e = f(a), min(f(b), graphics_frames)
        if e > s:
            v3.append(dict(part("Text and graphics", graphics, graphics_frames, s, e, s), alpha=True))
    overlays = await premiere.overlay_parts(directory, comps, lookup, names, total, fps, w, h, assets, warnings)
    top = [part("Finished film", finished, total, 0, total)]
    video_tracks = [(True, shots), (True, v2)] + ([(True, v3)] if v3 else []) + [(True, [o]) for o in overlays] + [(False, top)]
    video_tracks = [t for t in video_tracks if t[1]]

    # A1 the final mix; then each voice, music and effect on its own, at its time, off
    tracks = []
    if (await media.probe(target["path"]))["audio"]:
        mix = names("Media/Final mix.wav")
        premiere.reserve(directory)
        out = directory / Path(mix).name
        await premiere.wav(target["path"], out, total / fps)
        assets[mix] = out
        tracks.append((True, [part("Final mix", mix, total, 0, total)]))
    order = {"voice": 0, "music": 1, "effect": 2}
    heard = []
    for row in rows:
        if is_sound(row):
            heard.append((order[sound_kind(row, files)], sound_kind(row, files), row))
        elif is_shot(row) and row.get("_heard"):
            heard.append((1, "shot", row))
    for _, kind, row in sorted(heard, key=lambda x: (x[0], x[2]["absStart"])):
        source_row = _source_of(row, files, prefix)
        src = str(row.get("src") or "")
        path = source_row["path"] if source_row else (project / src if (project / src).is_file() else None)
        if path is None or not (await media.probe(path))["audio"]:
            continue
        name = media_name(source_row["name"] if source_row else Path(src).stem)
        label = {"voice": "Voice", "music": "Music", "effect": "Effect", "shot": "Shot sound"}[kind]
        file = names(f"Media/{label} - {name}.wav")
        start, end = f(row["absStart"]), f(row["absEnd"])
        if end <= start:
            continue
        premiere.reserve(directory)
        out = directory / Path(file).name
        volume = row.get("volume")
        await premiere.wav(path, out, (end - start) / fps, start=float(row.get("mediaStart") or 0),
                           speed=float(row.get("playbackRate") or 1), volume=1.0 if volume is None else float(volume),
                           fade_in=float(row.get("_fade_in") or 0), fade_out=float(row.get("_fade_out") or 0))
        assets[file] = out
        tracks.append((False, [part(Path(file).stem, file, end - start, start, end, 0)]))
    for key in dict.fromkeys(extras):
        if key:
            row = await lookup(key)
            file = names(f"Media/Music - {media_name(row['name'])}.wav")
            out = directory / Path(file).name
            premiere.reserve(directory)
            await premiere.wav(row["path"], out, total / fps)
            assets[file] = out
            tracks.append((False, [part(Path(file).stem, file, total, 0, total)]))

    say(6, STEPS, "Writing the ZIP")
    found = titles(project, rows)
    caption_rows = [(r["absStart"], r["absEnd"], words_of((project / (r.get("file") or "index.html")).read_text(encoding="utf-8", errors="replace"),
                                                           r["elementId"]))
                    for r in rows if r.get("trackKind") == "captions" and r.get("elementId")]
    captions = list(cues) + [c for c in caption_rows if c[2]]
    xml = premiere.sequence_xml(target["name"], w, h, total, video_tracks, tracks, fps)
    every = [p for _, parts in video_tracks for p in parts] + [p for _, parts in tracks for p in parts]
    if not all(p["file"] in assets for p in every):
        raise ExportError("A media reference is missing.")
    if v2[0]["start"] or v2[-1]["end"] != total or any(a["end"] != b["start"] for a, b in zip(v2, v2[1:])):
        raise ExportError("The clean film has a gap.")
    _project_files(project, source, base, assets, names, directory)
    lowest = min((values[min(len(values) - 1, round(t * fps))] for t in checked), default=1.0) if values else 0.0
    report = {"name": target["name"], "fps": fps, "frames": total, "width": w, "height": h, "layers": True,
              "check": {"pass_mark": PASS, "lowest": round(lowest, 4), "moments": len(checked),
                        "not_separated": [[round(a, 3), round(b, 3)] for a, b in bad]},
              "tracks": {"video": [{"name": ("V{}".format(i + 1)), "on": on, "clips": parts} for i, (on, parts) in enumerate(video_tracks)],
                         "audio": [{"on": on, "clips": parts} for on, parts in tracks]},
              "titles": len(found), "captions": len(captions), "notes": warnings}
    if older:
        warnings.append("This film was made before Studio kept the version it was made from: today's project was used, and "
                        "it matched the film.")
    lines = [premiere.README, "", "THE TRACKS",
             "V1  Original shots, uncut, each at its time in the film (on, hidden behind V2)",
             "V2  Clean film: the pictures, movement and transitions, no text",
             "V3  Text and graphics, see-through: a clip for each scene or title",
             "Top Finished film, for comparison (off)",
             "A1  Final mix (on)",
             "A2+ Each voice, music and sound effect on its own, at its time (off)", "",
             "Titles.srt has the words and times of every on-screen title. In Premiere it becomes a caption track, and "
             "Graphics and Titles > Upgrade caption to graphic turns it into editable text. It doesn't carry the font, "
             "position or animation: Titles.csv lists the font, size and colour.",
             "Project holds the page's own source files.",
             "Import Captions.srt if present and drag it to the sequence start. Style it in Premiere.", ""] + warnings
    texts = {"Sequence.xml": xml, "Edit-report.json": json.dumps(report, ensure_ascii=False, indent=2), "README.txt": "\n".join(lines)}
    if found:
        texts["Titles.srt"] = premiere.subtitles([(a, b, words) for a, b, words, _ in found])
        texts["Titles.csv"] = titles_csv(found)
    if captions:
        texts["Captions.srt"] = premiere.subtitles(captions)
    await asyncio.to_thread(premiere.write_zip, directory, assets, texts)
    for path in assets.values():
        if path.parent == directory:
            path.unlink(missing_ok=True)
    return {"layers": True, "clips": len(shots), "titles": len(found), "audio": len(tracks), "overlays": len(v3) + len(overlays),
            "captions": len(captions), "notes": warnings, "check": report["check"]}


async def _cut_parts(directory, row, lookup, names, assets, fps, start, end, offset, label, warnings):
    """A shot in the page that is itself a Studio cut: its own shots on V1, where the page shows them."""
    entries = [c if isinstance(c, dict) else {"id": c} for c in row["settings"].get("clips") or []]
    if row["settings"].get("title"):
        entries.insert(0, {"card": "Title"})
    if row["settings"].get("end"):
        entries.append({"card": "End card"})
    times = row["context"].get("parts") or []
    if len(times) != len(entries):
        path = row["path"]
        file = names(f"Media/{label}{path.suffix.lower()}")
        assets[file] = path
        frames = await film.frames_of(path)
        return [part(label, file, frames, start, min(end, start + frames), 0)]
    bounds = [float(t["start"]) for t in times] + [float("inf")]
    found = []
    for i, entry in enumerate(entries):
        a, b = max(bounds[i], offset), min(bounds[i + 1], offset + (end - start) / fps)
        if b <= a or entry.get("card"):
            continue
        shot = await lookup(entry["id"])
        path = shot["path"]
        if path.suffix.lower() in (".mp4", ".mov") and abs(await media.frame_rate(path) - fps) < 0.01:
            file = names(f"Media/{label} - {media_name(shot['name'])}{path.suffix.lower()}")
            assets[file] = path
        else:   # made on the 24 fps timeline: fitted to the film's rate, so its frames count as the sequence's
            premiere.reserve(directory)
            file = names(f"Media/{label} - {media_name(shot['name'])} (fitted).mp4")
            out = directory / Path(file).name
            await media._ffmpeg("-loglevel", "error", "-i", path, "-an", "-vf", f"fps={fps}", "-c:v", "libx264", "-crf", "15",
                                "-pix_fmt", "yuv420p", out)
            assets[file] = out
        frames = await film.frames_of(assets[file])
        first = round((float(entry.get("start", 0)) + a - bounds[i]) * fps)
        s, e = start + round((a - offset) * fps), start + round((b - offset) * fps)
        e = min(e, s + frames - first)
        if e > s and first < frames:
            found.append(part(media_name(shot["name"]), file, frames, s, e, first))
    warnings.append(f"{label} is a Studio cut: its own shots are on V1.")
    return found


def _project_files(project, source, base, assets, names, directory):
    """The page's own source files in Project/, without the libraries and without the sound effects it doesn't play."""
    folder = directory / "project-files"
    folder.mkdir(exist_ok=True)
    if source:
        for path in Path(source).rglob("*"):
            rel = path.relative_to(source)
            if (path.is_file() and not path.is_symlink() and path.suffix.lower() in motion.TEXT_FILES
                    and rel.parts[0] not in ("lib", ".hyperframes", "renders")):
                assets["Project/" + rel.as_posix()] = path
        words = "".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(source).rglob("*")
                        if p.is_file() and p.suffix.lower() in motion.TEXT_FILES)
    else:
        page = folder / "index.html"
        page.write_text(base["settings"]["html"], encoding="utf-8")
        assets["Project/index.html"] = page
        words = base["settings"]["html"]
    for name in sorted(set(re.findall(r"sfx/([\w.-]+\.mp3)", words))):
        if (motion.SFX_DIR / name).is_file():
            assets[f"Project/assets/sfx/{name}"] = motion.SFX_DIR / name


# ---------------------------------------------------------------- the plain style (edit/motion): a title over a video

class Unseparable(Exception):
    """A plain-style film that comes out as one clip, and why (said in the notes)."""


FLAT = "This is one flat video. Studio has no separate parts for it."


def _template_of(settings):
    if "scenes" in settings or not settings.get("parent"):
        return None
    return next((t for t in motion.templates() if t["id"] == settings.get("template") and t.get("needs") == "video"), None)


async def plain_plan(base, lookup):
    """What a plain-style film will come out as: a title over a video separates while that video is still there."""
    if _template_of(base["settings"]) is None:
        return {"layers": False, "summary": "one clip", "notes": [FLAT]}
    try:
        await lookup(base["settings"]["parent"])
    except Exception:
        return {"layers": False, "summary": "one clip",
                "notes": ["The video this title was laid over is no longer in your library: it comes out as one clip."]}
    return {"layers": True, "summary": "1 shot, 1 title", "notes": [
        "Text on V3 is a see-through video. To change words, use Titles.srt, or ask the agent to change the film and "
        "export again."]}


async def export_plain(directory, target, lookup, say, node=""):
    """A title laid over a video in the plain style, separated: the video (V1 as it was, V2 fitted to the film), the
    title alone rendered again see-through (V3), checked against the film as a page's layers are."""
    settings = target["settings"]
    template = _template_of(settings)
    if template is None:
        raise Unseparable(FLAT)
    try:
        source = await lookup(settings["parent"])
    except Exception:
        raise Unseparable("The video this title was laid over is no longer in your library, so the film comes out as one clip.")
    names = Names()
    info = await media.probe(target["path"])
    w, h = info["width"], info["height"]
    rate = await media.frame_rate(target["path"])
    fps = next((r for r in premiere.RATES if abs(rate - r) < 0.05), media.FPS)
    total = await film.frames_of(target["path"])
    assets = {}
    with tempfile.TemporaryDirectory(dir=directory, prefix="layers-") as tmp:
        say(1, 4, "Rendering the title alone")
        made = await motion.render(settings["template"], dict(settings.get("values") or {}), Path(tmp) / "title.mp4", source["path"],
                                   node, tmp, alpha=True)
        webm = Path(made.get("file") or Path(tmp) / "title.webm")
        premiere.reserve(directory, int(w * h * total * 0.6) + 256 * 1024 ** 2)
        graphics = names("Media/Text and graphics.mov")
        mov = directory / Path(graphics).name
        from . import montage
        await media._ffmpeg("-loglevel", "error", *montage._alpha_decoder(webm), "-i", webm, "-an", "-vf",
                            f"fps={fps},scale={w}:{h},format=yuva444p10le", "-frames:v", total, "-c:v", "prores_ks",
                            "-profile:v", "4", "-pix_fmt", "yuva444p10le", mov)
        clean = names("Media/Clean film.mp4")
        clean_file = directory / Path(clean).name
        await media._ffmpeg("-loglevel", "error", "-i", source["path"], "-an", "-vf",
                            f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                            "-frames:v", total, "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", clean_file)
        say(2, 4, "Checking the layers against the film")
        values = await compare(target["path"], clean_file, mov, tmp)
        checked = [n / fps for n in range(0, total, fps)] + [total / 2 / fps]
        lowest = min((values[min(len(values) - 1, round(t * fps))] for t in checked), default=0.0) if values else 0.0
        if lowest < PASS:
            for path in (mov, clean_file):
                path.unlink(missing_ok=True)
            raise Unseparable("The title and the video don't come apart cleanly in this film (the title depends on the "
                              "picture behind it), so it comes out as one clip.")
        say(3, 4, "Cutting the shots and the sounds")
        finished = names("Media/Finished film" + target["path"].suffix.lower())
        assets[finished], assets[clean], assets[graphics] = target["path"], clean_file, mov
        shot = names("Media/Shot 01 - {}{}".format(media_name(source["name"]), source["path"].suffix.lower()))
        assets[shot] = source["path"]
        shot_frames = await film.frames_of(source["path"])
        clean_frames, mov_frames = await film.frames_of(clean_file), await film.frames_of(mov)
        video_tracks = []
        if abs(await media.frame_rate(source["path"]) - fps) < 0.01:
            video_tracks.append((True, [part(media_name(source["name"]), shot, shot_frames, 0, min(total, shot_frames))]))
        video_tracks += [(True, [part("Clean film", clean, clean_frames, 0, min(total, clean_frames))]),
                         (True, [dict(part("Text and graphics", graphics, mov_frames, 0, min(total, mov_frames)), alpha=True)]),
                         (False, [part("Finished film", finished, total, 0, total)])]
        tracks = []
        for row, label, on in ((target, "Final mix", True), (source, f"Shot 01 - {media_name(source['name'])} sound", False)):
            if (await media.probe(row["path"]))["audio"]:
                file = names(f"Media/{label}.wav")
                out = directory / Path(file).name
                premiere.reserve(directory)
                await premiere.wav(row["path"], out, total / fps)
                assets[file] = out
                tracks.append((on, [part(label, file, total, 0, total)]))
        say(4, 4, "Writing the ZIP")
        values_in = settings.get("values") or {}
        words = "\n".join(str(values_in[k]).strip() for k in ("title", "subtitle", "name", "role") if str(values_in.get(k) or "").strip())
        found = [(0.0, total / fps, words, {})] if words else []
        warnings = ["Text on V3 is a see-through video. To change words, use Titles.srt, or ask the agent to change the film "
                    "and export again."]
        xml = premiere.sequence_xml(target["name"], w, h, total, video_tracks, tracks, fps)
        report = {"name": target["name"], "fps": fps, "frames": total, "width": w, "height": h, "layers": True,
                  "check": {"pass_mark": PASS, "lowest": round(lowest, 4), "moments": len(checked), "not_separated": []},
                  "notes": warnings}
        texts = {"Sequence.xml": xml, "Edit-report.json": json.dumps(report, ensure_ascii=False, indent=2),
                 "README.txt": "\n".join([premiere.README, "V1 the video the title was laid over, V2 it fitted to the film, V3 "
                                          "the title alone (see-through), the finished film on top (off).", ""] + warnings)}
        if found:
            texts["Titles.srt"] = premiere.subtitles([(a, b, t) for a, b, t, _ in found])
            texts["Titles.csv"] = titles_csv(found)
        await asyncio.to_thread(premiere.write_zip, directory, assets, texts)
    for path in assets.values():
        if path.parent == directory:
            path.unlink(missing_ok=True)
    return {"layers": True, "clips": 1, "titles": len(found), "audio": len(tracks), "overlays": 1, "captions": 0,
            "notes": warnings, "check": report["check"]}


def forget_item(outputs_folder, cache_root, owner, item_id):
    """What the Premiere export keeps of a film goes with it: the version of its project and its finished layer sets."""
    forget_rendered(outputs_folder, item_id)
    if cache_root:
        forget_layers(cache_root, owner, item_id)
