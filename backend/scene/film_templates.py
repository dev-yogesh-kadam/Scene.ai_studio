"""Templates of a module (Task 21 Part 5): a finished film kept with the parts the user said may change as HyperFrames
0.9.22 variables, so a sheet can make many versions of it (batch.py).

Keeping one copies the text files of the version that made the film (layers' copy kept beside it, else the project as
it is) into <storage>/motion-templates/<keeper>/<module>/<name>/project/, and binds each part where it is written:

- words ("text"): every element whose own words are exactly these (no child elements) gets data-var-text="<id>";
- a picture or a clip ("picture"): every <img>, <video> or <source> whose src is assets/<that name> gets
  data-var-src="<id>" (its own src stays as the fallback);
- a colour ("colour"): every #rrggbb of it in the styles (<style>, style="", .css) becomes var(--<id>, #rrggbb).

Each is declared in data-composition-variables on index.html's <html> (and on a scene file's own root when it is bound
there), with the film's value as its default. template.json beside the project says what each variable is, the media the
film used (library ids of the module) and how long the film took to render. Words written in a script are not bound
(they are refused, with the words the page has that can be). A module keeps at most TEMPLATES_MOST templates, under the
module's keeper (kit.keeper_of): whoever may use the module uses them, nobody else.

At a render (apply), the row's colours go in as :root custom properties, the scenes' hosts get the row's values in
data-variable-values (HyperFrames gives a scene only its host's values), and every value goes to HyperFrames in a
variables file (--variables-file, --strict-variables): the page reads them with its own bindings. A row's values are
checked first (check_values): an unknown variable, HTML in words, a path or a link as a picture, a picture that isn't
the module's own, all refused.
"""

import html
import json
import re
import shutil
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

from . import pages

ROOT_NAME = "motion-templates"
TEMPLATES_MOST = 20
VARIABLES_MOST = 24
FIND_CHARS = 300          # characters of a part's value as the film has it
TEXT_MOST = 400           # characters of a row's words
SPEC = "template.json"
KINDS = ("text", "picture", "colour")
VAR_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
HEX = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
TEXTS = {".html", ".css", ".js", ".mjs", ".json", ".svg", ".txt", ".md"}
HTMLISH = re.compile(r"[<>]|&#?\w+;|javascript:|\x00", re.IGNORECASE)
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
CLIPS = {".mp4", ".webm", ".mov", ".m4v"}


class TemplateError(ValueError):
    pass


def root(storage, keeper, module):
    return Path(storage) / ROOT_NAME / str(int(keeper)) / str(int(module))


def clean_name(name):
    name = str(name or "").strip()
    if not pages.PART.match(name) or name.startswith(".") or ".." in name:
        raise TemplateError("A template is named with letters, digits, dots, dashes and underscores (\"flat-launch\").")
    return name


def listing(storage, keeper, module):
    """The module's templates: [{"name", "variables": [{"id", "kind", "label", "default"}], "seconds", "size"}]."""
    base = root(storage, keeper, module)
    out = []
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        spec = read(storage, keeper, module, folder.name, quiet=True)
        if spec:
            out.append({"name": spec["name"], "variables": [{k: v[k] for k in ("id", "kind", "label", "default")} for v in spec["variables"]],
                        "seconds": spec.get("seconds"), "size": "{}x{}".format(spec.get("width"), spec.get("height")),
                        "film": spec.get("film")})
    return out


def read(storage, keeper, module, name, quiet=False):
    """A template's spec (template.json) with "folder" and "project" (its files), or None (quiet) / TemplateError."""
    try:
        folder = root(storage, keeper, module) / clean_name(name)
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
        if not (folder / "project" / "index.html").is_file():
            raise ValueError
    except (TemplateError, OSError, ValueError):
        if quiet:
            return None
        raise TemplateError("This module has no template \"{}\". Its templates: {}.".format(
            str(name)[:60], ", ".join(t["name"] for t in listing(storage, keeper, module)) or "none yet"))
    return dict(spec, folder=folder, project=folder / "project")


# ---------------------------------------------------------------------------------------------- finding the parts

class _Leaves(HTMLParser):
    """The elements of a page with no child element, and their words (entities read), with where their start tags are."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"}
    SKIP = {"script", "style", "title", "head", "textarea", "noscript"}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.stack, self.found = [], []
        self.feed(text)
        self.close()

    def _at(self):
        line, col = self.getpos()
        return self.starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        for open_ in self.stack:
            open_["child"] = True
        if tag in self.VOID or raw.endswith("/>"):
            return
        start = self._at()
        self.stack.append({"tag": tag, "start": start, "end": start + len(raw), "raw": raw, "child": False, "text": [],
                           "attrs": dict(attrs)})

    def handle_startendtag(self, tag, attrs):
        for open_ in self.stack:
            open_["child"] = True

    def handle_data(self, data):
        for open_ in self.stack:
            open_["text"].append(data)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                closed = self.stack[i]
                inside_skip = any(o["tag"] in self.SKIP for o in self.stack[:i])
                del self.stack[i:]
                if not closed["child"] and closed["tag"] not in self.SKIP and not inside_skip:
                    self.found.append(dict(closed, words=" ".join("".join(closed["text"]).split()),
                                           ancestors=[(o["tag"], o["attrs"]) for o in self.stack]))
                return


def _words(value):
    return " ".join(str(value or "").split())


def _with_attr(raw, name, value):
    """A start tag with one more attribute, put before its closing > (or />)."""
    end = len(raw) - (2 if raw.endswith("/>") else 1)
    return raw[:end].rstrip() + ' {}="{}"'.format(name, html.escape(value, quote=True)) + raw[end:]


# ---------------------------------------------------------------------------------------------- what colour words sit on

RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
DECL = re.compile(r"(?<![\w-])(color|background-color|background)\s*:\s*([^;]+)", re.IGNORECASE)
COLOUR_VALUE = re.compile(r"var\(\s*--([a-z][a-z0-9_]*)\s*,\s*(#[0-9a-fA-F]{3,6})\s*\)|(#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b)|"
                          r"\b(white|black)\b", re.IGNORECASE)


def _styles(files):
    """[(selector, {"color": value, "background": value})] of the simple rules of every style of the project."""
    css = []
    for rel, text in files.items():
        if rel.endswith(".css"):
            css.append(text)
        elif rel.endswith(".html"):
            css += re.findall(r"<style\b[^>]*>(.*?)</style\s*>", text, re.IGNORECASE | re.DOTALL)
    rules = []
    for block in css:
        for selectors, body in RULE.findall(re.sub(r"/\*.*?\*/", "", block, flags=re.DOTALL)):
            said = {}
            for prop, value in DECL.findall(body):
                said["color" if prop.lower() == "color" else "background"] = value.strip()
            if said:
                for sel in selectors.split(","):
                    rules.append((sel.strip(), said))
    return rules


def _colour(value):
    """{"var": id, "hex": its fallback} or {"hex": #rrggbb} of a CSS colour value, or None when it can't be read."""
    found = COLOUR_VALUE.search(str(value or ""))
    if not found:
        return None
    if found.group(1):
        return {"var": found.group(1), "hex": _hex6(found.group(2))}
    if found.group(3):
        return {"hex": _hex6(found.group(3))}
    return {"hex": "#ffffff" if found.group(4).lower() == "white" else "#000000"}


def _own(tag, attrs, rules, prop):
    """An element's own `prop` (color or background): its style="", then a rule by its id, a class, its tag."""
    inline = {("color" if p.lower() == "color" else "background"): v for p, v in DECL.findall(attrs.get("style") or "")}
    if prop in inline:
        return _colour(inline[prop])
    keys = ["#" + attrs["id"]] if attrs.get("id") else []
    keys += ["." + c for c in (attrs.get("class") or "").split()] + [tag]
    for key in keys:
        for sel, said in reversed(rules):
            if sel == key and prop in said:
                return _colour(said[prop])
    return None


def _sits_on(leaf, rules):
    """{"fg", "bg"} of words: their colour (or the nearest ancestor's) and the nearest background behind them."""
    chain = [(leaf["tag"], leaf["attrs"])] + list(reversed(leaf.get("ancestors") or []))
    fg = next((c for c in (_own(t, a, rules, "color") for t, a in chain) if c), None)
    bg = next((c for c in (_own(t, a, rules, "background") for t, a in chain) if c), None)
    if bg is None:
        bg = next((c for c in (_own(t, {}, rules, "background") for t in ("body", "html")) if c), None)
    return {"fg": fg, "bg": bg} if fg and bg else None


def luminance(hex_colour):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    """WCAG's contrast ratio of two #rrggbb colours (1 to 21)."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def row_contrast(spec, values):
    """[(text variable, its colour, the colour behind it, ratio)] for a row's values (a colour variable's own value, or
    the template's), for every text variable whose colours were read when it was kept."""
    known = {v["id"]: v for v in spec["variables"]}
    pick = lambda c: (values.get(c["var"]) or known.get(c["var"], {}).get("default") or c["hex"]) if c.get("var") else c["hex"]
    out = []
    for var in spec["variables"]:
        on = var.get("on")
        if var["kind"] == "text" and on:
            fg, bg = _hex6(pick(on["fg"])), _hex6(pick(on["bg"]))
            out.append((var["id"], fg, bg, round(contrast(fg, bg), 2)))
    return out


def _bind_text(files, value, var_id, seen=None):
    """data-var-text on every leaf element of the pages whose words are `value`. Returns the files changed; `seen`
    (a list) gets what each bound element sits on (_sits_on)."""
    wanted, changed = _words(value), []
    rules = _styles(files)
    for rel, text in list(files.items()):
        if not rel.endswith(".html"):
            continue
        leaves = [leaf for leaf in _Leaves(text).found if leaf["words"] == wanted]
        if seen is not None:
            seen += [found for found in (_sits_on(leaf, rules) for leaf in leaves) if found]
        for leaf in sorted(leaves, key=lambda l: -l["start"]):
            if "data-var-text" in leaf["attrs"] or "data-var-src" in leaf["attrs"]:
                raise TemplateError("“{}” is a variable already.".format(wanted[:60]))
            if text[leaf["start"]:leaf["end"]] != leaf["raw"]:
                continue
            text = text[:leaf["start"]] + _with_attr(leaf["raw"], "data-var-text", var_id) + text[leaf["end"]:]
        if leaves:
            files[rel] = text
            changed.append(rel)
    return changed


def _texts_shown(files, most=14):
    """Short words of the pages' leaf elements, to say which can be variables."""
    seen = []
    for rel, text in files.items():
        if rel.endswith(".html"):
            for leaf in _Leaves(text).found:
                if 0 < len(leaf["words"]) <= 80 and leaf["words"] not in seen:
                    seen.append(leaf["words"])
    return seen[:most]


def _bind_picture(files, value, var_id):
    """data-var-src on every <img>, <video>, <source> whose src is assets/<name>. Returns (files changed, kinds)."""
    name = re.sub(r"^(?:\./)?assets/", "", str(value or "").strip())
    if not re.match(r"^[A-Za-z0-9][\w.-]{0,120}$", name) or ".." in name:
        raise TemplateError("A picture part is named as the film names it: assets/<its name>.")
    tag = re.compile(r"<(img|video|source)\b[^>]*?(?<![\w-])src\s*=\s*([\"'])(?:\./)?assets/" + re.escape(name) + r"\2[^>]*>", re.IGNORECASE)
    changed, kinds = [], set()
    for rel, text in list(files.items()):
        if not rel.endswith(".html"):
            continue
        found = list(tag.finditer(text))
        for m in reversed(found):
            if re.search(r"data-var-src\s*=", m.group(0), re.IGNORECASE):
                raise TemplateError("assets/{} is a variable already.".format(name))
            kinds.add("picture" if m.group(1).lower() == "img" else "clip")
            text = text[:m.start()] + _with_attr(m.group(0), "data-var-src", var_id) + text[m.end():]
        if found:
            files[rel] = text
            changed.append(rel)
    return changed, kinds, "assets/" + name


def _hex6(value):
    h = str(value).strip().lstrip("#").lower()
    return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h)


def _bind_colour(files, value, var_id):
    """var(--<id>, #rrggbb) for every #rrggbb of `value` in the styles. Returns (files changed, places in scripts)."""
    if not HEX.match(str(value or "").strip()):
        raise TemplateError("A colour part is a #rrggbb colour as the film has it.")
    six = _hex6(value)
    short = "#" + six[1::2] if six[1] == six[2] and six[3] == six[4] and six[5] == six[6] else None
    pattern = re.compile(r"(?<![\w-])(?:{}{})(?![0-9a-fA-F])".format(re.escape(six), "|" + re.escape(short) if short else ""), re.IGNORECASE)
    swap = lambda css: pattern.sub("var(--{}, {})".format(var_id, six), css)
    changed, in_scripts = [], 0
    for rel, text in list(files.items()):
        suffix = Path(rel).suffix.lower()
        if suffix == ".css":
            new = swap(text)
        elif suffix == ".html":
            new = re.sub(r"(<style\b[^>]*>)(.*?)(</style\s*>)", lambda m: m.group(1) + swap(m.group(2)) + m.group(3), text,
                         flags=re.IGNORECASE | re.DOTALL)
            new = re.sub(r"""((?<![\w-])style\s*=\s*")([^"]*)(")""", lambda m: m.group(1) + swap(m.group(2)) + m.group(3), new, flags=re.IGNORECASE)
            new = re.sub(r"""((?<![\w-])style\s*=\s*')([^']*)(')""", lambda m: m.group(1) + swap(m.group(2)) + m.group(3), new, flags=re.IGNORECASE)
            in_scripts += sum(len(pattern.findall(m.group(1))) for m in re.finditer(r"<script\b[^>]*>(.*?)</script\s*>", text, re.IGNORECASE | re.DOTALL))
        elif suffix in (".js", ".mjs"):
            in_scripts += len(pattern.findall(text))
            continue
        else:
            continue
        if new != text:
            files[rel] = new
            changed.append(rel)
    return changed, in_scripts


ROOT_HTML = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
ROOT_COMP = re.compile(r"<[a-zA-Z][\w-]*\b[^>]*\bdata-composition-id\s*=\s*[\"'][^\"']+[\"'][^>]*>", re.IGNORECASE)
DECLARED = re.compile(r"""\sdata-composition-variables\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def _declare(text, declarations):
    """`text` (a page) with these variables declared on its <html> (or its first composition root), merged with what it
    declares already. Raises TemplateError when an id is declared there as something else."""
    found = ROOT_HTML.search(text) or ROOT_COMP.search(text)
    if not found:
        raise TemplateError("The page has no <html> or composition root to declare its variables on.")
    tag = found.group(0)
    have = DECLARED.search(tag)
    before = []
    if have:
        try:
            before = json.loads(html.unescape(have.group(1) if have.group(1) is not None else have.group(2)))
        except ValueError:
            raise TemplateError("The page's own data-composition-variables can't be read.")
        tag = tag[:have.start()] + tag[have.end():]
    ids = {d.get("id") for d in before if isinstance(d, dict)}
    merged = list(before)
    for d in declarations:
        if d["id"] in ids:
            raise TemplateError("The page has a variable \"{}\" of its own already: give this part another id.".format(d["id"]))
        merged.append(d)
    return text[:found.start()] + _with_attr(tag, "data-composition-variables", json.dumps(merged, ensure_ascii=False)) + text[found.end():]


def _texts_of(folder):
    out = {}
    for path in sorted(Path(folder).rglob("*")):
        rel = path.relative_to(folder)
        if (path.is_file() and not path.is_symlink() and path.suffix.lower() in TEXTS
                and rel.parts[0] not in (".hyperframes", "renders", "lib") and rel.name != "second-opinion.md"):
            out[rel.as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return out


def keep(storage, keeper, module, name, source, parts, film, media, size, render_seconds=0, by=0):
    """Keep a finished film's project (`source`: the folder of the version that made it) as template `name` of the module,
    with `parts` [{"id", "kind": text | picture | colour, "value": as the film has it, "label"?}] as its variables.
    media: [{"name", "item"}] the film was rendered with; size: (width, height, seconds, fps). Returns the spec.
    Raises TemplateError with what is wrong (nothing is kept then)."""
    name = clean_name(name)
    base = root(storage, keeper, module)
    if not (Path(source) / "index.html").is_file():
        raise TemplateError("The film's project is gone, so it can't be kept as a template.")
    if not (base / name).is_dir() and base.is_dir() and len([p for p in base.iterdir() if p.is_dir()]) >= TEMPLATES_MOST:
        raise TemplateError("A module keeps at most {} templates: remove one first.".format(TEMPLATES_MOST))
    if not isinstance(parts, list) or not 1 <= len(parts) <= VARIABLES_MOST:
        raise TemplateError("parts is a list of 1 to {} {{\"id\", \"kind\", \"value\"}}: the parts the user said may change.".format(VARIABLES_MOST))
    files = _texts_of(source)
    variables, notes, by_file, sits = [], [], {}, {}
    for part in parts:
        if not isinstance(part, dict):
            raise TemplateError("Each part is {\"id\", \"kind\", \"value\", \"label\"?}.")
        var_id, kind, value = str(part.get("id") or "").strip(), part.get("kind"), part.get("value")
        if not VAR_ID.match(var_id) or var_id in {v["id"] for v in variables}:
            raise TemplateError("Each part has an id of its own: lower-case letters, digits and _ (\"price\").")
        if kind not in KINDS:
            raise TemplateError("A part's kind is text, picture or colour.")
        if not isinstance(value, str) or not value.strip() or len(value) > FIND_CHARS:
            raise TemplateError("{}: value is the part as the film has it (its words, assets/<picture>, or #rrggbb).".format(var_id))
        label = _words(part.get("label") or var_id.replace("_", " "))[:40]
        if HTMLISH.search(label):
            raise TemplateError("A label is plain words.")
        if kind == "text":
            sits[var_id] = []
            changed = _bind_text(files, value, var_id, sits[var_id])
            if not changed:
                shown = _texts_shown(files)
                raise TemplateError("“{}” isn't the words of an element of the film's pages (words in a script can't be a "
                                    "variable). Words that can: {}.".format(_words(value)[:80], "; ".join("“{}”".format(w) for w in shown) or "none"))
            declared = {"id": var_id, "type": "string", "label": label, "default": _words(value)}
        elif kind == "picture":
            changed, kinds, src = _bind_picture(files, value, var_id)
            if not changed:
                raise TemplateError("{} isn't the src of a picture or clip in the film's pages.".format(value[:80]))
            if len(kinds) > 1:
                raise TemplateError("{} is a picture in one place and a clip in another: keep it as it is.".format(src))
            kind = kinds.pop()
            declared = {"id": var_id, "type": "string", "label": label, "default": src}
        else:
            changed, in_scripts = _bind_colour(files, value, var_id)
            if not changed:
                raise TemplateError("{} isn't a colour of the film's styles.".format(value[:20]))
            if in_scripts:
                notes.append("{} is also written in a script {} time{}: those stay as they are.".format(
                    _hex6(value), in_scripts, "" if in_scripts == 1 else "s"))
            declared = {"id": var_id, "type": "color", "label": label, "default": _hex6(value)}
        variables.append({"id": var_id, "kind": kind, "label": label, "default": declared["default"], "files": changed,
                          "declared": declared})
        for rel in changed:
            by_file.setdefault(rel, []).append(declared)
    colour_ids = {v["id"] for v in variables if v["kind"] == "colour"}
    rules = _styles(files)
    for v in variables:   # read again now that colours are variables: var(--ground, #1e3a5f) says which variable it is
        if v["kind"] == "text":
            found = []
            for rel in v["files"]:
                found += [f for f in (_sits_on(leaf, rules) for leaf in _Leaves(files[rel]).found
                                      if 'data-var-text="{}"'.format(v["id"]) in leaf["raw"]) if f]
            on = found[0] if found else None
            if on:
                on = {k: ({"var": c["var"], "hex": c["hex"]} if c.get("var") in colour_ids else {"hex": c["hex"]}) for k, c in on.items()}
            v["on"] = on
    files["index.html"] = _declare(files["index.html"], [v["declared"] for v in variables])
    for rel, declared in by_file.items():
        if rel != "index.html":
            files[rel] = _declare(files[rel], declared)
    width, height, seconds, fps = size
    spec = {"name": name, "film": film, "made": round(time.time()), "by": int(by or 0), "width": width, "height": height,
            "seconds": seconds, "fps": fps, "render_seconds": render_seconds,
            "variables": [{k: v[k] for k in ("id", "kind", "label", "default", "files", "on") if k in v} for v in variables],
            "media": [{"name": m["name"], "item": m["item"]} for m in media or []], "notes": notes}
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / name
        for rel, text in files.items():
            (work / "project" / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / "project" / rel).write_text(text, encoding="utf-8", newline="\n")
        (work / SPEC).write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(base / name, ignore_errors=True)
        shutil.move(str(work), str(base / name))
    return dict(spec, folder=base / name, project=base / name / "project")


def remove(storage, keeper, module, name):
    folder = root(storage, keeper, module) / clean_name(name)
    if not folder.is_dir():
        raise TemplateError("This module has no template \"{}\".".format(name))
    shutil.rmtree(folder)


# ---------------------------------------------------------------------------------------------- a row's values

def media_name(var_id, item_id, suffix):
    return "v-{}-{}{}".format(var_id.replace("_", "-")[:24], int(item_id), suffix.lower())


def check_values(spec, values, find_item):
    """A row's values for a template, checked: ({id: value as HyperFrames is given it}, [{"name", "item"}] the media it
    adds). find_item(said, kind) -> a library row of the module ({"id", "kind", "filename", "name"}) or None: a picture is
    named by its library id ("12", 12, "#12") or its name in the module, reached through the module's access check.
    Raises TemplateError with every problem: an unknown variable, HTML in words, a path or a link, a picture that isn't
    the module's, a colour that isn't #rrggbb."""
    if not isinstance(values, dict):
        raise TemplateError("A row's values are an object of variable: value.")
    known = {v["id"]: v for v in spec["variables"]}
    out, media, problems = {}, [], []
    for key, value in values.items():
        var = known.get(str(key))
        if var is None:
            problems.append("{} is not a variable of {} (its variables: {})".format(str(key)[:40], spec["name"], ", ".join(known)))
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            continue   # the template's own value
        if var["kind"] == "text":
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                problems.append("{} is words".format(key))
                continue
            value = _words(value)
            if len(value) > TEXT_MOST:
                problems.append("{} is at most {} characters".format(key, TEXT_MOST))
            elif HTMLISH.search(value):
                problems.append("{} is plain words: no HTML, no < or >".format(key))
            else:
                out[key] = value
        elif var["kind"] == "colour":
            if not isinstance(value, str) or not HEX.match(value.strip()):
                problems.append("{} is a colour: #rrggbb".format(key))
            else:
                out[key] = _hex6(value)
        else:
            said = str(value).strip()
            if re.search(r"[/\\:]|^[.~]|^\w+://", said) or "%2f" in said.lower() or "%5c" in said.lower():
                problems.append("{}: “{}” is a path or a link; give a picture of this module by its library id or name".format(key, said[:60]))
                continue
            row = find_item(said, "image" if var["kind"] == "picture" else "video")
            if row is None:
                problems.append("{}: “{}” is not a {} of this module".format(key, said[:60], "picture" if var["kind"] == "picture" else "clip"))
                continue
            suffix = Path(row["filename"]).suffix.lower()
            if suffix not in (PICTURES if var["kind"] == "picture" else CLIPS):
                problems.append("{}: “{}” is not a {} file".format(key, said[:60], var["kind"]))
                continue
            name = media_name(key, row["id"], suffix)
            out[key] = "assets/" + name
            media.append({"name": name, "item": row["id"]})
    if problems:
        raise TemplateError("; ".join(problems) + ".")
    return out, media


# ---------------------------------------------------------------------------------------------- at the render

def apply(project, spec, values, folder):
    """A row's checked values put in a staged copy of the template: its colours as :root custom properties first in
    index.html's head, each scene's host given the values of the variables bound in that scene, and a variables file
    for HyperFrames written in `folder` (outside the project). Returns that file's path."""
    project = Path(project)
    known = {v["id"]: v for v in spec["variables"]}
    values = {k: v for k, v in (values or {}).items() if k in known}
    colours = {k: v for k, v in values.items() if known[k]["kind"] == "colour" and HEX.match(v)}
    index = project / "index.html"
    page = index.read_text(encoding="utf-8", errors="replace")
    if colours:
        block = "<style data-studio-vars>:root{{{}}}</style>".format(";".join("--{}:{}".format(k, v) for k, v in colours.items()))
        page = re.sub(r"<style data-studio-vars>.*?</style>", "", page, flags=re.DOTALL)
        from .brand import first_in_head
        page = first_in_head(page, block)
        index.write_text(page, encoding="utf-8")
    scenes = {}
    for key, value in values.items():
        for rel in known[key]["files"]:
            if rel != "index.html":
                scenes.setdefault(rel, {})[key] = value
    for path in sorted(project.rglob("*.html")):
        if path.relative_to(project).parts[0] == "lib" or not scenes:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")

        def host(m):
            src = m.group(2)
            given = scenes.get(src[2:] if src.startswith("./") else src)
            if not given:
                return m.group(0)
            tag = m.group(0)
            have = re.search(r"""\sdata-variable-values\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.IGNORECASE)
            before = {}
            if have:
                try:
                    before = json.loads(html.unescape(have.group(1) if have.group(1) is not None else have.group(2)))
                except ValueError:
                    before = {}
                tag = tag[:have.start()] + tag[have.end():]
            return _with_attr(tag, "data-variable-values", json.dumps(dict(before if isinstance(before, dict) else {}, **given),
                                                                      ensure_ascii=False))
        new = re.sub(r"""<[a-zA-Z][\w-]*\b[^>]*\bdata-composition-src\s*=\s*(["'])([^"']+)\1[^>]*>""", host, text)
        if new != text:
            path.write_text(new, encoding="utf-8")
    out = Path(folder) / "variables.json"
    out.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    return out


def read_folder(project_dir):
    """The spec of the template whose project is `project_dir` (a batch row's job names its folder)."""
    folder = Path(project_dir).parent
    try:
        spec = json.loads((folder / SPEC).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise TemplateError("The template this video was made from is gone.")
    return dict(spec, folder=folder, project=Path(project_dir))


def bake(project, spec, values):
    """A row's values written into a copy of the template for good (the version kept beside its film, for its Premiere
    layers, which render the page with no variables file): apply()'s colours and scene hosts, and each declared default
    made the row's value, so HyperFrames' own bindings draw the row's words, pictures and colours."""
    project = Path(project)
    known = {v["id"] for v in spec["variables"]}
    values = {k: v for k, v in (values or {}).items() if k in known}
    with tempfile.TemporaryDirectory() as tmp:
        apply(project, spec, values, tmp)
    for path in sorted(project.rglob("*.html")):
        if path.relative_to(project).parts[0] == "lib":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")

        def default(m):
            raw = m.group(1) if m.group(1) is not None else m.group(2)
            try:
                declared = json.loads(html.unescape(raw))
            except ValueError:
                return m.group(0)
            for d in declared if isinstance(declared, list) else []:
                if isinstance(d, dict) and d.get("id") in values:
                    d["default"] = values[d["id"]]
            return ' data-composition-variables="{}"'.format(html.escape(json.dumps(declared, ensure_ascii=False), quote=True))
        new = DECLARED.sub(default, text)
        if new != text:
            path.write_text(new, encoding="utf-8")
