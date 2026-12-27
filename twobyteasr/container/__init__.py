"""Linux container entry points; desktop and user data contracts stay unchanged."""
import os
import sys


def in_container(platform: str | None = None) -> bool:
    """Whether the desktop runs in the Docker image (its Dockerfile says so)."""
    return (platform or sys.platform).startswith("linux") and os.environ.get("TWOBYTEASR_CONTAINER") == "1"
