"""Data shared by clients and native context providers."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Context:
    label: str
    log: Optional[dict] = None
    answer: tuple = ()
    evidence: tuple = ()
    choices: tuple = ()
