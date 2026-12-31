"""The fonts a motion page may name, from copies on this machine (Task 21, after Release A): nothing is fetched from Google
Fonts while a film renders. scripts/fetch_motion_library.py puts each family's npm package (Fontsource, OFL-1.1) in
motion/vendor/<package>@<version>/ once, every file checked against motion/library.lock.json (its Latin, Latin
Extended, "extra" symbols and emoji files only: Devanagari has its own three families, library.DEVANAGARI_FONTS).

At a render, stage() finds the families a project's pages and styles name (font-family, and the families of a Google
Fonts <link> or @import), copies the files of those that are here into lib/fonts/, and puts their @font-face rules in
index.html's head, so HyperFrames finds every face it needs in the page and fetches none. A Google Fonts link whose
families are all here is taken out (its faces are the local ones); a link to a family that isn't here is left, and
motion.offline_check then refuses the film with the family's name: the policy and the checks allow no font site any
more. A family named only in CSS that isn't here falls back to HyperFrames' own bundled fonts (no download: every
HyperFrames step runs with its downloads sent to a dead proxy).
"""

import html
import json
import re
import shutil
from pathlib import Path

# (family as pages name it, Fontsource package, version). All OFL-1.1. Keep in step with the lock (fetch_motion_library.py).
FAMILIES = [
    # sans
    ("Inter", "@fontsource/inter", "6.0.0"), ("Inter Tight", "@fontsource/inter-tight", "6.0.0"),
    ("Montserrat", "@fontsource/montserrat", "6.0.0"), ("Poppins", "@fontsource/poppins", "6.0.0"),
    ("Outfit", "@fontsource/outfit", "6.0.0"), ("Nunito", "@fontsource/nunito", "6.0.0"),
    ("Roboto", "@fontsource/roboto", "6.0.0"), ("Open Sans", "@fontsource/open-sans", "6.0.0"),
    ("Lato", "@fontsource/lato", "6.0.0"), ("DM Sans", "@fontsource/dm-sans", "6.0.0"),
    ("Space Grotesk", "@fontsource/space-grotesk", "6.0.0"), ("Manrope", "@fontsource/manrope", "6.0.0"),
    ("Plus Jakarta Sans", "@fontsource/plus-jakarta-sans", "6.0.0"), ("Sora", "@fontsource/sora", "6.0.0"),
    ("Figtree", "@fontsource/figtree", "6.0.0"), ("Work Sans", "@fontsource/work-sans", "6.0.0"),
    ("Karla", "@fontsource/karla", "6.0.0"), ("Rubik", "@fontsource/rubik", "6.0.0"),
    ("Raleway", "@fontsource/raleway", "6.0.0"), ("Barlow", "@fontsource/barlow", "6.0.0"),
    ("Barlow Condensed", "@fontsource/barlow-condensed", "6.0.0"), ("Archivo", "@fontsource/archivo", "6.0.0"),
    ("Archivo Black", "@fontsource/archivo-black", "6.0.0"), ("Libre Franklin", "@fontsource/libre-franklin", "6.0.0"),
    ("IBM Plex Sans", "@fontsource/ibm-plex-sans", "6.0.0"), ("Jost", "@fontsource/jost", "6.0.0"),
    ("Gabarito", "@fontsource/gabarito", "6.0.0"), ("Alan Sans", "@fontsource/alan-sans", "6.0.0"),
    ("Syne", "@fontsource/syne", "6.0.0"), ("Unbounded", "@fontsource/unbounded", "6.0.0"),
    ("Lexend", "@fontsource/lexend", "6.0.0"), ("Geist", "@fontsource/geist", "6.0.0"),
    # display
    ("Bebas Neue", "@fontsource/bebas-neue", "6.0.0"), ("Anton", "@fontsource/anton", "6.0.0"),
    ("Oswald", "@fontsource/oswald", "6.0.0"), ("League Gothic", "@fontsource/league-gothic", "6.0.0"),
    ("Big Shoulders Display", "@fontsource/big-shoulders-display", "6.0.0"), ("Teko", "@fontsource/teko", "6.0.0"),
    ("Abril Fatface", "@fontsource/abril-fatface", "6.0.0"), ("DM Serif Display", "@fontsource/dm-serif-display", "6.0.0"),
    ("Fraunces", "@fontsource/fraunces", "6.0.0"),
    # serif
    ("Playfair Display", "@fontsource/playfair-display", "6.0.0"), ("EB Garamond", "@fontsource/eb-garamond", "6.0.0"),
    ("Cormorant Garamond", "@fontsource/cormorant-garamond", "6.0.0"),
    ("Libre Baskerville", "@fontsource/libre-baskerville", "6.0.0"),
    ("Instrument Serif", "@fontsource/instrument-serif", "6.0.0"), ("Gelasio", "@fontsource/gelasio", "6.0.0"),
    ("Lora", "@fontsource/lora", "6.0.0"), ("Merriweather", "@fontsource/merriweather", "6.0.0"),
    ("Source Serif 4", "@fontsource/source-serif-4", "6.0.0"), ("Rozha One", "@fontsource/rozha-one", "6.0.0"),
    # mono
    ("Space Mono", "@fontsource/space-mono", "6.0.0"), ("JetBrains Mono", "@fontsource/jetbrains-mono", "6.0.0"),
    ("IBM Plex Mono", "@fontsource/ibm-plex-mono", "6.0.0"), ("Source Code Pro", "@fontsource/source-code-pro", "6.0.0"),
    ("DM Mono", "@fontsource/dm-mono", "6.0.0"),
    # emoji (the caption items that pop emoji)
    ("Noto Color Emoji", "@fontsource/noto-color-emoji", "6.0.0"),
]
SUBSETS = ("latin", "latin-ext", "extra", "emoji")   # the subsets kept of each package
KEEP = re.compile(r"^files/[a-z0-9-]+-(?:{})-\d{{3}}-(?:normal|italic)\.woff2$|^[\w-]+\.css$".format("|".join(re.escape(s) for s in SUBSETS)))
# Variable families vendored with the library's packages (fetch_motion_library.py PACKAGES, not FAMILIES): one file
# each and no CSS, so their faces are said here. Roboto Flex: the offered item variable-axis-type names it on Google
# Fonts with its weight, width and optical size axes; Fontsource's "standard" file holds those axes.
VARIABLE = {"Roboto Flex": ("@fontsource-variable/roboto-flex", "5.2.8",
                            [{"style": "normal", "weight": "100 1000", "stretch": "25% 151%",
                              "file": "files/roboto-flex-latin-standard-normal.woff2", "range": ""}])}
FAMILY_OF = {f.lower(): (f, package, version) for f, package, version in
             FAMILIES + [(f, package, version) for f, (package, version, _) in VARIABLE.items()]}
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "emoji", "math", "fangsong", "inherit", "initial",
           "unset", "revert", "revert-layer", "-apple-system", "blinkmacsystemfont"}


def vendor_dir():
    from .library import VENDOR_DIR
    return VENDOR_DIR


def package_dir(package, version):
    return vendor_dir() / "{}@{}".format(package, version)


FACE = re.compile(r"@font-face\s*\{([^}]*)\}", re.IGNORECASE)


def faces(family):
    """[{"style", "weight", "file", "range"}] of one family here (from its package's own CSS), only the files kept."""
    name, package, version = FAMILY_OF[family.lower()]
    folder = package_dir(package, version)
    if name in VARIABLE:
        return [dict(face) for face in VARIABLE[name][2] if (folder / face["file"]).is_file()]
    found, seen = [], set()
    for css in sorted(folder.glob("*.css")) if folder.is_dir() else []:
        for block in FACE.finditer(css.read_text(encoding="utf-8", errors="replace")):
            text = block.group(1)
            src = re.search(r"url\(\s*['\"]?\./(files/[\w.-]+\.woff2)", text)
            if not src or src.group(1) in seen or not (folder / src.group(1)).is_file():
                continue
            seen.add(src.group(1))
            style = re.search(r"font-style:\s*(\w+)", text)
            weight = re.search(r"font-weight:\s*([\d ]+)", text)
            unicode = re.search(r"unicode-range:\s*([^;]+)", text)
            found.append({"style": style.group(1) if style else "normal", "weight": weight.group(1).strip() if weight else "400",
                          "file": src.group(1), "range": unicode.group(1).strip() if unicode else ""})
    return found


def here():
    """The families whose files are here (fetched), by their names."""
    return [f for f, (_, package, version) in ((f, FAMILY_OF[f.lower()]) for f, _, _ in FAMILIES + [(v, 0, 0) for v in VARIABLE])
            if package_dir(package, version).is_dir()]


FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;}{<>]+)", re.IGNORECASE)
FONT_SHORTHAND = re.compile(r"(?<![\w-])font\s*:\s*([^;}{<>]+)", re.IGNORECASE)
STYLE_OPEN = re.compile(r"<style\b[^<>]*>", re.IGNORECASE)
STYLE_ATTR = re.compile(r"""(?<![\w-])style\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
SIZE = re.compile(r"(?<![\w-])\d*\.?\d+(?:px|pt|em|rem|%|vw|vh|vmin|vmax|ch|ex)(?:\s*/\s*[\w.%-]+)?(?![\w-])", re.IGNORECASE)
JS_FAMILY = re.compile(r"fontFamily\s*[:=]\s*[\"'`]([^\"'`]+)[\"'`]")
# Every pattern here reads in linear time: a tag's attributes stop at the next "<" (a <link> holding a "<" is not one of
# these, so it stays and is refused as a link to the web), and nothing runs on to the end of the page from each match.
GOOGLE_LINK = re.compile(r"""<link\b[^<>]*\bhref\s*=\s*["']((?:https?:)?//fonts\.(?:googleapis|gstatic)\.com/[^"'<>]*)["'][^<>]*>""",
                         re.IGNORECASE)
# @import of a Google Fonts stylesheet, to its ";" with any media query: url("..."), url('...'), url(...) (whose URL
# may hold ";" itself: family=Inter:wght@400;700, so it runs to the ")"), "..." or '...'.
_GOOGLE = r"(?:https?:)?//fonts\.googleapis\.com/"
GOOGLE_IMPORT = re.compile(r"""@import\s+(?:url\(\s*(?:"({g}[^"]{{0,2000}})"|'({g}[^']{{0,2000}})'|({g}[^"'()\s]{{0,2000}}))\s*\)|"""
                           r""""({g}[^"]{{0,2000}})"|'({g}[^']{{0,2000}})')[^;{{}}<>]{{0,200}};?""".format(g=_GOOGLE), re.IGNORECASE)
# A <link rel="preconnect"> or rel="dns-prefetch" to a font host itself (Google's own embed snippet has two): it loads
# nothing, and stage() takes it out before the render, so the checks read the page without it (without_hints).
LINK_TAG = re.compile(r"<link\b[^<>]*>", re.IGNORECASE)
HINT_REL = re.compile(r"""(?<![\w-])rel\s*=\s*["']?\s*(?:preconnect|dns-prefetch)(?:\s+(?:preconnect|dns-prefetch))*\s*["']?(?=[\s/>])""",
                      re.IGNORECASE)
FONT_HOST = re.compile(r"""(?<![\w-])href\s*=\s*["'](?:https?:)?//fonts\.(?:googleapis|gstatic)\.com/?["']""", re.IGNORECASE)


def _is_hint(tag):
    return bool(HINT_REL.search(tag) and FONT_HOST.search(tag))


def without_hints(text):
    """`text` without its preconnect and dns-prefetch links to the font hosts (what stage() takes out)."""
    return LINK_TAG.sub(lambda m: "" if _is_hint(m.group(0)) else m.group(0), text or "")


def _style_blocks(text):
    """What is inside each <style>...</style> of a page, found in linear time."""
    low, at, found = text.lower(), 0, []
    while True:
        opened = STYLE_OPEN.search(text, at)
        if not opened:
            return found
        closed = low.find("</style", opened.end())
        if closed < 0:   # no "</style" after it: no later block closes either
            return found
        found.append(text[opened.end():closed])
        at = closed + 7


def _split_families(value):
    out = []
    for part in html.unescape(value).split(","):
        name = part.strip().strip("'\"").strip()
        if name and not name.lower().startswith("var(") and name.lower() not in GENERIC:
            out.append(name)
    return out


def named_in(text):
    """The font families a page or a style names: in font-family (CSS, inline styles), the font shorthand, a script's
    fontFamily, and Google Fonts links and @imports. In the order found, without repeats (lower case kept as written)."""
    names = []
    text = text or ""
    # the CSS: <style> blocks and style="" attributes of a page (a stylesheet is all CSS), each read on its own so a
    # quote that closes an attribute never runs into the next one
    css = _style_blocks(text) + [html.unescape(m.group(1) if m.group(1) is not None else m.group(2))
                                                              for m in STYLE_ATTR.finditer(text)]
    if not re.search(r"<[a-zA-Z!]", text):
        css.append(text)
    for part in css:
        for found in FONT_FAMILY.finditer(part):
            names += _split_families(found.group(1))
        for found in FONT_SHORTHAND.finditer(part):   # font: 700 48px/1.1 "Anton", sans-serif
            sizes = list(SIZE.finditer(found.group(1)))
            if sizes:
                names += _split_families(found.group(1)[sizes[-1].end():])
    for found in JS_FAMILY.finditer(text):
        names += _split_families(found.group(1))
    for url in google_links(text):
        names += link_families(url)
    return list(dict.fromkeys(names))


def google_links(text):
    return [m.group(1) for m in GOOGLE_LINK.finditer(text or "")] + [_url(m) for m in GOOGLE_IMPORT.finditer(text or "")]


def _url(found):
    """The URL of a GOOGLE_IMPORT match, whichever way it was quoted."""
    return next(g for g in found.groups() if g)


def link_families(url):
    """The families a Google Fonts CSS link asks for (css and css2 forms)."""
    families = []
    for value in re.findall(r"[?&]family=([^&]+)", html.unescape(url)):
        for one in value.split("|"):
            families.append(re.sub(r"\+", " ", one.split(":")[0]).replace("%20", " ").strip())
    return [f for f in families if f]


def css_for(families, prefix="lib/fonts"):
    """The @font-face rules of these families (here), their files under `prefix`, and [(package folder, file)] to copy."""
    rules, files = [], []
    for family in families:
        name, package, version = FAMILY_OF[family.lower()]
        folder = package_dir(package, version)
        for face in faces(name):
            target = "{}/{}/{}".format(prefix, folder.name.replace("@fontsource/", "").replace("/", "_"), Path(face["file"]).name)
            files.append((folder / face["file"], target))
            rules.append("@font-face{{font-family:\"{}\";font-style:{};font-weight:{};{}font-display:block;src:url(\"{}\") format(\"woff2\");"
                         "{}}}".format(name, face["style"], face["weight"],
                                       "font-stretch:{};".format(face["stretch"]) if face.get("stretch") else "", target,
                                       "unicode-range:{};".format(face["range"]) if face["range"] else ""))
    return "\n".join(rules), files


OPTIONS_OPEN = re.compile(r"<style\b[^<>]*\bdata-font-options\b[^<>]*>", re.IGNORECASE)
VARIABLE_VALUES = re.compile(r"""\bdata-variable-values\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


OPTION_RULE = re.compile(r"[^{}]+\{[^{}]*\}")


def _option_blocks(text, keep=None):
    """(text without its <style data-font-options> blocks, [what those blocks hold], text with each block's rules
    commented out but those whose families are all in `keep`), found in linear time. A rule is kept in a comment, not
    taken out, so a later stage (a template row's values put in after it) can still find it; HyperFrames' check reads
    no family in a comment, so an unstaged choice is not an error there."""
    low, at, kept, options, rewritten = text.lower(), 0, [], [], []
    while True:
        opened = OPTIONS_OPEN.search(text, at)
        closed = low.find("</style", opened.end()) if opened else -1
        if closed < 0:
            kept.append(text[at:])
            rewritten.append(text[at:])
            return "".join(kept), options, "".join(rewritten)
        block = text[opened.end():closed]
        options.append(block)
        if keep is not None:
            rules = [r.strip() for r in OPTION_RULE.findall(block.replace("/*", " ").replace("*/", " "))]
            block = "\n" + "\n".join(r if all(n.lower() in keep for n in named_in(r)) else "/* {} */".format(r)
                                     for r in rules) + "\n"
        ends = low.find(">", closed)
        ends = len(text) if ends < 0 else ends + 1
        kept.append(text[at:opened.start()])
        rewritten.append(text[at:opened.end()] + block + text[closed:ends])
        at = ends


def _strings(value):
    if isinstance(value, str):
        yield value.strip().lower()
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def chosen_values(texts):
    """Every string value given to the project's mounted items (their hosts' data-variable-values, where a template
    row's values go too: film_templates.apply), in lower case."""
    found = set()
    for text in texts:
        for m in VARIABLE_VALUES.finditer(text):
            try:
                found.update(_strings(json.loads(html.unescape(m.group(1) if m.group(1) is not None else m.group(2)))))
            except ValueError:
                continue
    return found


def stage(project, words=None):
    """Put the local fonts a staged project names in it (lib/fonts/ and @font-face rules first in index.html's head)
    and take out the Google Fonts links and @imports whose families are all here. Returns the families named that
    aren't here ([] when every one is). Safe to run again.
    A family named only in a <style data-font-options> block (an item's font choices, each a class its script picks
    from a variable) is staged only when a value given to the project's items names it: HyperFrames puts every staged
    face in the page as a data URI, and six families of faces made one 4 s logo item render ~10 s longer (F4)."""
    project = Path(project)
    pages = [p for p in project.rglob("*") if p.is_file() and p.suffix.lower() in (".html", ".css")
             and p.relative_to(project).parts[0] != "lib"]
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in pages}
    plain, options = [], []
    for text in texts.values():
        kept, held, _ = _option_blocks(text)
        plain.append(kept)
        options += held
    named = list(dict.fromkeys(n for text in [words or "", *plain] for n in named_in(text)))
    if options:
        given = chosen_values(texts.values())
        named += [n for n in dict.fromkeys(n for block in options for n in named_in(block))
                  if n.lower() in given and n not in named]
    local = [n for n in named if n.lower() in FAMILY_OF and package_dir(*FAMILY_OF[n.lower()][1:]).is_dir()]
    missing = [n for n in named if n not in local]
    covered = {n.lower() for n in local}
    for page, text in texts.items():   # a Google link (or @import) whose families are all here: the local faces stand in
        changed = without_hints(_option_blocks(text, covered)[2] if options else text)
        changed = GOOGLE_LINK.sub(lambda m: "" if _all_here(m.group(1), covered) else m.group(0), changed)
        changed = GOOGLE_IMPORT.sub(lambda m: "" if _all_here(_url(m), covered) else m.group(0), changed)
        if changed != text:
            page.write_text(changed, encoding="utf-8")
    index = project / "index.html"
    if local and index.is_file():
        rules, files = css_for(dict.fromkeys(FAMILY_OF[n.lower()][0] for n in local))
        for source, target in files:
            out = project / target
            out.parent.mkdir(parents=True, exist_ok=True)
            if not out.is_file():
                shutil.copyfile(source, out)
        page = index.read_text(encoding="utf-8", errors="replace")
        block = "<style data-studio-fonts>\n{}\n</style>".format(rules)
        page = re.sub(r"<style data-studio-fonts>.*?</style>", "", page, flags=re.DOTALL)
        page = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + block, page, count=1, flags=re.IGNORECASE) \
            if re.search(r"<head[^>]*>", page, re.IGNORECASE) else block + page
        index.write_text(page, encoding="utf-8")
    return missing


def link_problem(url, tag=""):
    """Why a Google Fonts link can't be used ("" when every family it asks for is here: its faces are put in locally).
    tag: the <link> it is in, when known: a preconnect or dns-prefetch to the bare font host is fine, as stage() takes
    it out before the render (the checks read pages through without_hints, so they never see one)."""
    if tag and _is_hint(tag):
        return ""
    if re.match(r"^(?:https?:)?//fonts\.gstatic\.com", url or "", re.IGNORECASE):
        return "{} is a font file on the web: name the family instead (fonts here: {})".format(url[:100], listed())
    families = link_families(url)
    missing = [f for f in families if not (f.lower() in FAMILY_OF and package_dir(*FAMILY_OF[f.lower()][1:]).is_dir())]
    if not families:
        return "{} names no font family".format(url[:100])
    if missing:
        return "the font{} {} {} not on this studio and nothing is fetched from the web: use one of {}".format(
            "s" if len(missing) > 1 else "", ", ".join(missing), "are" if len(missing) > 1 else "is", listed())
    return ""


def _all_here(url, covered):
    families = link_families(url)
    return bool(families) and all(f.lower() in covered for f in families)


def listed():
    """The families here, as one line for the agent's guides."""
    return ", ".join(here())
