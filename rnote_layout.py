"""Fit complete exercise/solution pairs using measurements from the user's TeX engine."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable, Sequence

import rnote_job as job


PAGE_BREAK = "\n\n\\clearpage\n\n"
_ROOMY = r"\fontsize{13}{17}\selectfont"


@dataclass(frozen=True)
class Part:
    # Keep the already checked layout for anything that cannot be reflowed safely.
    original: str
    body: str = ""
    text: str = ""


_FORMAT = re.compile(r"\\(?:(?:sub)*section\*?|textit|textbf|emph|underline|textsf)\s*\{|[{}]")
_EXERCISE = re.compile(
    r"(?im)^[ \t]*(?:problema?|exerc[ií]cio|exercise|esercizio|ejercicio|quest[aã]o|question|ex\.|"
    r"calcul[ae]|calcola|calculate|compute|find|determin[ae]|mostr[ae]|prove|show that)(?=\W|\d|$)")
_ANSWER = re.compile(
    r"(?im)^[ \t]*(?:sol[.:]|solu(?:ç[aã]o|cao|zione|tion|ci[oó]n)|resolu(?:ç[aã]o|cao)|"
    r"resposta|risposta|answer|continuation|continua(?:ç[aã]o|zione)?|cont\.)(?=\W|$)")
_LABEL = re.compile(r"(?m)^(?:Sol\.|Sugg\.|Sug\.|Solução|Soluzione|Solution|Resposta|Answer):?(?=\s|$)")


def _signals(text: str) -> tuple[bool, bool]:
    """Ignore presentation commands when reading headings. Never rewrite the transcription."""
    plain = _FORMAT.sub("", text).strip()
    answer = bool(_ANSWER.match(plain))
    question = bool(_EXERCISE.search(plain[:480]) or "?" in plain or
                    re.match(r"\d+[.)]\s", plain))
    return question and not answer, answer


def _variant(parts: Sequence[Part], columns: int, size: str, gap: int, tikz: bool) -> str:
    # The only content change here is emphasis on existing labels. All diagrams,
    # math and paragraphs stay in their original order and remain editable.
    lines = [r"\begingroup"]
    if size:
        lines.append(size)
    if columns == 3:
        lines.append(r"\setlength{\columnsep}{7mm}")
    if tikz and size:
        lines.extend([r"\titleformat{\section}{\LARGE\sffamily\bfseries\color{rnblue}}{}{0pt}{}",
                      r"\titleformat{\subsection}{\Large\sffamily\bfseries\color{rngreen}}{\thesubsection}{.7em}{}",
                      r"\titlespacing*{\subsection}{0pt}{6pt}{4pt}"])
    if size == _ROOMY:
        # A sparse sheet has room for a larger drawing, still constrained by
        # its existing maximum width and height. Preserve all relative sizes.
        if tikz:
            lines.extend([r"\adjustboxset{scale=1.30}", r"\setlength{\smallskipamount}{12pt}"])
        lines.append(r"\vspace*{\stretch{1}}")
    lines.extend([rf"\setlength{{\parskip}}{{{gap}pt plus 1pt minus 1pt}}",
                  rf"\setlength{{\jot}}{{{gap*.8:g}pt}}"])
    for side in ("above", "below"):
        lines.extend([rf"\setlength{{\{side}displayskip}}{{{gap*1.6:g}pt plus 1pt minus 1pt}}",
                      rf"\setlength{{\{side}displayshortskip}}{{{gap}pt}}"])
    if columns > 1:
        lines.append(rf"\begin{{multicols}}{{{columns}}}")
    for i, part in enumerate(parts):
        if i:
            lines.append(r"\par\medskip")
        style = r"\sffamily\bfseries" + (r"\color{rngreen}" if tikz else "")
        lines.append(_LABEL.sub(lambda m: "{" + style + " " + m[0] + "}", part.body))
    if columns > 1:
        lines.append(r"\end{multicols}")
    if size == _ROOMY:
        lines.append(r"\vspace{\stretch{2.5}}")
    lines.append(r"\par\endgroup")
    return "\n".join(lines)


def _choices(parts: Sequence[Part], landscape: bool, tikz: bool):
    pair = len(parts) == 2
    columns = 2 if landscape and (pair or r"\begin{multicols}" in parts[0].original) else 1
    # Start spacious. Never use smaller text or smaller display spacing than
    # the normal 11pt worksheet just to squeeze a solution onto the sheet.
    for size, gap in ((_ROOMY, 9 if pair else 10), (r"\large", 7), ("", 4)):
        yield _variant(parts, columns, size, gap, tikz)
    if pair and landscape:
        yield _variant(parts, 3, "", 5, tikz)


_PROBE = re.compile(
    r"RNstart:(\d+):(\d+)\s(.*?)RNheight:\1:([\d.]+)pt:([\d.]+)pt\s(.*?)RNend:\1:(\d+)", re.S)


def _fits(trials: list[str], measure: Callable[[str], str]) -> set[int]:
    """A local scratch run measures the actual output, including math, crops and TikZ."""
    fits = set()
    for start in range(0, len(trials), 24):
        job.checkpoint()
        batch = []
        for i, body in enumerate(trials[start:start+24], start):
            batch.extend([rf"\typeout{{RNstart:{i}:\thepage}}", body,
                          rf"\par\vskip0pt\typeout{{RNheight:{i}:\the\pagetotal:\the\textheight}}",
                          r"\clearpage", rf"\typeout{{RNend:{i}:\thepage}}"])
        log = measure("\n".join(batch))
        for match in _PROBE.finditer(log):
            i, first, before, height, limit, after, end = match.groups()
            # Leave a tenth of the printable height free in addition to the margins.
            if (int(end) == int(first) + 1 and 0 < float(height) <= .90 * float(limit)
                    and not re.search(r"Overfull \\[hv]box|Missing character:", before + after)):
                fits.add(int(i))
    return fits


def paginate(parts: Sequence[Part], landscape: bool, tikz: bool, measure: Callable[[str], str]) -> str:
    """Prefer one exercise per sheet, retaining manual boundaries for unrelated material."""
    def choose(starts, length):
        trials, choices = [], {}
        for i in starts:
            first = len(trials)
            trials.extend(_choices(parts[i:i+length], landscape, tikz))
            choices[i] = range(first, len(trials))
        fits = _fits(trials, measure)
        selected = {}
        for i, options in choices.items():
            for k in options:
                if k in fits:
                    selected[i] = trials[k]
                    break
        return selected

    # These roles are mutually exclusive. Blank, image-only and already dense
    # pages have no reflowable body, so pairings can never cross them.
    signals = [_signals(p.text) if p.body else (False, False) for p in parts]
    pairs = [i for i in range(len(parts)-1) if signals[i][0] and signals[i+1][1]]
    joined = choose(pairs, 2)
    absorbed = {i+1 for i in joined}
    remaining = [i for i, roles in enumerate(signals) if any(roles) and i not in joined and i not in absorbed]
    singles = choose(remaining, 1)
    return PAGE_BREAK.join(joined.get(i, singles.get(i, p.original))
                           for i, p in enumerate(parts) if i not in absorbed)
