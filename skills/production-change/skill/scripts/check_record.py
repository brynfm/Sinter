#!/usr/bin/env python3
"""Mechanical gate for a /production-change change record.

Checks the countable half of the output contract so SKILL.md can spend its
words on judgement instead of rules a regex can enforce. Run it against the
change record (not the runbook) before presenting the draft:

  python <skill folder>/scripts/check_record.py <changes folder>/<slug>.md

Exit status is 0 when every gate passes, 1 when any FAIL is reported.
WARN lines never fail the run; they are prompts to re-read a passage.

Gates, and the baseline that motivated each (seven records, 2026-06 to 2026-09):

  budget        record <= 950 words          six of seven records ran 1092-1770
  sections      required, in contract order  STAC drifted in as a mid-document restatement
  verdict       header carries the one-liner  risk/abort-safety sat 50+ lines down
  em-dash       <= 0.4 per 100 words         measured 1.4-1.8, one every ~60 words
  paragraphs    <= 2 sentences per **Label.** one record had 19 labelled essays
  repetition    no 4-gram in 3+ sections     the MAC-flush mechanism was told three times
  contrastive   <= 1 "X, not Y"              "flooding, not loss" / "likely, not proven"
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

WORD_BUDGET = 950
EM_DASH_PER_100W = 0.4
MAX_SENTENCES_AFTER_LABEL = 2
MAX_CONTRASTIVE = 1
REPEAT_SECTION_THRESHOLD = 3
SHINGLE = 4

REQUIRED_SECTIONS = [
    "STAC",
    "Identity",
    "Description / Justification",
    "Schedule",
    "Classification",
    "Risk Evaluation",
    "What Changes",
    "Implementation Shape",
    "Validation",
    "Backout",
]

# Sections whose word budget is checked individually.
SECTION_BUDGETS = {
    "STAC": 120,
    "Identity": 50,
    "Description / Justification": 110,
    "Risk Evaluation": 200,
    "What Changes": 120,
    "Implementation Shape": 80,
    "Validation": 110,
    "Backout": 90,
}

# Everything after this heading is an after-the-fact append (gate logs,
# outcome records). It is not part of the approved record and is not budgeted.
APPEND_HEADINGS = {"preparation gate log", "outcome", "gate log"}

STOPWORDS = {
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "not",
    "but", "its", "has", "have", "been", "will", "any", "all", "one", "two",
    "each", "into", "than", "then", "there", "their", "them", "they", "which",
    "when", "what", "who", "whom", "how", "why", "where", "both", "does", "did",
    "can", "could", "would", "should", "may", "might", "must", "shall", "only",
    "also", "more", "most", "other", "some", "such", "same", "own", "just",
    "very", "over", "under", "after", "before", "during", "while", "once",
}


def strip_code(text: str) -> str:
    """Remove fenced blocks and inline spans so mechanics never fire on code."""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`", " ", text)
    return text


def strip_link_targets(text: str) -> str:
    """Drop the (target) half of a markdown link, keeping the visible label.

    Citing one procedure from several sections is the behaviour SKILL.md asks
    for, so the URL must never reach the repetition gate as restated prose.
    """
    return re.sub(r"\]\([^)\s]+\)", "]", text)


def split_sections(text: str) -> "list[tuple[str, str]]":
    """Return [(heading, body)] for level-2 headings, in document order."""
    parts = re.split(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE)
    out = []
    for i in range(1, len(parts), 2):
        out.append((parts[i].strip(), parts[i + 1]))
    return out


def approved_body(text: str) -> str:
    """The record as approved: everything before the first append heading."""
    for heading, _ in split_sections(text):
        if heading.strip().lower() in APPEND_HEADINGS:
            marker = re.search(
                r"^##\s+" + re.escape(heading) + r"\s*$", text, flags=re.MULTILINE
            )
            if marker:
                return text[: marker.start()]
    return text


def words(text: str) -> "list[str]":
    return re.findall(r"[A-Za-z0-9][\w'-]*", text)


def sentences(text: str) -> "list[str]":
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # Protect common abbreviations and version/section numbers from the split.
    text = re.sub(r"(?<=\b[A-Z])\.(?=\s)", "\x00", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "\x01", text)
    raw = re.split(r"(?<=[.!?])\s+", text)
    return [s.replace("\x00", ".").replace("\x01", ".") for s in raw if s.strip()]


def content_tokens(text: str) -> "list[str]":
    return [
        w.lower()
        for w in words(text)
        if len(w) > 2 and w.lower() not in STOPWORDS
    ]


class Report:
    def __init__(self) -> None:
        self.lines: "list[str]" = []
        self.failed = False

    def ok(self, gate: str, detail: str) -> None:
        self.lines.append(f"PASS  {gate:<12} {detail}")

    def fail(self, gate: str, detail: str) -> None:
        self.lines.append(f"FAIL  {gate:<12} {detail}")
        self.failed = True

    def warn(self, gate: str, detail: str) -> None:
        self.lines.append(f"WARN  {gate:<12} {detail}")


def check_budget(body: str, rep: Report) -> None:
    n = len(words(strip_code(body)))
    if n > WORD_BUDGET:
        rep.fail("budget", f"{n} words, budget {WORD_BUDGET} (over by {n - WORD_BUDGET})")
    else:
        rep.ok("budget", f"{n} words, budget {WORD_BUDGET}")


def check_sections(body: str, rep: Report) -> None:
    found = [h for h, _ in split_sections(body)]
    missing = [s for s in REQUIRED_SECTIONS if s not in found]
    if missing:
        rep.fail("sections", "missing: " + ", ".join(missing))
        return
    order = [found.index(s) for s in REQUIRED_SECTIONS]
    if order != sorted(order):
        got = [s for s in found if s in REQUIRED_SECTIONS]
        rep.fail("sections", "out of contract order: " + " > ".join(got))
    else:
        rep.ok("sections", f"{len(REQUIRED_SECTIONS)} required sections, in order")

    extra = [h for h in found if h not in REQUIRED_SECTIONS]
    if extra:
        rep.warn("sections", "not in the contract: " + ", ".join(extra))


def check_section_budgets(body: str, rep: Report) -> None:
    over = []
    for heading, section_body in split_sections(body):
        budget = SECTION_BUDGETS.get(heading)
        if budget is None:
            continue
        n = len(words(strip_code(section_body)))
        if n > budget:
            over.append(f"{heading} {n}/{budget}")
    if over:
        rep.fail("section-size", "; ".join(over))
    else:
        rep.ok("section-size", "every budgeted section within its allowance")


def check_verdict(body: str, rep: Report) -> None:
    head = body.split("## ", 1)[0]
    need = ["risk=", "impact=", "abort-safe=", "window"]
    low = head.lower()
    missing = [k for k in need if k not in low]
    if missing:
        rep.fail("verdict", "header verdict line missing: " + ", ".join(missing))
    else:
        rep.ok("verdict", "header carries risk / impact / abort-safe / window")


def check_em_dash(body: str, rep: Report) -> None:
    clean = strip_code(body)
    n_words = max(len(words(clean)), 1)
    n = clean.count("—")
    rate = n * 100 / n_words
    allowed = int(EM_DASH_PER_100W * n_words / 100)
    if rate > EM_DASH_PER_100W:
        rep.fail(
            "em-dash",
            f"{n} em-dashes, {rate:.1f} per 100w (limit {EM_DASH_PER_100W}, "
            f"~{allowed} at this length)",
        )
    else:
        rep.ok("em-dash", f"{n} em-dashes, {rate:.1f} per 100w")


def label_blocks(section_body: str) -> "list[tuple[str, str]]":
    """Split a section into (label, body) for each **Label.** item.

    A block runs from its label line to the next label line or blank line, so
    consecutive one-line labels (the STAC and Identity shape) are counted
    separately rather than collapsing into a single paragraph.
    """
    blocks = []
    current = None
    for line in strip_code(section_body).splitlines():
        stripped = line.strip()
        m = re.match(r"^\*\*(.+?)\*\*", stripped)
        if m:
            if current:
                blocks.append(current)
            current = [m.group(1), stripped[m.end():]]
        elif not stripped:
            if current:
                blocks.append(current)
            current = None
        elif current:
            current[1] += " " + stripped
    if current:
        blocks.append(current)
    return [(label, rest) for label, rest in blocks]


def check_label_paragraphs(body: str, rep: Report) -> None:
    offenders = []
    total = 0
    for heading, section_body in split_sections(body):
        for label, rest in label_blocks(section_body):
            total += 1
            n = len(sentences(rest.lstrip(" .:—-")))
            if n > MAX_SENTENCES_AFTER_LABEL:
                offenders.append(f"{heading} / **{label}** = {n} sentences")
    if offenders:
        rep.fail(
            "paragraphs",
            f"{len(offenders)} of {total} labelled paragraphs over "
            f"{MAX_SENTENCES_AFTER_LABEL} sentences: " + "; ".join(offenders),
        )
    elif total:
        rep.ok("paragraphs", f"{total} labelled paragraphs, all within {MAX_SENTENCES_AFTER_LABEL} sentences")


def check_repetition(body: str, rep: Report) -> None:
    seen: "defaultdict[tuple, set]" = defaultdict(set)
    for heading, section_body in split_sections(body):
        toks = content_tokens(strip_link_targets(strip_code(section_body)))
        for i in range(len(toks) - SHINGLE + 1):
            seen[tuple(toks[i: i + SHINGLE])].add(heading)
    repeats = {k: v for k, v in seen.items() if len(v) >= REPEAT_SECTION_THRESHOLD}
    if repeats:
        shown = list(repeats.items())[:4]
        detail = "; ".join(
            '"' + " ".join(k) + '" in ' + ", ".join(sorted(v)) for k, v in shown
        )
        rep.fail(
            "repetition",
            f"{len(repeats)} phrase(s) restated across {REPEAT_SECTION_THRESHOLD}+ sections: {detail}",
        )
    else:
        rep.ok("repetition", f"no {SHINGLE}-word phrase spans {REPEAT_SECTION_THRESHOLD}+ sections")


def check_contrastive(body: str, rep: Report) -> None:
    clean = strip_code(body)
    hits = re.findall(r"\b[\w'-]+, not [\w'-]+", clean, flags=re.IGNORECASE)
    if len(hits) > MAX_CONTRASTIVE:
        rep.fail(
            "contrastive",
            f"{len(hits)} \"X, not Y\" constructions (limit {MAX_CONTRASTIVE}): "
            + "; ".join(hits[:5]),
        )
    else:
        rep.ok("contrastive", f"{len(hits)} \"X, not Y\" constructions")


def check_counterfactual(body: str, rep: Report) -> None:
    clean = strip_code(body)
    pattern = re.compile(
        r"(would have (supported|been|allowed|permitted)|"
        r"could have been|rather than merely|"
        r"it was moved anyway|but it was|"
        r"there is no reason to|worth recording rather than)",
        flags=re.IGNORECASE,
    )
    hits = pattern.findall(clean)
    if hits:
        rep.warn(
            "counterfactual",
            f"{len(hits)} passage(s) argue a decision nobody challenged; "
            "state the decision and move on",
        )


def main() -> int:
    # FAIL details echo record text (a verdict carries →): a cp1252 console would crash mid-report.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record", type=Path, help="path to the change record")
    args = ap.parse_args()

    if not args.record.is_file():
        print(f"error: no such record: {args.record}", file=sys.stderr)
        return 2
    if args.record.stem.endswith("-runbook"):
        print("error: this gate applies to the change record, not the runbook", file=sys.stderr)
        return 2

    text = args.record.read_text(encoding="utf-8")
    body = approved_body(text)

    rep = Report()
    check_budget(body, rep)
    check_sections(body, rep)
    check_section_budgets(body, rep)
    check_verdict(body, rep)
    check_em_dash(body, rep)
    check_label_paragraphs(body, rep)
    check_repetition(body, rep)
    check_contrastive(body, rep)
    check_counterfactual(body, rep)

    print(f"change-record gate: {args.record}")
    for line in rep.lines:
        print("  " + line)
    print("  " + ("RESULT: FAIL" if rep.failed else "RESULT: PASS"))
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
