"""Trusted startup configuration and short-lived, process-local disclosure tickets.

schema 1: project_id, version, expires_at (UTC seconds), site and project.
Both scopes map channel names to recipient, purpose, model and fields. Each
field is an exact dotted leaf path. Arrays use their parent's path.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

_KEY = secrets.token_bytes(32)
_DENIED = "disclosure not authorized"
def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode()


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PermissionError(_DENIED)
    return result


def bind(path, project_id):
    if not path or not isinstance(project_id, str) or not project_id:
        raise PermissionError(_DENIED)
    return dict(file=str(Path(path).absolute()), project_id=project_id)


def context_digest(files):
    """Also pin missing descriptors, so a stopped archive cannot silently change formats."""
    from dft_agent.core.resources import digest
    return hashlib.sha256(_encode({
        name: [str(path), digest(path) if path.exists() else None] for name, path in files.items()
    })).hexdigest()


def grant(rules, channel):
    try:
        if "file" in rules:
            raw = Path(rules["file"]).read_bytes()
            config = json.loads(raw.decode(), object_pairs_hook=_unique)
            if config["project_id"] != rules["project_id"]:
                raise ValueError
        else:
            config = rules
            raw = _encode(config)
        if (channel not in ("model", "mcp", "experience")
                or set(config) != {"schema", "project_id", "version", "expires_at", "site", "project"}
                or type(config["schema"]) is not int or config["schema"] != 1
                or type(config["version"]) is not int or config["version"] < 1
                or type(config["expires_at"]) is not int or config["expires_at"] <= time.time()
                or not isinstance(config["project_id"], str) or not config["project_id"]):
            raise ValueError
        a, b = (config[k][channel] for k in ("site", "project"))
        for grant in (a, b):
            if (set(grant) != {"recipient", "purpose", "model", "fields"}
                    or not isinstance(grant["fields"], list)
                    or not all(isinstance(f, str) and all(f.split(".")) for f in grant["fields"])
                    or not all(isinstance(grant[k], str) and grant[k] == a[k]
                               for k in ("recipient", "purpose", "model"))):
                raise ValueError
        fields = set(a["fields"]).intersection(b["fields"])
        if channel == "mcp" and "file" in rules and "field_limit" in rules:
            # A generated host is a second, narrower boundary. Both the pinned
            # disclosure and the exact allowed leaves are checked on every use.
            if rules["pinned_policy"] != hashlib.sha256(raw).hexdigest():
                raise ValueError
            if ("context_files" in rules
                    and rules["pinned_context"] != context_digest(rules["context_files"])):
                raise ValueError
            fields.intersection_update(rules["field_limit"])
        if not fields or not a["recipient"] or not a["purpose"]:
            raise ValueError
        if channel == "model" and (not a["model"] or a["recipient"] != os.getenv("DFT_API_URL")
                                   or a["model"] != os.getenv("DFT_API_MODEL")):
            raise ValueError
        if channel == "model":
            url = urlsplit(a["recipient"])
            key = os.getenv("DFT_API_KEY")
            if (not url.hostname or not url.path or url.scheme not in ("https", "http")
                    or url.username is not None or url.query or url.fragment
                    or any(ord(c) < 33 for c in a["recipient"])
                    or key and (key in a["recipient"] or key in a["model"])):
                raise ValueError
        if channel == "mcp" and (a["recipient"], a["purpose"], a["model"]) != ("stdio", "query", ""):
            raise ValueError
        return (dict(schema=1, channel=channel, recipient=a["recipient"], model=a["model"],
                     purpose=a["purpose"], version=config["version"], expires_at=config["expires_at"],
                     policy_sha256=hashlib.sha256(raw).hexdigest()), fields)
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise PermissionError(_DENIED) from None


def _project(value, fields, path=""):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key or "." in key:
                continue
            child = _project(item, fields, path+"."+key if path else key)
            if child is not None:
                out[key] = child
        return out or None
    if isinstance(value, list):
        return [v for x in value if (v := _project(x, fields, path)) is not None] or None
    if path in fields and type(value) in (str, int, float, bool):
        return value


def _sign(record):
    return hmac.digest(_KEY, _encode(record), "sha256").hex()


def _has_secret(value, key):
    if isinstance(value, dict):
        return any(key in k or _has_secret(v, key) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_secret(v, key) for v in value)
    return isinstance(value, str) and key in value


def _ticket(payload, channel, rules, render=None):
    meta, fields = grant(rules, channel)
    public = _project(payload, fields) or {}
    key = os.getenv("DFT_API_KEY")
    if key and _has_secret(public, key):
        raise PermissionError(_DENIED)
    if render:
        public = render(public, meta)
    body = _encode(public).decode()
    if key and (key in body or json.dumps(key, ensure_ascii=False)[1:-1] in body):
        raise PermissionError(_DENIED)
    record = dict(meta, body=body)
    return dict(record, seal=_seal(record))


def preview(payload: dict, channel: str, rules: dict) -> dict:
    return _ticket(payload, channel, rules)


def _seal(record):
    # A model ticket must be re-projected after credential rotation.
    return _sign([record, os.getenv("DFT_API_KEY")]) if record["channel"] == "model" else _sign(record)


def release(ticket: dict, rules: dict) -> bytes:
    try:
        meta, _ = grant(rules, ticket["channel"])
        record = dict(meta, body=ticket["body"])
        if (_encode(dict(record, seal=ticket["seal"])) != _encode(ticket)
                or not hmac.compare_digest(ticket["seal"], _seal(record))):
            raise PermissionError(_DENIED)
        return record["body"].encode()
    except (KeyError, TypeError, ValueError, RecursionError):
        raise PermissionError(_DENIED) from None


def requests(tickets, rules, send, confirmation):
    """Confirm all wire bytes, including possible retries, across CLI invocations."""
    bodies = [release(t, rules).decode() for t in tickets]
    digest = hashlib.sha256(_encode([{k: v for k, v in t.items() if k != "seal"}
                                     for t in tickets])).hexdigest()
    if send and confirmation != digest:
        raise PermissionError("preview required or changed")
    if send:
        return dict(requests=bodies, model=tickets[0]["model"],
                    proofs=[(digest, _sign(["send", digest, t["seal"], os.getenv("DFT_API_KEY")]))
                            for t in tickets])
    return dict(preview=True, preview_sha256=digest, requests=bodies,
                recipient=tickets[0]["recipient"], model=tickets[0]["model"],
                purpose=tickets[0]["purpose"], expires_at=tickets[0]["expires_at"])


def confirmed_body(ticket, rules, proof, key):
    """Check membership in a confirmed batch with the current authentication key."""
    if (ticket.get("channel") != "model" or not isinstance(proof, tuple) or len(proof) != 2
            or not isinstance(proof[0], str) or not isinstance(proof[1], str)
            or not hmac.compare_digest(proof[1].encode(),
                                       _sign(["send", proof[0], ticket["seal"], key]).encode())):
        raise PermissionError(_DENIED)
    return release(ticket, rules)


def permitted_tools(rules):
    try:
        _, fields = grant(rules, "mcp")
    except PermissionError:
        return set()
    return {field.split(".", 1)[0] for field in fields if "." in field}


def authorize_tool(rules, project_id, name):
    """Require operator approval for at least one field of this project's tool."""
    _, fields = grant(rules, "mcp")
    if (rules["project_id"] != project_id
            or not any(f.startswith(name+".") for f in fields)):
        raise PermissionError(_DENIED)
