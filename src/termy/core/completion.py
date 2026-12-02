"""Suggestions for a partly typed command."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

from termy.core.commands import Catalog

LIMIT = 20


class Suggestion(NamedTuple):
    text: str  # what is put into the input: always the actual command
    name: str  # what is shown first: the alias, if there is one
    description: str = ""


def suggest(typed: str, catalog: Catalog, history: Iterable[str] = ()) -> list[Suggestion]:
    """Best matches first: start of alias or command, start of a word, anywhere. Then the history."""
    query = typed.strip().lower()
    if not query:
        return []
    ranked = []
    for command in catalog:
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
