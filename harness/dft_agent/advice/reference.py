"""Bounded local search over skill cards, manuals and reviewed project notes."""

import heapq
import json
import re

from dft_agent.advice import knowledge
from pathlib import Path

from dft_agent.core.resources import ASSETS

SKILL = ASSETS / "skills" / "tessent-dft-assistant"


def terms(query):
    words = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", query.lower())
    keys = set()
    for word in words:
        if word.isascii():
            if len(word) > 1:
                keys.add(word)
        else:
            keys.update(word[n : n + 2] for n in range(len(word) - 1))
    return sorted(keys)[:32]


ALIAS_GROUPS = (
 ("drc", "c4", "设计规则检查", "规则检查"),
 ("atpg", "automatic test pattern generation", "自动测试图样生成"),
 ("occ", "on-chip clock control", "片上时钟控制"),
 ("edt", "embedded deterministic test", "嵌入式确定性测试"),
 ("mbist", "memorybist", "memory bist", "存储器内建自测"),
 ("ijtag", "icl", "集成芯片内置测试访问"),
 ("ssn", "scan serial network", "扫描串行网络"),
 ("x", "unknown", "未知"),
 ("first miscompare", "首个错配", "首次错配"),
 ("clock load", "时钟负载"),
)

def _has_alias(text, alias):
    """Keep single-letter DFT terms such as X distinct from words like context."""
    if not alias.isascii():
        return alias in text
    return re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])", text) is not None

def _legacy_documents(src):
    title = ""
    for line, text in enumerate(src.read_text(encoding="utf-8").splitlines(), 1):
        if text.startswith("## "):
            title = text[3:]
        elif text.strip():
            yield ("builtin", src.name, line, None, title, text, None)


def _reference_label(src, root):
    if isinstance(root, Path):
        return str(src.relative_to(root))
    return src.at[len(root.at):].lstrip("/")


def documents(folder, statuses=("reviewed",)):
    references = SKILL / "references"
    # zipfile.Path does not support pathlib.Path conversion or rglob. Legacy
    # references remain searchable from a zipapp through its small traverser.
    if not isinstance(references, Path):
        def walk(root):
            for child in sorted(root.iterdir(), key=lambda item: item.name):
                if child.is_dir():
                    yield from walk(child)
                elif child.is_file() and child.name.lower() != "index.md" and child.name.lower().endswith(".md"):
                    yield child
        for src in walk(references):
            try:
                card = knowledge.parse_card(src)
            except (OSError, UnicodeError, ValueError):
                card = None
            if card is not None:
                if card["metadata"]["status"] in statuses:
                    yield ("builtin", _reference_label(src, references), None, None,
                           card["title"], card["body"], card)
                continue
            if not src.read_text(encoding="utf-8").lstrip().startswith("---"):
                yield from _legacy_documents(src)
        if folder is None:
            return
    card_by_path = {}
    try:
        if isinstance(references, Path):
            card_by_path = {card["path"]: card for card in knowledge.discover_cards(references, statuses=statuses)}
    except (OSError, UnicodeError, ValueError, TypeError):
        # Recover valid siblings individually when one card is malformed.
        for candidate in sorted(references.rglob("*.md")):
            if candidate.name.lower() == "index.md":
                continue
            try:
                card = knowledge.parse_card(candidate)
                if card["metadata"]["status"] in statuses:
                    card_by_path[candidate] = card
            except (OSError, UnicodeError, ValueError):
                continue
    for src in (sorted(references.rglob("*.md")) if isinstance(references, Path) else []):
        if src.name.lower() == "index.md":
            continue
        card = card_by_path.get(src)
        if card is not None:
            meta = card["metadata"]
            yield ("builtin", _reference_label(src, references), None, None,
                   card["title"], card["body"], card)
        else:
            # Card-shaped documents excluded by status (for example drafts) are
            # intentionally invisible to lookup and must not fall back to lines.
            if src.read_text(encoding="utf-8").lstrip().startswith("---"):
                continue
            yield from _legacy_documents(src)
    if folder is None:
        return
    folder_path = Path(folder)
    if folder_path.is_symlink():
        raise ValueError("symlink document roots are not allowed")
    folder = folder_path.resolve(strict=True)
    paths = [folder] if folder.is_file() else sorted(folder.rglob("*"))
    for p in paths:
        if p.is_symlink() or not p.is_file():
            continue
        label = str(p.relative_to(folder)) if p != folder else p.name
        if p.name == "manual-index.json":
            raw = json.loads(p.read_text())
            for e in raw["entries"]:
                yield ("local", label, None, e["pdf_page"], e["title"],
                       f"{raw['source']['filename']} {raw.get('release', '')} 物理页 {e['pdf_page']}–{e['end_pdf_page']}，仅目录定位", None)
        elif p.suffix.lower() in (".md", ".txt"):
            page, title = 1, ""
            with p.open(encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, 1):
                    for i, part in enumerate(line.split("\f")):
                        if i:
                            page += 1; title = ""
                        text = part.strip()
                        if text.startswith("#"):
                            title = text.lstrip("# ").strip()[:96]
                        if text:
                            yield ("local", label, n, page if p.suffix.lower() == ".txt" else None, title, text, None)


def lookup(query, docs=None, limit=5, statuses=("reviewed",), *, cards_only=False):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 600:
        raise ValueError("provide 1..600 characters")
    tokens = terms(query)
    exact = query.strip().lower()
    expanded = set(tokens)
    aliases = {term for group in ALIAS_GROUPS if any(_has_alias(exact, word) for word in group)
               for term in group}
    for value in aliases:
        expanded.update(terms(value))

    hits = []
    for idx, (kind, path, n, page, title, text, card) in enumerate(documents(docs, statuses=statuses)):
        if cards_only and card is None:
            continue
        head, body = title.lower(), text.lower()
        score = 0
        if head == exact: score += 1000
        if card and card["id"].lower() == exact: score += 950
        if any(_has_alias(head, term) for term in aliases): score += 100
        if exact in head: score += 300
        if exact in body: score += 40
        score += sum((30 if token in head else 0) + (8 if token in body else 0) for token in expanded)
        if not score:
            continue
        pos = max(0, body.find(exact) - 96)
        result = dict(origin=kind, source=path, line=n, page=page, title=title, text=text[pos:pos + 460])
        if card:
            meta = card["metadata"]
            result.update(id=card["id"], domain=meta["domain"], topic=meta["topic"],
                          versions=meta["versions"], design_types=meta["design_types"],
                          evidence=meta["evidence"], status=meta["status"])
        hits.append((score, -idx, result))
    hits.sort(key=lambda item: (-item[0], -item[1]))
    return [item[2] for item in hits[:limit]]


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def scoped(query: str, scope: dict, docs: Path) -> list[dict]:
    """Search a trusted project catalog. Other releases supply locators only."""
    dimensions = ("project_id", "object", "assembly")
    if (type(scope.get("schema")) is not int or scope["schema"] != 1
            or not all(isinstance(scope.get(k), str) and scope[k].strip()
                       for k in (*dimensions, "release"))
            or not isinstance(query, str) or not 1 <= len(query.strip()) <= 600):
        raise ValueError("invalid search scope")
    if docs.is_dir():
        from dft_agent.advice.experience import entries
        rows = entries(docs, scope)
    else:
        catalog = json.loads(docs.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if (type(catalog["schema"]) is not int or catalog["schema"] != 1
                or not isinstance(catalog["entries"], list)):
            raise ValueError("invalid catalog")
        rows = (row for row in catalog["entries"]
                if row.get("origin") in ("manual", "standard", "snapshot"))
    tokens = terms(query)
    exact = query.strip().lower()
    matches, conflicts = [], []
    for row in rows:
        if (type(row.get("schema")) is not int or row["schema"] != 1
                or row.get("visibility") != "project"
                or any(row.get(k) != scope[k] for k in dimensions)
                or not all(isinstance(row.get(k), str) and row[k].strip()
                           for k in ("release", "source", "text"))):
            continue
        if row["release"] != scope["release"]:
            conflicts.append(dict(release=row["release"], source=row["source"]))
            continue
        body = row["text"].lower()
        phrase = body.find(exact)
        positions = [pos for token in tokens if (pos := body.find(token)) >= 0]
        score = 15 * (phrase >= 0) + len(positions)
        if score:
            anchor = phrase if phrase >= 0 else min(positions)
            start = max(0, anchor - 96)
            hit = {k: row[k] for k in ("schema", *dimensions, "origin", "release", "source")}
            hit["text"] = row["text"][start:start + 460]
            matches.append((score, hit))
    results = [hit for _, hit in heapq.nlargest(8, matches, key=lambda item: item[0])]
    for hit in results:
        hit["release_conflicts"] = [c for c in conflicts if c["source"] == hit["source"]][:8]
    return results
