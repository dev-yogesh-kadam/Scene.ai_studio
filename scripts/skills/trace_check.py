"""Checks every skill file in this folder before it goes live.

    python tools/trace_check.py                      names, tool names, owner and mark
    python tools/trace_check.py --sources DIR [DIR]  also: sentences copied word for word from source folders

It prints "clean" and exits 0 when nothing is found. It reads files only and changes nothing.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"README.md", "INDEX.md"}
# Words that show a text came from somewhere else.
NAMES = [r"dashverse", r"pocket\s?fm", r"chat on canvas", r"langfuse", r"full yolo", r"\byolo\b", r"\bcdg\b",
         r"creative_direction_guide", r"internal workflow document", r"\bmvd\b", r"audio[- ]series"]
# Tool names of another agent. Studio's own are question, read_skill, generate steps, look, film, state_read ...
TOOLS = [r"AskUserQuestion", r"\bload_skill\b", r"image_create_edit", r"video_create_edit", r"\bview_image\b",
         r"\bffmpeg_job\b", r"video_audio_analysis", r"extract_key_frames", r"present_to_user", r"\bstate_patch\b",
         r"\bsandbox\b", r"reference_image_urls", r"reference_video_url", r"generate_audio", r"model_name",
         r"craft-director", r"craft-prompter", r"craft-continuity", r"craft-anchor", r"craft-asset", r"craft-script"]
MIN_WORDS = 9   # a copied sentence counts from this many words


def sentences(text):
    text = re.sub(r"[`*_|>#]", " ", text)
    for raw in re.split(r"(?<=[.!?:;])\s+|\n+", text):
        words = re.findall(r"[a-z0-9']+", raw.lower())
        if len(words) >= MIN_WORDS:
            yield " ".join(words)


def main(argv):
    sources = []
    if "--sources" in argv:
        sources = [Path(a) for a in argv[argv.index("--sources") + 1:]]
    files = sorted(p for p in ROOT.rglob("*.md")
                   if p.name not in SKIP and p.relative_to(ROOT).parts[0] in ("user", "craft", "guides"))
    problems, marks = [], {}
    for path in files:
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT).as_posix()
        for kind, patterns in (("name", NAMES), ("tool", TOOLS)):
            for pattern in patterns:
                for found in re.finditer(pattern, text, re.IGNORECASE):
                    line = text.count("\n", 0, found.start()) + 1
                    problems.append(f"{rel}:{line}: {kind} trace: {found.group(0)}")
        head = text.split("\n---\n", 1)[0]
        body = text.split("\n---\n", 1)[1] if "\n---\n" in text else ""
        if "owner: Scene.ai Studio" not in head:
            problems.append(f"{rel}: no 'owner: Scene.ai Studio' line")
        mark = re.search(r"^mark: (\S+)$", head, re.MULTILINE)
        if not mark:
            problems.append(f"{rel}: no mark")
        else:
            if mark.group(1) in marks:
                problems.append(f"{rel}: mark {mark.group(1)} is also used by {marks[mark.group(1)]}")
            marks[mark.group(1)] = rel
            if "guide: true" not in head and rel != "user/edit-video.md" and mark.group(1) not in body:
                problems.append(f"{rel}: its mark is not in the first lines of the text")
    copied = 0
    if sources:
        known = {}
        for folder in sources:
            for src in folder.rglob("*.md"):
                for s in sentences(src.read_text(encoding="utf-8", errors="replace")):
                    known.setdefault(s, src.name)
        for path in files:
            rel = path.relative_to(ROOT).as_posix()
            mine = list(sentences(path.read_text(encoding="utf-8").split("\n---\n", 1)[-1]))
            hits = [(s, known[s]) for s in mine if s in known]
            if hits:
                copied += len(hits)
                share = round(100 * len(hits) / max(1, len(mine)))
                problems.append(f"{rel}: {len(hits)} of {len(mine)} long sentences ({share}%) are word for word from a source")
                for s, where in hits[:4]:
                    problems.append(f"    [{where}] {s[:110]}")
    for line in problems:
        print(line)
    print(f"{len(files)} files checked, {len(marks)} marks, {len(problems) and 'PROBLEMS FOUND' or 'clean'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
