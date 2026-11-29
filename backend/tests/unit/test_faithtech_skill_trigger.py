"""An unscripted sanity check for the FaithTech skill's description (E09.S1).

The demo (``tests/db/test_faithtech_skill_demo.py``) scripts the model's choice to load the
skill. This test doesn't: a deterministic heuristic "model" gets only what a model sees when it
decides, the skills' descriptions and the builder's prompt, and picks a skill by keyword
match. It is no stand-in for Claude's judgement; it checks that the description carries the
words builders actually use, and that the plugin's other skills don't claim them first.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "should",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "up",
        "use",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)


def frontmatter(path: Path) -> dict[str, str]:
    head = path.read_text().split("---")[1]
    out = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if key and not key.startswith((" ", "\t")):
            out[key.strip()] = value.strip()
    return out


def candidates() -> dict[str, str]:
    """name -> description, for the skills Claude may pick by itself (as Claude Code lists
    them: a skill with disable-model-invocation is left out)."""
    paths = {"faithtech": REPO / "skill" / "faithtech" / "SKILL.md"}
    for p in sorted((REPO / "creator-plugin" / "skills").glob("*/SKILL.md")):
        paths[p.parent.name] = p
    out = {}
    for name, path in paths.items():
        meta = frontmatter(path)
        if meta.get("disable-model-invocation") != "true":
            out[name] = meta["description"]
    return out


def words(text: str) -> list[str]:
    return [w.rstrip("s") if len(w) > 3 else w for w in re.findall(r"[a-z]+", text.lower())]


def pick(prompt: str, skills: dict[str, str]) -> str | None:
    """The skill whose description shares the most with the prompt: a point per meaningful
    word, two per two-word phrase. None below 2 points, or on a tie."""
    p = words(prompt)
    p_bigrams = set(itertools.pairwise(p))
    scores = {}
    for name, description in skills.items():
        d = words(description)
        d_bigrams = set(itertools.pairwise(d))
        scores[name] = len({w for w in p if w not in STOP} & set(d)) + 2 * len(
            p_bigrams & d_bigrams
        )
    best = max(scores.values())
    winners = [n for n, s in scores.items() if s == best]
    return winners[0] if best >= 2 and len(winners) == 1 else None


@pytest.mark.parametrize(
    ("prompt", "skill"),
    [
        ("I have an idea, where do I start?", "faithtech"),
        ("I have an idea for a prayer-request app", "faithtech"),
        ("What should I do next?", "faithtech"),
        ("Can you help me plan my app?", "faithtech"),
        ("How do I put my app live?", "faithtech"),
        ("Please commit and push my changes", "faithtech"),
        ("My deploy failed, what now?", "faithtech"),
        ("Where can I find my app's address?", "faithtech"),
        ("How much AI budget is left?", "team-status"),
        ("Write a haiku about the sea", None),
    ],
)
def test_description_carries_the_builders_words(prompt: str, skill: str | None) -> None:
    assert pick(prompt, candidates()) == skill


def test_only_the_description_is_needed() -> None:
    # The skill alone, with nothing else to choose from, still clears the bar for the demo's
    # prompt: the trigger words are in its description, not elsewhere in the file.
    alone = {"faithtech": candidates()["faithtech"]}
    assert pick("I have an idea, where do I start?", alone) == "faithtech"
    assert pick("Write a haiku about the sea", alone) is None
