"""Optional preview preferences, shared by the settings dialog and playback."""
import os

_current = None
_profile = "preview"
_auto = False


def configure(raw):
    global _current,_profile,_auto
    _profile="exact" if raw.get("render_cache_profile")=="exact" else "preview"
    _auto=raw.get("render_cache_auto") is True
    def bounded(name, default, maximum):
        try:
            return min(maximum,max(1,int(raw.get(name,default))))
        except (TypeError, ValueError, OverflowError):
            return default
    _current = (bool(raw.get('render_cache',True)),bounded('replay_mib',1536,16384),
                bounded('render_cache_gib',4,512))
    return _current


def options():
    if _current is None:
        from ..storage.settings import load_runtime_settings
        try:
            raw=load_runtime_settings()[0].get('performance') or {}
        except (OSError,ValueError,TypeError):
            raw={}
        configure(raw)
    return (False,*_current[1:]) if os.environ.get('TWOBYTEASR_RENDER_CACHE')=='0' else _current


def profile():
    options()
    return _profile


def automatic():
    """Whether the paused studio renders slow sections on its own (off unless chosen).

    Manual 「渲染工作区」 and playback of already rendered blocks follow ``options()`` only.
    """
    return bool(options()[0] and _auto)
