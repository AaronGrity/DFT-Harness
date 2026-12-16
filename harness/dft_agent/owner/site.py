"""Local installation attestations for reviewed block-level material."""

from dft_agent.core.records import fields, load, schema, sha, text
from dft_agent.core.watch import observe_expiry, observe_path


def attested(kind, project, value, now):
    """Offline check of exact bytes approved out-of-band by the installation owner.

    This cannot authenticate people on a shared login. As with qualification,
    only a protected installation can carry site assertions, never the project.
    """
    from dft_agent.core.resources import HOME
    from dft_agent.runs.qualification import pair, safe_install_file

    try:
        registry = HOME.parent / "owner-review.json"
        if HOME.name != "dft.pyz" or not safe_install_file(registry) or HOME.parent.stat().st_mode & 0o022:
            return False
        observe_path(registry)
        versions = pair(HOME.parent / "dft-supervisor")
        review = load(registry)
        schema(review)
        fields(review, ("schema", "checker_sha256", "engine_sha256", "entries"))
        if any(review[k] != versions[k] for k in ("checker_sha256", "engine_sha256")):
            return False
        grant = review["entries"][sha(value)]
        fields(grant, ("project_id", "kind", "expires_at", "reviewer"))
        if type(grant["expires_at"]) is int and grant["expires_at"] > now:
            observe_expiry(grant["expires_at"])
        return (
            grant["kind"] == kind
            and grant["project_id"] == project
            and text(grant["reviewer"])
            and type(grant["expires_at"]) is int
            and grant["expires_at"] > now
        )
    except (AttributeError, KeyError, TypeError, OSError, ValueError, RuntimeError):
        return False
