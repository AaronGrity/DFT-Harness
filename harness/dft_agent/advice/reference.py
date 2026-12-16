"""Bounded local search over skill cards, manuals and reviewed project notes."""

import heapq
import json
import re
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


def documents(folder):
    for name in ("commands", "ssn", "stack"):
        src = SKILL / "references" / (name + ".md")
        for line, text in enumerate(src.read_text(encoding="utf-8").splitlines(), 1):
            if text.startswith("## "):
                title = text[3:]
            elif text.strip():
                yield "builtin", src.name, line, None, title, text
    if folder is None:
        return
    folder = Path(folder).resolve(strict=True)
    paths = [folder] if folder.is_file() else sorted(folder.rglob("*"))
    for p in paths:
        if p.is_symlink() or not p.is_file():
            continue
        label = str(p.relative_to(folder)) if p != folder else p.name
        if p.name == "manual-index.json":
            raw = json.loads(p.read_text())
            for e in raw["entries"]:
                yield (
                    "local",
                    label,
                    None,
                    e["pdf_page"],
                    e["title"],
                    (
                        f"{raw['source']['filename']} {raw.get('release', '')} "
                        f"物理页 {e['pdf_page']}–{e['end_pdf_page']}，仅目录定位"
                    ),
                )
        elif p.suffix.lower() in (".md", ".txt"):
            page, title = 1, ""
            with p.open(encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, 1):
                    for i, part in enumerate(line.split("\f")):
                        if i:
                            page += 1
                            title = ""
                        text = part.strip()
                        if text.startswith("#"):
                            title = text.lstrip("# ").strip()[:96]
                        if text:
                            yield (
                                "local",
                                label,
                                n,
                                page if p.suffix.lower() == ".txt" else None,
                                title,
                                text,
                            )


def lookup(query, docs=None, limit=5):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 600:
        raise ValueError("provide 1..600 characters")
    tokens = terms(query)
    exact = query.strip().lower()

    def hits():
        for idx, (kind, path, n, page, title, text) in enumerate(documents(docs)):
            head = title.lower()
            body = text.lower()
            score = 80 * (head == exact) + 15 * (exact in body)
            score += sum((10 if token in head else 0) + (4 if token in body else 0) for token in tokens)
            if score:
                pos = max(0, body.find(exact) - 96)
                yield (
                    score,
                    -idx,
                    dict(
                        origin=kind, source=path, line=n, page=page, title=title, text=text[pos : pos + 460]
                    ),
                )

    return [r for _, _, r in heapq.nlargest(limit, hits())]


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
