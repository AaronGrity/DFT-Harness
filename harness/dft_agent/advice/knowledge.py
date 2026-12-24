"""Offline Markdown knowledge card parsing and pack validation."""
from pathlib import Path
import re

ALLOWED_STATUSES = ("draft", "reviewed", "deprecated", "conflict")
ALLOWED_EVIDENCE = ("authored-engineering-note", "vendor-locator", "site-reviewed", "synthetic-example", "user-local-document")
REQUIRED = ("id", "title", "domain", "topic", "versions", "design_types", "evidence", "status")
PLAYBOOK_SECTIONS = ("Candidate causes", "First checks", "How to falsify each candidate", "Evidence that remains insufficient", "Recheck and stop conditions")
ALLOWED_SOURCES = ("builtin", "local")
UNSAFE_TEXT = re.compile(r"(?i)(?:password|passwd|secret|api[_-]?key|access[_-]?token|bearer)\s*[:=]\s*\S+|authorization\s*:\s*bearer\s+\S+|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\b(?:INFO|ERROR|WARN|DEBUG)\s+\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?")


def _values(value):
    return [item.strip() for item in value.split(",") if item.strip()]


def parse_card(path: Path, source: str = "builtin") -> dict:
    if not hasattr(path, "read_text"):
        path = Path(path)
    return parse_text(path.read_text(encoding="utf-8"), source, path)


def parse_text(text: str, source: str, path=None) -> dict:
    """Parse the exact bytes already inspected by a caller with a bounded local read."""
    if source not in ALLOWED_SOURCES:
        raise ValueError("invalid source: %s" % source)
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("malformed header: expected opening ---")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ValueError("malformed header: missing closing ---")
    metadata = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise ValueError("malformed header: expected key: value")
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if not key or key in metadata:
            raise ValueError("duplicate metadata key: %s" % (key or "<empty>"))
        metadata[key] = value
    missing = [key for key in REQUIRED if not metadata.get(key)]
    if missing:
        raise ValueError("missing required metadata: " + ", ".join(missing))
    if metadata["status"] not in ALLOWED_STATUSES:
        raise ValueError("invalid status: %s" % metadata["status"])
    if metadata["evidence"] not in ALLOWED_EVIDENCE:
        raise ValueError("invalid evidence: %s" % metadata["evidence"])
    card_id = metadata["id"]
    if card_id.startswith("/") or "\\" in card_id or not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", card_id):
        raise ValueError("invalid or empty id: %s" % card_id)
    if re.search(r"(?m)(^|\s)/(?:[^\s]|$)", text) or re.search(r"(?m)^[A-Za-z]:[\\/].*", text):
        raise ValueError("absolute paths are not allowed in card text")
    if UNSAFE_TEXT.search(text):
        raise ValueError("credential-like values and raw log payloads are not allowed")
    body_lines = lines[end + 1:]
    sections = {}
    current = None
    for line in body_lines:
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            current = match.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    section_map = {name: "\n".join(content).strip() for name, content in sections.items()}
    body = "\n".join(body_lines).strip()
    metadata_out = dict(metadata)
    for key in ("versions", "design_types"):
        metadata_out[key] = _values(metadata[key])
    return {"id": card_id, "title": metadata["title"], "metadata": metadata_out,
            "body": body, "sections": section_map, "path": path, "source": source}


def _markdown_files(root):
    if isinstance(root, Path):
        yield from sorted(root.rglob("*.md"))
        return
    def walk(folder):
        for path in sorted(folder.iterdir(), key=lambda item: item.name):
            if path.is_dir():
                yield from walk(path)
            elif path.is_file() and path.name.lower().endswith(".md"):
                yield path
    yield from walk(root)


def discover_cards(root: Path, statuses=("reviewed",)) -> list:
    cards = []
    for path in _markdown_files(root):
        if path.name.lower() == "index.md":
            continue
        if not path.read_text(encoding="utf-8").lstrip().startswith("---"):
            continue
        card = parse_card(path)
        if card["metadata"]["status"] in statuses:
            cards.append(card)
    return cards


def validate_pack(root: Path, include_draft: bool = False) -> dict:
    cards, errors, seen = [], [], {}
    statuses = set(ALLOWED_STATUSES if include_draft else ("reviewed", "deprecated", "conflict"))
    for path in _markdown_files(root):
        if path.name.lower() == "index.md":
            continue
        try:
            if not path.read_text(encoding="utf-8").lstrip().startswith("---"):
                continue
            card = parse_card(path)
            cards.append(card)
            if card["id"] in seen:
                errors.append("duplicate id %s: %s and %s" % (card["id"], seen[card["id"]], path))
            else:
                seen[card["id"]] = path
            if card["metadata"].get("domain") == "debug" and "playbook" in card["metadata"].get("topic", "").lower():
                missing = [section for section in PLAYBOOK_SECTIONS if not card["sections"].get(section, "").strip()]
                if missing:
                    errors.append("%s missing sections: %s" % (path, ", ".join(missing)))
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append("%s: %s" % (path, exc))
    visible = [card for card in cards if card["metadata"]["status"] in statuses]
    counts = {status: sum(1 for card in cards if card["metadata"]["status"] == status) for status in ALLOWED_STATUSES}
    return {"ok": not errors, "cards": visible, "errors": errors, "counts": counts}


def pack_status(root: Path) -> dict:
    result = validate_pack(root)
    revision = None
    index = root / "index.md"
    if index.exists():
        try:
            for line in index.read_text(encoding="utf-8").splitlines():
                if line.lower().startswith(("pack_revision:", "revision:")):
                    revision = line.split(":", 1)[1].strip()
                    break
        except OSError as exc:
            result["errors"].append(str(exc))
    return {"ok": not result["errors"], "card_count": sum(result["counts"].values()),
            "reviewed_count": result["counts"].get("reviewed", 0),
            "pack_revision": revision, "errors": result["errors"]}
