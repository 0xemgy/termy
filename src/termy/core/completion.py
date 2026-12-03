"""Suggestions for a partly typed command (ADR-022).

Two kinds, from one function:
- In the first word: whole commands of the catalog and the history.
- After it: the word at the cursor, learned from the commands sent before and those of the catalog. The words
  before it are the context: `dio set l` offers what followed `dio set` before and starts with `l`. Nothing is
  invented, and nothing is known about any command in advance.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import NamedTuple

from termy.core.commands import PLACEHOLDER, Catalog

LIMIT = 20


class Suggestion(NamedTuple):
    text: str  # the whole line after taking it: always the actual command
    name: str  # what is shown first: the alias, if there is one, or the word
    description: str = ""
    cursor: int = -1  # where the cursor goes; -1: the end
    word: bool = False  # only a word of the line is completed


def suggest(
    typed: str, catalog: Catalog, history: Iterable[str] = (), cursor: int | None = None
) -> list[Suggestion]:
    """Best matches first. `history` is newest first.

    Without a word that fits, whole commands that contain the typed text are suggested, as in the first word.
    """
    history = list(history)
    cursor = len(typed) if cursor is None else cursor
    head, tail = typed[:cursor], typed[cursor:]
    current = head.split()[-1] if head and not head[-1].isspace() else ""  # the word at the cursor
    context = head[: len(head) - len(current)].split()
    if context:
        words = _words(head[: len(head) - len(current)], context, current, tail, catalog, history)
        if words:
            return words[:LIMIT]
    return _lines(typed, catalog, history)


# ---------------------------------------------------------------------- whole commands


def _lines(typed: str, catalog: Catalog, history: list[str]) -> list[Suggestion]:
    """Start of alias or command, start of a word, anywhere. Then the history."""
    query = typed.strip().lower()
    if not query:
        return []
    ranked = []
    for command in catalog.enabled:
        ranks = [r for r in (_rank(query, command.alias), _rank(query, command.command)) if r is not None]
        if ranks:
            ranked.append((min(ranks), Suggestion(command.command, command.name, command.description)))
    ranked.sort(key=lambda r: r[0])  # stable: the catalog's order within a rank
    result = [suggestion for _, suggestion in ranked]
    known = {s.text for s in result}
    for entry in history:
        if entry not in known and _rank(query, entry) is not None:
            known.add(entry)
            result.append(Suggestion(entry, entry))
    return [s for s in result if s.text != typed][:LIMIT]


def _rank(query: str, text: str) -> int | None:
    text = text.lower()
    if text.startswith(query):
        return 0
    if any(word.startswith(query) for word in text.split()):
        return 1
    return 2 if query in text else None


# ---------------------------------------------------------------------- words


def _known(catalog: Catalog, history: list[str]) -> Iterator[list[str]]:
    """The words of every known command: the history newest first, then the catalog."""
    for line in history:
        yield line.split()
    for command in catalog.enabled:
        yield command.command.split()


def _following(context: list[str], catalog: Catalog, history: list[str]) -> list[str]:
    """Words that followed the context, newest first, each once. Placeholders are no words."""
    lowered = [w.lower() for w in context]
    found: dict[str, None] = {}
    for words in _known(catalog, history):
        if len(words) > len(context) and [w.lower() for w in words[: len(context)]] == lowered:
            word = words[len(context)]
            if not PLACEHOLDER.fullmatch(word):
                found.setdefault(word)
    return list(found)


def _words(
    prefix: str, context: list[str], current: str, tail: str, catalog: Catalog, history: list[str]
) -> list[Suggestion]:
    query = current.lower()
    following = _following(context, catalog, history)
    # Only the start of a word counts: "l" means led_status, not fan_enable.
    starts = [w for w in following if w != current and w.lower().startswith(query)]
    result = [_word(prefix, context, w, tail, catalog, history) for w in starts]
    # A word that is complete already: what followed it, e.g. the values after `can filter`.
    if current and current.lower() in (w.lower() for w in following):
        after = [*context, current]
        result += [
            _word(f"{prefix}{current} ", after, w, tail, catalog, history)
            for w in _following(after, catalog, history)
        ]
    return result


def _word(
    prefix: str, context: list[str], word: str, tail: str, catalog: Catalog, history: list[str]
) -> Suggestion:
    """The line with the word taken. A space only if a known command goes on after it, and none is there."""
    goes_on = bool(_following([*context, word], catalog, history))
    space = " " if goes_on and not tail[:1].isspace() else ""
    head = prefix + word + space
    return Suggestion(head + tail, word, cursor=len(head), word=True)
