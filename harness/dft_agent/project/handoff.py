"""Preview-only matching of consumer requirements to verified inventory."""
import re


def matches(required: dict, recorded: dict) -> bool:
    """Require explicit identity, provenance and at least one pinned artifact."""
    if not isinstance(required, dict) or not isinstance(recorded, dict):
        return False
    if (type(required.get("schema")) is not int or required["schema"] != 1
            or recorded.get("verified") is not True or recorded.get("independent") is not True):
        return False
    if not {"definition", "version", "source"} <= required.keys():
        return False
    artifacts = False
    for key, value in required.items():
        if key != "schema" and (not isinstance(value, str) or not value.strip()):
            return False
        if key.endswith("_sha256"):
            if not re.fullmatch("[0-9a-f]{64}", value):
                return False
            artifacts |= key in {"netlist_sha256", "library_sha256", "tsdb_sha256", "patdb_sha256",
                                 "icl_sha256", "tcd_sha256", "pdl_sha256", "sdc_sha256"}
        if type(recorded.get(key)) is not type(value) or recorded[key] != value:
            return False
    return artifacts and ("instance" in required) == ("instance" in recorded)
