"""Server-wide switches inherited by spawned workers on startup."""
import os


def enabled(name):
    return os.environ.get("CADENCE_" + name, "1").lower() in {"1", "true", "yes", "on"}


TITLES = enabled("TITLES")
CONTINUITY = enabled("CONTINUITY")
SEMANTIC_GUARD = enabled("SEMANTIC_GUARD")
