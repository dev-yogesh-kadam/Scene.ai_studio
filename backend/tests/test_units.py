"""Task 8 (1 credit = ₹1): the Python display and typing functions, with the same cases as the web app's format.ts."""

import json
import re
from pathlib import Path

import pytest

from scene import units

CASES = json.loads((Path(__file__).resolve().parents[2] / "apps/web/src/common/credit-cases.json").read_text("utf-8"))


@pytest.mark.parametrize("value, words", [(0, "0"), (1, "0.1"), (5, "0.5"), (10, "1"), (13980, "1,398"), (3029, "302.9"),
                                          (-5, "-0.5"), (-13980, "-1,398"), (None, "0"), ("", "0"), (0.4, "<0.1")])
def test_shown(value, words):
    assert units.shown(value) == words


def test_credits_text():
    assert units.credits_text(10) == "1 credit"
    assert units.credits_text(5) == "0.5 credits"
    assert units.credits_text(13980) == "1,398 credits"
    assert units.credits_text(0) == "0 credits"


def test_same_text_as_the_web_app():
    for case in CASES["shown"]:
        assert units.shown(case["units"], case["decimals"]) == case["shown"], case
        assert units.credits_text(case["units"], case["decimals"]) == case["text"], case
    for case in CASES["input"]:
        assert units.credits_input(case["units"]) == case["input"], case


def test_typing():
    assert units.units_from_typed("50") == 500
    assert units.units_from_typed("2.5") == 25
    assert units.units_from_typed("0.25", decimals=2) == 2.5
    assert units.units_from_typed("") is None
    assert units.units_from_typed(None) is None
    assert units.units_from_typed("-3") == -30
    with pytest.raises(ValueError, match="one decimal"):
        units.units_from_typed("2.55")
    with pytest.raises(ValueError, match="two decimals"):
        units.units_from_typed("0.255", decimals=2)
    for was in (0, 1, 5, 10, 13980, 3029, 2.37, 2.5):
        assert units.units_from_typed(units.credits_input(was), decimals=2, was=was) == was
    for case in CASES["typed"]:
        if "error" in case:
            with pytest.raises(ValueError, match=case["error"]):
                units.units_from_typed(case["text"], case["decimals"])
        else:
            assert units.units_from_typed(case["text"], case["decimals"], case.get("was")) == case["units"], case


def test_fits():
    assert units.fits(25) and not units.fits(2.5)
    assert units.fits(2.5, 2) and not units.fits(2.37, 2)


# ---------------------------------------------------------------- the search: no credit number in words without units

SCENE = Path(__file__).resolve().parents[1] / "scene"
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
NOT_OURS = {"providers/workflows.py"}   # a provider's own price list (its credits, not Studio's)
WORDS = re.compile(r"""\{[^{}"']*\}\s?(?:credits?|cr)\b(?!\s*limit)|\{:,\}[^"']{0,12}credits""")
SHOWN = re.compile(r"units\.(?:shown|credits_text|csv_credits)\(|\b_n\(|module_limits\.words\(")


def _sentences():
    for path in [*SCENE.rglob("*.py"), *SCRIPTS.glob("*.py")]:
        name = path.relative_to(SCENE).as_posix() if SCENE in path.parents else "scripts/" + path.name
        if name in NOT_OURS or name == "units.py":
            continue
        lines = path.read_text("utf-8").splitlines()
        for i, line in enumerate(lines):
            if WORDS.search(line) and not line.lstrip().startswith("#") and "ElevenLabs" not in line:   # theirs, not ours
                yield name, i + 1, line, "\n".join(lines[i:i + 4])


def test_every_credit_number_in_a_sentence_goes_through_units():
    """A credit number put in a sentence (an error, a limit's words, the agent's tool answers, an audit line, a script's
    output) is shown credits: through units.shown / credits_text, or a module's _n() that calls it. Fails on a new
    "{} credits".format(units_value)."""
    bad = []
    for name, number, line, statement in _sentences():
        named = re.search(r"\{(left|need)\}", line)
        if named:   # a template (credits.DAY, module_limits.MODULE_LEFT): filled through _n(), which is units.shown
            module = (SCENE / name).read_text("utf-8")
            if re.search(r"def _n\(amount\):\s*\n(?:\s*\"\"\".*\"\"\"\s*\n)?\s*return units\.shown\(amount\)", module):
                continue
        if not SHOWN.search(statement):
            bad.append("{}:{}: {}".format(name, number, line.strip()[:120]))
    assert bad == []


def test_the_module_limit_words_and_stops_are_in_credits():
    """Task 14's stops and audit words (module_limits.py) go through the display function too."""
    from scene import module_limits
    assert module_limits._n(13980) == "1,398"
    assert module_limits.words(13980) == "1,398 credits" and module_limits.words(None) == "no limit"
    assert module_limits.MODULE_LEFT.format(name="Shots", left=module_limits._n(25), need=module_limits._n(600)) == \
        "Shots has 2.5 credits left. This needs 60."
