"""Builds motion/library/items/shader-transition/shaders.js: the transition shaders of HyperFrames' registry (tag
v0.9.22, Apache-2.0) taken out of their demo blocks, so the studio's own shader-transition item can lay them between
the user's two pictures. Each block's demo paints two coloured cards; the item draws the user's pictures instead.

Run once after fetch_motion_library.py (the registry must be there), then pin the item:
    python scripts/build_shader_transition.py
    python scripts/fetch_motion_library.py --only own --write-lock
The output is kept in git; nothing here runs at a render."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLOCKS = ROOT / "motion" / "registry" / "blocks"
OUT = ROOT / "motion" / "library" / "items" / "shader-transition" / "shaders.js"
# The registry's shader transitions that read two scenes (u_from, u_to) by one progress (u_progress), in the order offered.
NAMES = ["cross-warp-morph", "domain-warp-dissolve", "whip-pan", "flash-through-white", "light-leak", "ripple-waves",
         "swirl-vortex", "sdf-iris", "glitch", "chromatic-radial-split", "cinematic-zoom", "ridged-burn", "thermal-distortion",
         "gravitational-lens", "rack-focus"]
STRING = r'"(?:[^"\\\n]|\\.)*"'
HEADER = "H"   # the blocks' own header (precision, varyings, uniforms): the item puts its own first


def pieces(expr, defined):
    """The text of a JS expression of string literals and names joined by +."""
    out = []
    for token in re.findall(STRING + r"|[A-Za-z_$][\w$]*", expr):
        if token.startswith('"'):
            out.append(json.loads(token))
        elif token == HEADER:
            continue
        elif token in defined:
            out.append(defined[token])
        else:
            raise ValueError("unknown name " + token)
    return "".join(out)


def _call_args(text, at):
    """The text between the "(" at `at` and its ")", strings skipped."""
    depth, n = 0, at
    while n < len(text):
        c = text[n]
        if c == '"':
            n = re.compile(STRING).match(text, n).end()
            continue
        depth += {"(": 1, ")": -1}.get(c, 0)
        if depth == 0:
            return text[at + 1:n]
        n += 1
    raise ValueError("unclosed call")


def shader_of(text):
    defined = {}
    for found in re.finditer(r"\bvar\s+([A-Za-z_$][\w$]*)\s*=\s*(?=\")", text):
        end = text.index(";", found.end())
        while text[found.end():end].count('"') % 2:   # a ; inside a string
            end = text.index(";", end + 1)
        try:
            defined[found.group(1)] = pieces(text[found.end():end], defined)
        except ValueError:
            continue
    found = re.search(r"\bvar\s+progTrans\s*=\s*mkProg\(", text)
    if not found:
        raise ValueError("no progTrans")
    glsl = pieces(_call_args(text, found.end() - 1), defined)
    if "u_from" not in glsl or "u_to" not in glsl or "u_progress" not in glsl or "void main" not in glsl:
        raise ValueError("not a two-scene transition")
    return glsl


def main():
    shaders = {}
    for name in NAMES:
        folder = BLOCKS / name
        try:
            item = json.loads((folder / "registry-item.json").read_text(encoding="utf-8"))
            shaders[name] = {"title": item.get("title", name), "glsl": shader_of((folder / (name + ".html")).read_text(encoding="utf-8"))}
        except (OSError, ValueError) as error:
            print("left out", name, error, file=sys.stderr)
    body = json.dumps(shaders, indent=1, ensure_ascii=True)
    OUT.write_text("/* The transition shaders of HyperFrames' registry (github.com/heygen-com/hyperframes, tag v0.9.22, "
                   "Apache-2.0),\n   taken out of their demo blocks by scripts/build_shader_transition.py. Do not edit by hand. */\n"
                   "window.__stShaders = " + body + ";\n", encoding="utf-8", newline="\n")
    print("{} shaders -> {}".format(len(shaders), OUT))


if __name__ == "__main__":
    main()
