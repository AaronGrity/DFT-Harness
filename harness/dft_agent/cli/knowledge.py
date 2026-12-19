"""Offline knowledge-pack commands. These commands never start an EDA tool."""

from pathlib import Path

from dft_agent.advice import knowledge
from dft_agent.advice.reference import documents, lookup
from dft_agent.core.resources import ASSETS


def _root(explicit=None):
    if explicit is not None:
        return Path(explicit)
    return ASSETS / "skills" / "tessent-dft-assistant" / "references"


def _statuses(args):
    result = ["reviewed"]
    if getattr(args, "include_draft", False):
        result.append("draft")
    if getattr(args, "include_deprecated", False):
        result.append("deprecated")
    return tuple(result)


def _cards(root, statuses):
    if isinstance(root, Path):
        return knowledge.discover_cards(root, statuses=statuses)
    result = []
    for item in documents(None, statuses=statuses):
        card = item[-1]
        if card is not None:
            result.append(card)
    return result


def _metadata(card):
    meta = card["metadata"]
    return {"id": card["id"], "title": card["title"],
            "domain": meta["domain"], "topic": meta["topic"],
            "versions": meta["versions"], "design_types": meta["design_types"],
            "evidence": meta["evidence"], "status": meta["status"]}


def command(args):
    root = _root(getattr(args, "docs", None))
    statuses = _statuses(args)
    if args.operation == "check":
        result = knowledge.validate_pack(root, include_draft=True)
        return {"ok": result["ok"], "cards": len(result["cards"]),
                "counts": result["counts"], "errors": result["errors"]}
    if args.operation == "list":
        return {"cards": [_metadata(card) for card in _cards(root, statuses)]}
    if args.operation == "search":
        hits = lookup(args.query, args.docs, statuses=statuses)
        return {"query": args.query, "hits": hits, "knowledge_gap": not bool(hits)}
    raise ValueError("unsupported knowledge operation")
