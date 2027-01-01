"""Desktop startup metadata and a single, validated recognition service handoff."""
from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import sys
import threading

_initial_settings = None
_initial_settings_lock = threading.RLock()


def settings_for_runtime(load):
    """Share one settings object even if an ASR stage starts before Home."""
    global _initial_settings
    with _initial_settings_lock:
        if _initial_settings is None:
            _initial_settings = load()
        return _initial_settings


def _object(path, *, strict=False):
    try:
        value = json.loads(Path(path).read_text("utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if strict:
            raise
        return {}
    if strict and not isinstance(value, dict):
        raise ValueError("词库文件格式无效，未写入")
    return value if isinstance(value, dict) else {}


def _learned(path):
    """The user's glossary for a reader: a damaged file answers with its spare copy."""
    from ..storage import kept_copy
    try:
        return kept_copy.load(path) or {}
    except (OSError, ValueError):
        return {}


class HomeSummary:
    """Only the data needed for the first real Home, including enabled-library counts."""
    def __init__(self, root, settings):
        from ..glossary import catalog_metadata as catalog
        self.RUNTIME_SETTINGS, self.RUNTIME_SETTINGS_PATH, self.RUNTIME_SETTINGS_WARNINGS = settings
        self.canonicalize_runtime_game_name = catalog.canonicalize_runtime_game_name
        self.runtime_game_identity = catalog.runtime_game_identity
        self.BUILTIN_GAME_PROFILES = catalog.BUILTIN_GAME_PROFILES
        self._glossary_entry_key = catalog.entry_key
        self.learned_mapping_provenance = catalog.mapping_provenance
        self.SCRIPT_DIR = str(root)
        local = Path(os.environ.get("LOCALAPPDATA", root)) / "2ByteASR"
        self.GAME_PROFILES_PATH = str(root / "game_profiles.json")
        self.LEARNED_TERMS_PATH = str(local / "learned_game_terms.json")
        self._profiles = _object(self.GAME_PROFILES_PATH).get("profiles",{})
        if not isinstance(self._profiles, dict):
            self._profiles = {}
        personal = _learned(self.LEARNED_TERMS_PATH)
        self._hidden = set(map(str,personal.get("hidden_profile_ids", ())))
        self._catalog = catalog.catalog_rows(self._profiles, personal.get("games", {}), self._hidden)
        games = personal.get("games", {})
        if not isinstance(games, dict):
            games = {}
        self._names = tuple(entry.get("game", "") for entry in games.values() if isinstance(entry, dict))
        self._recent = catalog.recent_games(local / "content_profiles.json")
        self._display = {row["id"]:row["name"] for row in self._catalog}
        # Exact counts for a user who enabled a glossary before closing Home
        # use the same immutable snapshot builder as a task.
        self._personal = personal if self.RUNTIME_SETTINGS.get("glossary", {}).get("enabled_glossary_ids") else None

    def _profile_lexicon_paths_for(self, profile):
        from ..glossary.catalog_metadata import profile_lexicon_paths
        return profile_lexicon_paths(profile,self.SCRIPT_DIR)

    def load_runtime_game_history(self):
        return self._recent

    def load_game_profiles(self):
        return self._profiles

    def learned_game_names(self):
        return self._names

    def load_learned_term_payload(self, *, strict=False):
        if strict:
            return _object(self.LEARNED_TERMS_PATH, strict=True)
        if self._personal is None:
            return _learned(self.LEARNED_TERMS_PATH)
        return self._personal

    def _learned_term_payload_view(self):
        return self.load_learned_term_payload()

    def glossary_catalog(self):
        return self._catalog

    def resolve_glossary_identity(self, value):
        from ..glossary.catalog_metadata import resolve_identity
        return resolve_identity(value,self._catalog)

    def glossary_display_name(self,value):
        return self._display.get(self.resolve_glossary_identity(value),str(value or ""))

    def is_runtime_game_profile_hidden(self,value):
        return self.runtime_game_identity(self.canonicalize_runtime_game_name(value)) in self._hidden


class DeferredModule:
    def __init__(self, services, index):
        object.__setattr__(self, "services", services)
        object.__setattr__(self, "index", index)

    def __getattr__(self, name):
        if self.index == 0 and self.services.modules is None:
            summary = self.services.summary
            if summary is not None and hasattr(summary, name):
                return getattr(summary, name)
        return getattr(self.services.require()[self.index], name)

    def __setattr__(self, name, value):
        setattr(self.services.require()[self.index], name, value)


class RecognitionUnavailable(RuntimeError):
    """A foreground recognition request can report exactly what failed."""


class RecognitionEntry:
    def __init__(self, root, launcher, build, *, on_verified=None):
        from ..storage.settings import load_runtime_settings
        core = sys.modules.get("subtitle_core")
        # A background import can already be visible without having bound the settings yet.
        settings = ((core.RUNTIME_SETTINGS, core.RUNTIME_SETTINGS_PATH, core.RUNTIME_SETTINGS_WARNINGS)
                    if hasattr(core, "RUNTIME_SETTINGS_WARNINGS") else settings_for_runtime(load_runtime_settings))
        self.summary = HomeSummary(root, settings)
        self.launcher, self.build = launcher, build
        self._on_verified = on_verified
        self.lock = threading.RLock()
        self.modules = None
        self.legacy, self.pipeline = DeferredModule(self, 0), DeferredModule(self, 1)
        self._warming = False
        self._warm_lock = threading.Lock()

    def require(self):
        global _initial_settings
        if self.modules is not None:
            return self.modules
        with self.lock:
            if self.modules is None:
                loaded = []
                for name in ("subtitle_core", "moss_firered_pipeline"):
                    try:
                        loaded.append(importlib.import_module(name))
                    except Exception as exc:
                        raise RecognitionUnavailable(f"识别模块 {name} 加载失败：{exc}") from exc
                core, pipeline = loaded
                try:
                    pipeline.verify_pipeline_contract(core, self.launcher, self.build)
                except Exception as exc:
                    raise RecognitionUnavailable(f"识别入口契约检查失败：{exc}") from exc
                if self._on_verified is not None:
                    self._on_verified()
                self.modules = core, pipeline
                self.summary = None
                with _initial_settings_lock:
                    _initial_settings = None
        return self.modules

    def prewarm(self):
        with self._warm_lock:
            if self.modules is not None or self._warming:
                return
            self._warming = True
        def warm():
            try:
                self.require()
                from ..diagnostics.startup_trace import mark
                mark('RECOGNITION_PREWARM_FINISHED')
                from ..system.environment import ensure_environment_ready
                import copy
                core, _ = self.modules
                ensure_environment_ready(copy.deepcopy(core.RUNTIME_SETTINGS))
            except Exception as exc:
                # A retry through the recognition entry reports the failing role.
                print(f"[识别预热] {exc}",file=sys.stderr)
            finally:
                with self._warm_lock:
                    self._warming = False
        threading.Thread(target=warm, name="recognition-import", daemon=True).start()
