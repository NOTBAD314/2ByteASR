"""Which folder the documents beside a project file are in (puppets, painted strokes, code clips)."""
from __future__ import annotations

import re
from pathlib import Path

_RECOVERY_POINT = re.compile(r'[0-9a-f]{24}(\.[A-Za-z0-9]+)?\.2byteproj')


def project_folder_for(project_path: Path | str | None) -> Path | None:
    """The folder whose ``puppets/`` belongs to a project file; backups and the project's own
    ``autosave/`` recovery points share their project's (a user's project that merely sits in a
    folder named ``autosave`` keeps that folder)."""
    if project_path is None:
        return None
    path = Path(project_path)
    if path.parent.name == 'backup' and path.name.endswith('.previous.2byteproj'):
        return path.parent.parent
    if path.parent.name == 'autosave' and _RECOVERY_POINT.fullmatch(path.name):
        return path.parent.parent
    return path.parent
