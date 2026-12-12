"""SQLite file URIs for local, mapped-drive and UNC read-only databases."""
from pathlib import Path, PurePath


def read_only_uri(path):
    path = path if isinstance(path, PurePath) else Path(path)
    if not path.is_absolute():
        path = Path(path).absolute()
    uri = path.as_uri()
    # SQLite rejects a non-local authority. Keep the host in the UNC path.
    if uri.startswith('file://') and not uri.startswith('file:///'):
        uri = 'file:////' + uri[len('file://'):]
    return uri + '?mode=ro'
