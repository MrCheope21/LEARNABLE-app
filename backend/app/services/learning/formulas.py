r"""LaTeX formulas inside plain text: `$$…$$` on a line of its own, `\(…\)` within a sentence
(shown by web/src/components/MathText.tsx).

Cleaning up a chatbot's Markdown removes backslashes, asterisks and underscores, which is what a
formula is made of. `outside_formulas` runs such a clean-up with every formula set aside.
"""

import re
from collections.abc import Callable

_CANDIDATE = re.compile(r"\$\$.+?\$\$|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.DOTALL)
# "\(art. 5\)" is a pair of escaped brackets, not a formula: a formula has a LaTeX command or
# sign, or is no more than symbols ("\(x\)", "\(ab\)"). A longer name ("\(NIM\)", "\(FCInv\)")
# is one only next to other formulas: on its own it is initials in brackets, like "\(TUIR\)".
_MATHS = re.compile(r"\\[A-Za-z]|[\^_=+<>]")
_WORD = re.compile(r"[^\W\d_]{3,}")
_LETTER = re.compile(r"[^\W\d_]")
_NAME = re.compile(r"\s*[A-Z][A-Z]+[A-Za-z]*\s*")
# Private-use characters around the formula's number: no clean-up rule matches them.
_PLACE = re.compile("\ue000(\\d+)\ue001")


def _inside(match: re.Match[str]) -> str | None:
    """What is between the brackets; None for $$…$$, which is always a formula."""
    inside: str | None = match.group(1) or match.group(2)
    return inside


def _is_formula(inside: str | None) -> bool:
    if inside is None or _MATHS.search(inside):
        return True
    return bool(_LETTER.search(inside)) and not _WORD.search(inside)


def set_aside(text: str) -> tuple[str, list[str]]:
    """The text with a mark in place of each formula, and the formulas."""
    formulas: list[str] = []
    among_formulas = any(_is_formula(_inside(match)) for match in _CANDIDATE.finditer(text))

    def mark(match: re.Match[str]) -> str:
        inside = _inside(match)
        named = among_formulas and inside is not None and _NAME.fullmatch(inside)
        if not named and not _is_formula(inside):
            return match.group(0)
        formulas.append(match.group(0))
        return f"\ue000{len(formulas) - 1}\ue001"

    return _CANDIDATE.sub(mark, text), formulas


def put_back(text: str, formulas: list[str]) -> str:
    return _PLACE.sub(
        lambda m: formulas[int(m.group(1))] if int(m.group(1)) < len(formulas) else "", text
    )


def outside_formulas(text: str, change: Callable[[str], str]) -> str:
    marked, formulas = set_aside(text)
    return put_back(change(marked), formulas)
