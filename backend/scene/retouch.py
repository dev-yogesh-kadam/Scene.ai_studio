"""Small changes to a finished motion film without a rebuild (Task 21 Part 7), and the film made again by rendering only
the scene that changed.

A change is a value, never a page writer's call (no Claude call, the most credits saved): a word, a colour, a project
variable's value, or a clip's volume, place, length or split. Words, colours and variables are changed here, in the
project's own text; a clip's timing and volume by HyperFrames' own `timeline` edits (move, trim, split, set), with a fixed
list of options and every value checked first. Everything else in the files stays as it was. Each change keeps the
files it touched as they were, so `undo` puts them back (the last HISTORY_MOST changes of a project).

`update` makes the film again after such a change. When only scene files (compositions/*.html) changed, and only in
their words and colours, only the time span of those scenes is rendered (HyperFrames' --start/--end, widened to the old
film's keyframes) and joined into the old film with its frames and sound copied as they are; the join is then proved
frame by frame (every frame outside the span bit for bit the old film's, the span the new render's). Anything else, or a
proof that fails, makes the whole film again: the result is the same either way, only slower.
"""

import asyncio
import hashlib
import html
import json
import re
import shutil
import subprocess
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

from . import brand as brands, layers, media, motion, pages

CHANGES_MOST = 20     # changes in one call
HISTORY_MOST = 20     # changes of a project kept for undo
WORDS_MOST = 300      # characters of a word change
OPS = ("text", "colour", "variable", "volume", "move", "trim", "split")
CLIP = re.compile(r"^#?([A-Za-z][\w-]{0,63})$")
HEX = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u2028\u2029]")
SECONDS_MOST = 180.0
VOLUME_MOST = 3.98    # HyperFrames' own ceiling (sound.py)
PAGE_TYPES = (".html",)
STYLE_TYPES = (".html", ".css", ".svg")
# what is not words in a page: comments, scripts, styles, and every tag with its attributes
# (a tag is read quote by quote: a ">" inside an attribute's value doesn't end it, so words are never found in an
# attribute, and a change of words never writes into one)
TAG = r"""<[A-Za-z!/?](?:"[^"]*"|'[^']*'|[^'">])*>"""
OPEN = r"""(?:"[^"]*"|'[^']*'|[^'">])*>"""
NOT_WORDS = re.compile(r"<!--.*?-->|<script\b" + OPEN + r".*?</script\s*>|<style\b" + OPEN + r".*?</style\s*>|" + TAG,
                       re.IGNORECASE | re.DOTALL)
COLOUR_ATTRS = {"fill", "stroke", "color", "bgcolor", "stop-color", "flood-color", "lighting-color"}
ATTR = re.compile(r"""([\w:-]+)(\s*=\s*)("[^"]*"|'[^']*')""")
VARIABLES = re.compile(r"""(\bdata-composition-variables\s*=\s*)(["'])(.*?)\2""", re.IGNORECASE | re.DOTALL)


class RetouchError(ValueError):
    pass


def history_root(storage, user_id, module):
    """Where a module's motion projects keep the files their changes replaced (beside pages.root, never inside it)."""
    return Path(storage) / "motion-history" / str(int(user_id)) / str(int(module))


# ---------------------------------------------------------------- checking a change

def _plain(value, what, empty=False):
    if not isinstance(value, str) or len(value) > WORDS_MOST or CONTROL.search(value) or (not value.strip() and not empty):
        raise RetouchError("{} is plain words of at most {} characters.".format(what, WORDS_MOST))
    if re.search(r"[<>]", value):
        raise RetouchError("{} is plain words: no < or > (no HTML).".format(what))
    return value


def _seconds(value, what, low=0.0, high=SECONDS_MOST):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= float(value) <= high:
        raise RetouchError("{} is a number of seconds from {:g} to {:g}.".format(what, low, high))
    return round(float(value), 3)


def _file(value):
    """An optional file of the project a change is limited to (pages' own rules for a path inside a project)."""
    if value in (None, ""):
        return None
    try:
        _, inner = pages.split("p/" + str(value))
    except pages.PageError as error:
        raise RetouchError(str(error))
    if Path(inner).suffix.lower() not in STYLE_TYPES:
        raise RetouchError("A change names an .html, .css or .svg file of the project.")
    return inner


def check(changes):
    """The changes as they will be made, every value checked (types, ranges, plain words, a clip by its id). Raises
    RetouchError with what is wrong before anything is changed."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= CHANGES_MOST:
        raise RetouchError("changes is a list of 1 to {} changes.".format(CHANGES_MOST))
    out = []
    for n, change in enumerate(changes, start=1):
        if not isinstance(change, dict) or change.get("op") not in OPS:
            raise RetouchError("Change {}: op is one of {}.".format(n, ", ".join(OPS)))
        op, done = change["op"], {"op": change["op"]}
        known = {"op", "file", "find", "to", "all", "from", "name", "value", "clip", "volume", "at", "start", "end", "duration"}
        extra = sorted(set(change) - known)
        if extra:
            raise RetouchError("Change {}: no field called {}.".format(n, ", ".join(extra)))
        if op == "text":
            done.update(find=_plain(change.get("find"), "find"), to=_plain(change.get("to"), "to", empty=True),
                        all=change.get("all") is True, file=_file(change.get("file")))
        elif op == "colour":
            for key in ("from", "to"):
                if not isinstance(change.get(key), str) or not HEX.match(change[key]):
                    raise RetouchError("Change {}: {} is a colour as #rrggbb.".format(n, key))
            done.update({"from": change["from"].lower(), "to": change["to"].lower(), "file": _file(change.get("file"))})
        elif op == "variable":
            if not isinstance(change.get("name"), str) or not re.match(r"^[A-Za-z_][\w-]{0,63}$", change["name"]):
                raise RetouchError("Change {}: name is the variable's id.".format(n))
            value = change.get("value")
            if isinstance(value, str):
                value = _plain(value, "value", empty=True)
            elif not isinstance(value, (bool, int, float)):
                raise RetouchError("Change {}: value is plain words, a number or true/false.".format(n))
            done.update(name=change["name"], value=value)
        else:
            found = CLIP.match(str(change.get("clip") or ""))
            if not found:
                raise RetouchError("Change {}: clip is the clip's id (\"#music\").".format(n))
            done["clip"] = "#" + found.group(1)
            if op == "volume":
                if isinstance(change.get("volume"), bool) or not isinstance(change.get("volume"), (int, float)) \
                        or not 0 <= change["volume"] <= VOLUME_MOST:
                    raise RetouchError("Change {}: volume is a number from 0 to {:g}.".format(n, VOLUME_MOST))
                done["volume"] = round(float(change["volume"]), 3)
            elif op == "move":
                done["at"] = _seconds(change.get("at"), "at")
            elif op == "split":
                done["at"] = _seconds(change.get("at"), "at", 0.001)
            else:   # trim: its start, end or length (HyperFrames' trim)
                for key in ("start", "end", "duration"):
                    if change.get(key) is not None:
                        done[key] = _seconds(change[key], key, 0.001 if key == "duration" else 0.0)
                if len(done) == 2:
                    raise RetouchError("Change {}: trim takes start, end or duration.".format(n))
        out.append(done)
    return out


# ---------------------------------------------------------------- the changes themselves

def _texts(folder, only=None, types=PAGE_TYPES):
    """{path inside the project: its text} of the project's files of these types (or the one named)."""
    found = {}
    for rel in pages.files(folder.parent, folder.name):
        if Path(rel).suffix.lower() in types and (only is None or rel == only) and rel.lower() != pages.LIBRARY_FILE:
            found[rel] = (folder / rel).read_text(encoding="utf-8", errors="replace")
    if only is not None and only not in found:
        raise RetouchError("The project has no file {}.".format(only))
    return found


def _in_words(text, needle):
    """[(start, end)] of `needle` in the page's words only (outside tags, attributes, scripts, styles, comments)."""
    spans = []
    for at, end in _word_runs(text):
        spans += [(at + f.start(), at + f.end()) for f in re.finditer(re.escape(needle), text[at:end])]
    return spans


def _word_runs(text):
    """[(start, end)] of the runs of a page's text between its tags, scripts, styles and comments."""
    runs, at = [], 0
    for m in NOT_WORDS.finditer(text):
        runs.append((at, m.start()))
        at = m.end()
    return runs + [(at, len(text))]


def _words(work, change):
    files = _texts(work, change["file"])
    needle = html.escape(change["find"], quote=False)
    hits = {rel: _in_words(text, needle) for rel, text in files.items()}
    count = sum(len(h) for h in hits.values())
    if not count:
        anywhere = [rel for rel, text in files.items() if needle in text or change["find"] in text]
        library = work / pages.LIBRARY_FILE
        if library.is_file() and change["find"] in library.read_text(encoding="utf-8", errors="replace"):
            raise RetouchError("\"{}\" is a ready-made item's words: change them with motion_use (the same item, its "
                               "texts).".format(change["find"][:60]))
        raise RetouchError("\"{}\" is not in the words of the pages{}.".format(
            change["find"][:60], " (it is written in a script or an attribute of {}: that is a page_build fix)".format(
                ", ".join(anywhere[:3])) if anywhere else ""))
    if count > 1 and not change["all"]:
        raise RetouchError("\"{}\" is there {} times ({}): name the file, or say \"all\": true.".format(
            change["find"][:60], count, ", ".join("{} ×{}".format(rel, len(h)) for rel, h in hits.items() if h)))
    to = html.escape(change["to"], quote=True)
    for rel, spans in hits.items():
        if spans:
            text = files[rel]
            for a, b in reversed(spans):
                text = text[:a] + to + text[b:]
            (work / rel).write_text(text, encoding="utf-8", newline="\n")
    return "“{}” → “{}” ({}×)".format(change["find"][:40], change["to"][:40], count)


def _swap(text, kind, pattern, to):
    """(text, count) with a colour swapped only where a colour is a value: a CSS declaration's value (kind "css"); in a
    page, its style blocks' declarations, its style attributes, its colour attributes (fill, stroke...) and its scripts'
    string literals ("#2a6f8f" in a tween). Never an #id selector, a link's "#...", an entity's &#123; or the words."""
    count = [0]

    def sub(piece, rule):
        new, n = rule.subn(to, piece)
        count[0] += n
        return new

    literal = re.compile(r"(?<=[\"'])" + pattern.pattern + r"(?=[\"'])", re.IGNORECASE)

    def decls(body):   # "prop: value; prop: value": the values only
        return re.sub(r"(:)([^;]*)", lambda m: m.group(1) + sub(m.group(2), pattern), body)

    def css(block):    # the declarations inside each innermost {...} (a selector never is)
        return re.sub(r"\{([^{}]*)\}", lambda m: "{" + decls(m.group(1)) + "}", block)

    if kind == "css":
        return css(text), count[0]

    def attr(a):
        name, value = a.group(1).lower(), a.group(3)
        if name == "style":
            return a.group(1) + a.group(2) + value[0] + decls(value[1:-1]) + value[0]
        if name in COLOUR_ATTRS:
            return a.group(1) + a.group(2) + sub(value, pattern)
        return a.group(0)

    out, last = [], 0
    for m in NOT_WORDS.finditer(text):
        out.append(text[last:m.start()])
        piece, low = m.group(0), m.group(0)[:8].lower()
        if low.startswith(("<style", "<script")):
            head = re.match(TAG, piece).end()
            body = piece[head:]
            piece = piece[:head] + (css(body) if low.startswith("<style") else sub(body, literal))
        elif not low.startswith("<!"):
            piece = ATTR.sub(attr, piece)
        out.append(piece)
        last = m.end()
    out.append(text[last:])
    return "".join(out), count[0]


def _colour(work, change):
    files = _texts(work, change["file"], STYLE_TYPES)
    pattern = re.compile(r"(?<![\w&#])" + re.escape(change["from"]) + r"(?![\w-])", re.IGNORECASE)
    count = 0
    for rel, text in files.items():
        new, n = _swap(text, "css" if rel.lower().endswith(".css") else "html", pattern, change["to"])
        if n:
            (work / rel).write_text(new, encoding="utf-8", newline="\n")
            count += n
    if not count:
        raise RetouchError("The colour {} is not written in {}.".format(change["from"], change["file"] or "the project's pages and styles"))
    return "{} → {} ({}×)".format(change["from"], change["to"], count)


def _variable(work, change):
    """A HyperFrames variable's value (its default in data-composition-variables), checked against its own type."""
    for rel, text in _texts(work).items():
        for m in VARIABLES.finditer(text):
            try:
                declared = json.loads(html.unescape(m.group(3)))
            except ValueError:
                continue
            if not isinstance(declared, list):
                continue
            for entry in declared:
                if isinstance(entry, dict) and entry.get("id") == change["name"]:
                    kind, value = str(entry.get("type") or "string"), change["value"]
                    if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
                        raise RetouchError("{} is a number.".format(change["name"]))
                    if kind == "boolean" and not isinstance(value, bool):
                        raise RetouchError("{} is true or false.".format(change["name"]))
                    if kind == "color" and not (isinstance(value, str) and HEX.match(value)):
                        raise RetouchError("{} is a colour as #rrggbb.".format(change["name"]))
                    if kind in ("string", "text") and not isinstance(value, str):
                        raise RetouchError("{} is words.".format(change["name"]))
                    entry["default"] = value
                    said = json.dumps(declared, ensure_ascii=False)
                    said = html.escape(said, quote=True) if m.group(2) == '"' else said.replace("&", "&amp;").replace("'", "&#39;")
                    text = text[:m.start(3)] + said + text[m.end(3):]
                    (work / rel).write_text(text, encoding="utf-8", newline="\n")
                    return "{} = {}".format(change["name"], json.dumps(value, ensure_ascii=False)[:60])
    raise RetouchError("The project declares no variable {}.".format(change["name"]))


async def _timeline(work, change, node):
    """A clip's volume, place, length or split by HyperFrames' own timeline edit, its options a fixed list."""
    op, clip = change["op"], change["clip"]
    fmt = "{:.6g}".format
    if op == "volume":
        args = ["set", clip, "--volume", fmt(change["volume"])]
    elif op == "move":
        args = ["move", clip, fmt(change["at"])]
    elif op == "split":
        args = ["split", clip, fmt(change["at"])]
    else:
        args = ["trim", clip, *[w for key in ("start", "end", "duration") if key in change for w in ("--" + key, fmt(change[key]))]]
    said = await motion._run([motion.node_path(node), str(motion.CLI), "timeline", *args, "--dir", str(work), "--json"], work,
                             check=False, timeout=60, queued=False)
    try:
        found = json.loads(said[said.index("{"):said.rindex("}") + 1])
    except ValueError:
        raise RetouchError("HyperFrames couldn't make that change to {}.".format(clip))
    if not found.get("ok"):
        error = found.get("error") or {}
        raise RetouchError("HyperFrames refused it: {}{}".format(str(error.get("message") or "no reason given")[:300],
                                                                 " ({})".format(str(error.get("hint"))[:160]) if error.get("hint") else ""))
    return {"volume": "{} volume {:g}", "move": "{} moved to {:g} s", "split": "{} split at {:g} s"}.get(op, "{} trimmed").format(
        clip, change.get("volume", change.get("at", 0)))


async def change(base, project, changes, history, node=""):
    """Make the changes to a project of the module (`base`: pages.root), all or none: they are made in a copy, and only
    then are the changed files written back (pages.write: its limits). The files as they were are kept for undo.
    Returns {"done": [what each did], "files": [the files changed], "undo": changes that can be undone}."""
    changes = check(changes)
    folder = Path(base) / project
    if not (folder / "index.html").is_file():
        raise RetouchError("There is no motion project \"{}\" in this module.".format(project))
    before = {rel: (folder / rel).read_text(encoding="utf-8", errors="replace") for rel in pages.files(base, project)
              if Path(rel).suffix.lower() in pages.TYPES}
    done = []
    with tempfile.TemporaryDirectory(prefix="scene-retouch-") as tmp:
        work = Path(tmp) / project
        for rel, text in before.items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text, encoding="utf-8", newline="\n")
        for one in changes:
            if one["op"] == "text":
                done.append(_words(work, one))
            elif one["op"] == "colour":
                done.append(_colour(work, one))
            elif one["op"] == "variable":
                done.append(_variable(work, one))
            else:
                done.append(await _timeline(work, one, node))
        shutil.rmtree(work / ".hyperframes", ignore_errors=True)   # HyperFrames' own backups: our history keeps them
        after = {rel: (work / rel).read_text(encoding="utf-8", errors="replace") for rel in pages.files(Path(tmp), project)}
    changed = sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))
    if not changed:
        return {"done": done, "files": [], "undo": len(_entries(history, project))}
    _fits(base, project, before, after)
    _write_all(base, project, before, after, changed)
    _keep(history, project, {rel: before.get(rel) for rel in changed}, done, {rel: after.get(rel) for rel in changed})
    return {"done": done, "files": changed, "undo": len(_entries(history, project))}


def _fits(base, project, before, after):
    """Every file the change writes checked against pages' own limits before any is written (RetouchError)."""
    for rel, text in after.items():
        if before.get(rel) == text:
            continue
        if Path(rel).suffix.lower() not in pages.TYPES or rel.lower() == pages.LIBRARY_FILE:
            raise RetouchError("The change would write {}, which a project can't hold here.".format(rel))
        if len(text) > pages.FILE_MOST:
            raise RetouchError("The change would make {} longer than {:,} characters.".format(rel, pages.FILE_MOST))
        try:
            pages.split("{}/{}".format(project, rel))
        except pages.PageError as error:
            raise RetouchError(str(error))
    if len(set(pages.files(base, project)) | set(after)) > pages.FILES_MOST:
        raise RetouchError("The change would make the project more than {} files.".format(pages.FILES_MOST))


def _write_all(base, project, before, after, changed):
    """The changed files written back, all or none: when one can't be written, the ones written already are put back
    as they were (and a file the change made is removed), so "Not changed" is true."""
    written = []
    try:
        for rel in changed:
            if rel in after:
                pages.write(base, "{}/{}".format(project, rel), after[rel])
            else:
                pages.remove(base, "{}/{}".format(project, rel))
            written.append(rel)
    except (OSError, pages.PageError) as error:
        for rel in written:
            try:
                if before.get(rel) is None:
                    pages.remove(base, "{}/{}".format(project, rel))
                else:
                    pages.write(base, "{}/{}".format(project, rel), before[rel])
            except (OSError, pages.PageError):
                pass
        raise RetouchError("Not changed: a file couldn't be written ({}).".format(str(error)[:160]))


_LOCKS = {}


def lock_for(base, project):
    """One lock a project: page_change, its undo and page_write never write the same project at once."""
    key = str((Path(base) / project).resolve()).lower()
    if key not in _LOCKS:
        if len(_LOCKS) > 500:
            _LOCKS.clear()
        _LOCKS[key] = asyncio.Lock()
    return _LOCKS[key]


def _digest(text):
    return None if text is None else hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


# ---------------------------------------------------------------- undo

def _entries(history, project):
    folder = Path(history) / project
    return sorted((p for p in folder.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name)) if folder.is_dir() else []


def _keep(history, project, files, done, after):
    """The files a change replaced ({path: text, or None for a file it made}) kept as the project's newest change,
    with the SHA-256 of what it wrote in each (None: a file it removed), so undo can tell the file wasn't changed since."""
    entries = _entries(history, project)
    number = int(entries[-1].name) + 1 if entries else 1
    while True:   # two writers: the second takes the next number
        entry = Path(history) / project / str(number)
        try:
            entry.mkdir(parents=True)
            break
        except FileExistsError:
            number += 1
    (entry / "change.json").write_text(json.dumps({"at": time.time(), "done": done, "files": files,
                                                   "after": {rel: _digest(text) for rel, text in after.items()}},
                                                  ensure_ascii=False), encoding="utf-8")
    for old in _entries(history, project)[:-HISTORY_MOST]:
        shutil.rmtree(old, ignore_errors=True)


def undo(base, project, history):
    """The project's newest change taken back: each file it touched as it was before. Returns {"undone": [what it
    did], "files", "undo": changes left}."""
    entries = _entries(history, project)
    if not entries:
        raise RetouchError("There is no change of {} to undo.".format(project))
    kept = json.loads((entries[-1] / "change.json").read_text(encoding="utf-8"))
    folder = Path(base) / project
    now = {rel: (folder / rel).read_text(encoding="utf-8", errors="replace") if (folder / rel).is_file() else None
           for rel in kept["files"]}
    if "after" not in kept or any(_digest(now[rel]) != kept["after"].get(rel) for rel in kept["files"]):
        forget(history, project)   # this history no longer describes the project
        raise RetouchError("The page changed since that change, so undoing it isn't safe; nothing was changed.")
    _write_all(base, project, now, kept["files"], sorted(rel for rel in kept["files"] if kept["files"][rel] is not None))
    for rel, text in kept["files"].items():
        if text is None:
            try:
                pages.remove(base, "{}/{}".format(project, rel))
            except pages.PageError:
                pass
    shutil.rmtree(entries[-1], ignore_errors=True)
    return {"undone": kept["done"], "files": sorted(kept["files"]), "undo": len(entries) - 1}


def forget(history, project=None):
    """A project's history (removed with the project), or a module's."""
    shutil.rmtree(Path(history) / project if project else Path(history), ignore_errors=True)


# ---------------------------------------------------------------- the film again, one scene at a time

SCENE = re.compile(r"^compositions/[^/]+\.html$")
COLOURS = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![0-9a-fA-F])|\brgba?\([^)]*\)|\bhsla?\([^)]*\)", re.IGNORECASE)


def _shape(text):
    """A page with its words and colours taken out: two pages of one shape differ only in what words and colours say."""
    out, last = [], 0
    for at, end in _word_runs(text):
        out.append(text[last:at])   # the tag, script or style before this run, as it is
        out.append("\x00" if text[at:end].strip() else text[at:end])
        last = end
    return COLOURS.sub("#c", "".join(out))


def _text_files(folder):
    """{path: text} of a project's text files as a render stages them (lib/ and its own folders left out)."""
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in folder.rglob("*")
            if p.is_file() and p.suffix.lower() in motion.TEXT_FILES and p.relative_to(folder).parts[0] not in (".hyperframes", "renders", "lib")}


def scenes_changed(current, kept):
    """(the scene files changed since `kept` was rendered, why not) between two staged-alike copies: only scene files
    (compositions/*.html), none added or removed, each changed in its words and colours only (its timing, sounds,
    scripts and layout as they were). (None, why) when the change is anything else."""
    now, was = _text_files(current), _text_files(kept)
    if set(now) != set(was):
        return None, "files were added or removed"
    changed = sorted(rel for rel in now if now[rel] != was[rel])
    if not changed:
        return [], ""
    others = [rel for rel in changed if not SCENE.match(rel)]
    if others:
        return None, "{} changed, which can touch the whole film".format(", ".join(others[:3]))
    shaped = [rel for rel in changed if _shape(now[rel]) != _shape(was[rel])]
    if shaped:
        return None, "{} changed more than words and colours".format(", ".join(shaped[:3]))
    return changed, ""


def _frames(path, fps):
    """Each coded frame's MD5, in order (ffmpeg's framemd5 of the packets, copied, not decoded: fast). Two films whose
    packets are the same from a keyframe on decode to the same frames, bit for bit (the tests check the decoded frames)."""
    said = subprocess.run([media.ffmpeg_path(), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                           "-c", "copy", "-f", "framemd5", "-"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    return [line.rsplit(",", 1)[-1].strip() for line in said.stdout.splitlines() if line and not line.startswith("#")]


def _keyframes(path):
    """The times of a video's keyframes, from its packets (ffprobe, no decoding)."""
    said = subprocess.run([str(motion._ffprobe()), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags",
                           "-of", "csv=p=0", str(path)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    out = []
    for line in said.stdout.splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 2 and "K" in parts[1]:
            try:
                out.append(float(parts[0]))
            except ValueError:
                continue
    return sorted(out)


def _stream(path):
    """What must be the same in two H.264 files joined without decoding: codec, profile, size, pixels, time base."""
    said = subprocess.run([str(motion._ffprobe()), "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=codec_name,profile,width,height,pix_fmt,time_base,r_frame_rate,level,has_b_frames",
                           "-of", "json", str(path)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    try:
        return (json.loads(said.stdout).get("streams") or [{}])[0]
    except ValueError:
        return {}


def _parameter_sets(path):
    """The H.264 SPS and PPS a film's first keyframe carries, as bytes (taken out as Annex B, no decoding): two parts
    joined without decoding must share them. None when they can't be read (then nothing is joined)."""
    said = subprocess.run([media.ffmpeg_path(), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                           "-frames:v", "1", "-c:v", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "h264", "-"],
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    found = []
    for nal in re.split(rb"\x00\x00\x00\x01|\x00\x00\x01", said.stdout):
        if nal and nal[0] & 0x1F in (7, 8):   # 7: SPS, 8: PPS
            found.append(nal.rstrip(b"\x00"))
    return tuple(found) or None


def library_stamp():
    """The version of everything a render takes from the studio besides the project: HyperFrames' package, the
    library's lock (its items, libraries and fonts by SHA-256). Kept with a project film; an update compares it."""
    digest = hashlib.sha256()
    for path in (motion.CLI.parent.parent / "package.json", motion.MOTION_DIR / "library.lock.json"):
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"-")
    return digest.hexdigest()[:16]


def _inputs_differ(inputs, source):
    """Why the old film's other inputs aren't this render's (its media by name and library id, the library's version),
    or "" when they are the same."""
    if not inputs:
        return ""
    named = lambda given: sorted((str(m.get("name")), int(m.get("item") or 0)) for m in given or [] if isinstance(m, dict))
    if named(inputs.get("old_media")) != named(inputs.get("media")):
        return "the film's media changed since it was made"
    if inputs.get("old_stamp") != library_stamp():
        return ("the studio's HyperFrames or library changed since the film was made" if inputs.get("old_stamp") else
                "the film doesn't say which HyperFrames and library made it")
    return ""


def widen(start, end, keys, length):
    """The span [start, end) widened to the old film's keyframes: from the last keyframe at or before its start to the
    first at or after its end (or the film's end), so the parts before and after are copied whole."""
    eps = 1e-3
    a = max((k for k in keys if k <= start + eps), default=0.0)
    b = min((k for k in keys if k >= end - eps), default=length)
    return a, min(b, length)


async def _join(old, span_file, a, b, target, tmp):
    """The old film's frames before `a` and from `b` on, copied as they are, with `span_file` between them, and the old
    film's sound, copied. The concat demuxer joins them with no decoding."""
    # the span in the old film's time base first: the concat demuxer keeps the first file's, and a span of another
    # (HyperFrames' range pipeline writes 1/90000) loses the frames after it
    scale = str((await asyncio.to_thread(_stream, old)).get("time_base") or "").partition("/")[2]
    if scale.isdigit():
        timed = Path(tmp) / "span_timed.mp4"
        await media._ffmpeg("-loglevel", "error", "-i", span_file, "-map", "0:v:0", "-c", "copy", "-video_track_timescale", scale,
                            timed)
        span_file = timed
    listing = Path(tmp) / "join.txt"
    name = lambda p: "file '{}'".format(str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''"))
    lines = []
    if a > 0:
        lines += [name(old), "outpoint {:.6f}".format(a)]
    lines.append(name(span_file))
    if b is not None:
        lines += [name(old), "inpoint {:.6f}".format(b)]
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    video = Path(tmp) / "joined_video.mp4"
    await media._ffmpeg("-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing, "-map", "0:v:0", "-c", "copy",
                        "-an", video)
    await media._ffmpeg("-loglevel", "error", "-i", video, "-i", old, "-map", "0:v:0", "-map", "1:a?", "-c", "copy",
                        "-movflags", "+faststart", target)
    return target


async def update(source, old, kept, target, fps, media_files, node="", work_dir=None, brand=None, inputs=None):
    """The film of project `source` made again after a small change, from the old film (`old`, made from the version
    `kept`). Renders only the changed scenes' span when that gives the same film (scenes_changed, widen), joins it and
    proves the join frame by frame; else renders the whole film. Returns what render_project returns, with "partial":
    {"scenes", "span", "rendered_seconds", "of_seconds"} or "whole": why the whole film was made. inputs: what else
    the old film was made from and what this render takes ({"old_media", "media", "old_stamp"}: the media's names and
    library ids, and the library's version, library_stamp): any difference renders the whole film."""
    reason = _inputs_differ(inputs or {}, source) or await _partial_reason(source, old, kept, fps, brand)
    if isinstance(reason, str):
        return dict(await motion.render_project(source, target, fps, "mp4", media_files, None, False, node, work_dir, brand=brand),
                    whole=reason)
    changed, a, b, length = reason
    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir, prefix="scene-retouch-", ignore_cleanup_errors=True) as tmp:
        span_file = Path(tmp) / "span.mp4"
        try:   # (HyperFrames' check samples this span only; its static lint stays project-wide)
            await motion.render_project(source, span_file, fps, "mp4", media_files, None, False, node, tmp, brand=brand,
                                        span=(a, b))
        except motion.MotionError as error:
            return dict(await motion.render_project(source, target, fps, "mp4", media_files, None, False, node, work_dir, brand=brand),
                        whole="the scene could not be rendered alone ({})".format(str(error)[:160]))
        proof = await asyncio.to_thread(_prove_parts, old, span_file, a, b, fps, length)
        if proof:
            return dict(await motion.render_project(source, target, fps, "mp4", media_files, None, False, node, work_dir, brand=brand),
                        whole=proof)
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        joined = Path(tmp) / "joined.mp4"
        await _join(old, span_file, a, b if b < length - 1e-3 else None, joined, tmp)
        proof = await asyncio.to_thread(_prove_join, old, span_file, joined, a, b, fps)
        if proof:
            return dict(await motion.render_project(source, target, fps, "mp4", media_files, None, False, node, work_dir, brand=brand),
                        whole=proof)
        await asyncio.to_thread(shutil.move, str(joined), str(target))
    made = await media.probe(target)
    return {"seconds": made["seconds"], "width": made["width"], "height": made["height"], "files": [target],
            "each": [{"_kind": "video"}],
            "partial": {"scenes": changed, "span": [round(a, 3), round(b, 3)], "rendered_seconds": round(b - a, 3),
                        "of_seconds": round(length, 3)}}


def _prove_parts(old, span_file, a, b, fps, length):
    """Why the span can't be joined without decoding, or "": its stream not the old film's kind (codec, profile, level,
    size, pixels, frame rate, reordering), its decoder settings (the H.264 SPS and PPS) not the same, or its length wrong."""
    mine, theirs = _stream(span_file), _stream(old)
    keys = ("codec_name", "profile", "level", "has_b_frames", "width", "height", "pix_fmt", "r_frame_rate")
    if not mine or any(mine.get(k) != theirs.get(k) for k in keys):
        return "the scene's render isn't the same kind of stream as the film's"
    if _parameter_sets(span_file) != _parameter_sets(old):
        return "the scene's render was encoded with other decoder settings (SPS/PPS) than the film's"
    frames = len(_frames(span_file, fps))
    if frames != round((b - a) * fps):
        return "the scene's render has {} frames, not {}".format(frames, round((b - a) * fps))
    return ""


def _prove_join(old, span_file, joined, a, b, fps):
    """Why the joined film isn't the old film with the span put in, frame by frame (bit for bit outside it, the span's
    own frames inside it), or "" when it is. Frames as coded (_frames): every frame outside the span is the old film's
    own, every frame inside it the new render's."""
    was, part, now = _frames(old, fps), _frames(span_file, fps), _frames(joined, fps)
    fa, fb = round(a * fps), round(b * fps)
    if len(now) != len(was):
        return "the joined film has {} frames, not {}".format(len(now), len(was))
    if now[:fa] != was[:fa] or now[fb:] != was[fb:]:
        return "the joined film's other scenes didn't come out the same, frame by frame"
    if now[fa:fb] != part:
        return "the changed scene didn't come out as rendered"
    return ""


async def _partial_reason(source, old, kept, fps, brand):
    """(changed scenes, a, b, the film's length) when only part of the film needs rendering, else why not (a str)."""
    if kept is None or not (Path(kept) / "index.html").is_file():
        return "the version the film was made from isn't kept"
    if fps not in motion.SPAN_FPS:
        return "a part of a film renders alone only at 24, 25, 30 or 60 fps"
    measured = await media.frame_rate(old)
    if abs(measured - fps) > 0.05:
        return "the film was made at {:g} fps".format(measured)
    changed, why, gpu, hosts = await asyncio.to_thread(_compare_now, source, kept, brand)
    if changed is None:
        return why
    if not changed:
        return "nothing changed in the pages since the film was made"
    if gpu:
        return "the film draws with the graphics card"
    spans = []
    for rel in changed:
        found = hosts.get(rel) or []
        if len(found) != 1:
            return "{} is {} in the film".format(rel, "not placed" if not found else "placed {} times".format(len(found)))
        if found[0] is None:
            return "{} has no time of its own in the film (a number, at the top of index.html)".format(rel)
        spans.append(found[0])
    length = (await media.probe(old))["seconds"]
    keys = await asyncio.to_thread(_keyframes, old)
    a, b = widen(min(s for s, _ in spans), max(e for _, e in spans), keys, length)
    a, b = round(a * fps) / fps, round(b * fps) / fps
    if b - a <= 0 or b - a >= length - 1e-3:
        return "the changed scenes cover the whole film"
    return changed, a, b, length


def _compare_now(source, kept, brand):
    """(changed scenes or None, why, whether it draws with WebGPU, its index's hosts), read off the event loop."""
    with tempfile.TemporaryDirectory(prefix="scene-retouch-") as tmp:
        current = Path(tmp) / "now"
        layers._copy_texts(source, current)
        if brand:
            brands.stage(current, brand)   # as the render stages it (the kept copy has the brand put in, jobs._as_rendered)
        for gone in ("assets", "lib"):
            shutil.rmtree(current / gone, ignore_errors=True)
        changed, why = scenes_changed(current, kept)
    if not changed:
        return changed, why, False, {}
    return changed, why, _draws_with_gpu(source), _hosts((Path(source) / "index.html").read_text(encoding="utf-8", errors="replace"))


def _draws_with_gpu(source):
    """Whether a project mounts a library item that draws with WebGPU (its range would come out blank)."""
    from . import library
    items = library.catalogue()
    return any(items.get(name) is not None and motion.item_uses_gpu(items[name])
               for name in list(library.project_items(source)["items"])[:library.ITEMS_MOST])


class _HostReader(HTMLParser):
    """The scene hosts of index.html (data-composition-src) with their times, and whether a timed element holds them."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.found = [], []

    def handle_starttag(self, tag, attrs):
        given = {k.lower(): v for k, v in attrs}
        if given.get("data-composition-src"):
            timed_above = any("data-start" in a and a.get("data-composition-id") != "main" for _, a in self.stack)
            self.found.append((given["data-composition-src"], given.get("data-start"), given.get("data-duration"), timed_above))
        if tag not in self.VOID:
            self.stack.append((tag, given))

    def handle_startendtag(self, tag, attrs):
        if tag not in self.VOID:
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)
        else:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        for n in range(len(self.stack) - 1, -1, -1):
            if self.stack[n][0] == tag:
                del self.stack[n:]
                return


def _hosts(page):
    """{scene file: [(start, end) or None]}: each place index.html hosts it, its time when it says it in numbers and no
    timed element (other than the root) holds it, else None."""
    reader = _HostReader()
    reader.feed(page)
    reader.close()
    out = {}
    for src, start, duration, nested in reader.found:
        rel = src[2:] if src.startswith("./") else src
        try:
            span = (float(start), float(start) + float(duration))
        except (TypeError, ValueError):
            span = None
        out.setdefault(rel, []).append(None if nested or span is None or span[1] <= span[0] else span)
    return out


def fingerprint(folder):
    """One hash of a project's text files, to tell a film's version from today's project."""
    digest = hashlib.sha256()
    for rel, text in sorted(_text_files(folder).items()):
        digest.update(rel.encode() + b"\0" + text.encode("utf-8", "replace") + b"\0")
    return digest.hexdigest()[:16]
