"""A single interaction and its currently valid numbered choices."""

from dataclasses import dataclass
from functools import partial
from typing import Optional

from dft_agent.console import facts
from dft_agent.core.text import clean


@dataclass(frozen=True)
class Page:
    lines: tuple = ()
    actions: tuple = ()
    files: tuple = ()
    next_reports: object = None
    clock: Optional[facts.ClockReport] = None
    item: Optional[facts.SourceGroup] = None
    stage: Optional[dict] = None
    scope: Optional[str] = None
    unresolved: bool = False

    def render(self):
        result = list(self.lines)
        if self.actions:
            result += ["    ".join(f"{i} {label}" for i, (label, _) in enumerate(self.actions, 1))]
        return [clean(line) for line in result]


def page(lines, *actions, **context):
    return Page(tuple(lines), tuple(actions), **context)


def options(items, label, select, offset=0):
    batch = items[offset : offset + 2]
    return [(label(item), partial(select, item)) for item in batch]
