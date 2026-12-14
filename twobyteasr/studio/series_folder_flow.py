"""Series folder (draft 2, picked by the user on 2026-12-10): what the harvest window, the scheme card's
four pages, the 「建一份方案」 card and the 「新一集」 prompt do.

User, 12-10: 「專名與術語的常用方案怎麼是主頁識別方案的？而不是術語庫的啊 這是做什麼用的？然後我認為這邊也能跟
術語收割結合起來讓這個更好用。」 A scheme is one series' folder: its own term library (the first of
``glossary_ids``; the rest are shared libraries it also uses), its cast and its subtitle style. The
episode's new words are one page of it, accepted into that library without choosing one per word.

Glossary writes go through ``subtitle_core`` (``glossary/scheme_glossary.py``); scheme writes through
``SeriesStore``; project writes through ``studio_finish_flow``'s undoable project setting.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..glossary import scheme_glossary
from ..projects.series_guess import episode_label, guess_series, media_folder, series_title
from ..projects.series_store import SeriesStore, has_saved_style, is_unused_profile_copy
from . import studio_finish_flow as finish


# ------------------------------------------------------------------ the bound scheme
def bound_scheme(page: Any, store: SeriesStore | None = None):
    """(store, the scheme this project is bound to or None); never the borrowed last-used one."""
    store = store or SeriesStore()
    sid = finish.binding_id(getattr(page, "project", None))
    return store, (store.get(sid) if sid else None)


def own_glossary(rec: Any) -> str:
    ids = list(getattr(rec, "glossary_ids", ()) or ())
    return str(ids[0]) if ids else ""


def _catalog() -> dict[str, str]:
    return dict(finish.glossary_catalog_labels())


def _title_hint(page: Any) -> str:
    """The project's title without its extension (``finish._project_title`` is the title as stored)."""
    return finish.scheme_name_hint(getattr(page, "project", None))


def new_library_name(page: Any, rec: Any = None) -> str:
    base = str(getattr(rec, "name", "") or "") or series_title(_title_hint(page))
    return f"{base} · 专名"


def note_episode(store: SeriesStore, rec: Any, project: Any) -> None:
    """Remember which episode (title and video folder) used the scheme, for the 「新一集」 guess.

    Adds one ``provenance`` row of kind ``episode_bound``; nothing else in the scheme changes."""
    if rec is None or project is None:
        return
    title = finish._project_title(project)
    folder = media_folder(str(getattr(getattr(project, "media", None), "path", "") or ""))
    latest = store.get(rec.id) or rec
    if any(row.get("kind") == "episode_bound" and row.get("episode") == title and row.get("folder", "") == folder
           for row in latest.provenance):
        return
    latest.provenance.append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "kind": "episode_bound", "episode": title[:80], "folder": folder})
    store.save(latest)


# ------------------------------------------------------------------ harvest: where words go
def harvest_destinations(page: Any, card: Any = None) -> list[dict[str, str]]:
    """The 「收进」 choices for one card, default first.

    The scheme's own library; then libraries the card was recorded against, the episode uses or the
    scheme shares; with no library at all (or a scheme without its own), a new one made on accept."""
    catalog = _catalog()
    _store, rec = bound_scheme(page)
    own = own_glossary(rec)
    rows: list[dict[str, str]] = []
    if own and own in catalog:
        rows.append({"id": own, "name": catalog[own], "kind": "scheme", "tag": "方案的术语库"})
    wanted: list[str] = []
    if card is not None:
        wanted += [str(getattr(card, "binding", "") or "")] + [str(g) for g in getattr(card, "options", ()) or ()]
    wanted += finish.project_glossaries(page)[0]
    wanted += [str(g) for g in (getattr(rec, "glossary_ids", ()) or ())[1:]]
    shared_tag = "共用的词库，别的系列也会用到" if rec is not None else "本片在用的词库"
    for gid in dict.fromkeys(wanted):
        if gid and gid in catalog and gid != own and len(rows) < 3:
            rows.append({"id": gid, "name": catalog[gid], "kind": "shared", "tag": shared_tag})
    if not own or own not in catalog:
        name = new_library_name(page, rec)
        rows.append({"id": "new:" + name, "name": name, "kind": "new",
                     "tag": "新建这个方案自己的术语库" if rec is not None else "还没有词库，收下时新建"})
    return rows


def harvest_target_name(page: Any) -> str:
    """What the harvest window's 「收进 · …」 chip names: the bound scheme, else the library the words
    go to ('' when there is none)."""
    _store, rec = bound_scheme(page)
    if rec is not None:
        return str(rec.name)
    first = harvest_destinations(page)
    return str(first[0]["name"]) if first else ""


def ensure_library(page: Any, destination: str) -> str:
    """A real library id for ``destination``; 「new:<名字>」 creates it, makes it the bound scheme's own
    library and adds it to this episode's libraries (undoable)."""
    if not str(destination).startswith("new:"):
        return str(destination)
    gid = scheme_glossary.create_library(str(destination)[4:])
    store, rec = bound_scheme(page)
    if rec is not None:
        rec.glossary_ids = [gid] + [g for g in rec.glossary_ids if g != gid]
        store.save(rec)
    ids, source = finish.project_glossaries(page)
    current = list(ids) if source != "none" else []
    if gid not in current:
        finish._set_project_setting(page, "本片使用新建的术语库", glossary_ids=[gid] + current)
    return gid


def _remember_new_terms(page: Any, terms) -> None:
    project = getattr(page, "project", None)
    if project is None:
        return
    store = page.__dict__.setdefault("_scheme_new_terms", {}) if hasattr(page, "__dict__") else {}
    store.setdefault(project.project_id, set()).update(str(term) for term in terms if str(term))


def new_terms(page: Any) -> set[str]:
    """Words added to the scheme's library from this episode (harvest accepted here + 「加一个词」)."""
    project = getattr(page, "project", None)
    if project is None:
        return set()
    added = set(getattr(page, "_scheme_new_terms", {}).get(project.project_id, ()))
    result = getattr(getattr(page, "_term_harvest", None), "result", None)
    return added | set(getattr(result, "accepted_terms", ()) or ())


def accept_harvest(page: Any, selections) -> bool:
    """Accept ``(card, destination, category, aliases, term)`` rows on the evidence writer."""
    from ..glossary.glossary_harvest_ui import accept_cards
    service = getattr(page, "_term_harvest", None)
    if service is None or not selections:
        return False
    made: dict[str, str] = {}
    rows = []
    for card, destination, category, aliases, term in selections:
        if str(destination).startswith("new:"):
            destination = made.setdefault(destination, ensure_library(page, destination))
        rows.append((card, destination, category, tuple(aliases), str(term)))
    _follow_writes(page, service)
    started = service.submit(accept_cards, tuple(rows), _catalog())
    if started:
        _remember_new_terms(page, (row[4] for row in rows))
    return bool(started)


def accept_default(page: Any, cards) -> bool:
    """「收下」 / 「全部收下」 on the scheme card: each card as found, into its default library."""
    rows = []
    for card in cards:
        choices = harvest_destinations(page, card)
        if choices:
            rows.append((card, choices[0]["id"], card.category, card.aliases, card.term))
    return accept_harvest(page, rows)


def dismiss_harvest(page: Any, cards) -> bool:
    from ..glossary.glossary_harvest_ui import dismiss_cards
    service = getattr(page, "_term_harvest", None)
    if service is None:
        return False
    _follow_writes(page, service)
    return bool(service.submit(dismiss_cards, tuple(cards)))


def _follow_writes(page: Any, service: Any) -> None:
    """When a harvest write finishes, the panel re-reads (术语 page, counts) and says what happened."""
    listeners = getattr(service, "written_listeners", None)
    if not isinstance(listeners, list) or getattr(service, "_folder_follows", False):
        return
    service._folder_follows = True

    def written(message: str) -> None:
        finish.refresh_finish_checklist(page)
        finish._status(page, message)
    listeners.append(written)


def open_harvest(page: Any, card: Any = None) -> None:
    service = getattr(page, "_term_harvest", None)
    opener = getattr(service, "open_panel", None)
    if callable(opener):
        opener(card) if card is not None else opener()


def cue_starts(page: Any, cue_ids) -> dict[str, int]:
    from ..projects.document_read import read_records_only, root_of
    project = getattr(page, "project", None)
    if project is None:
        return {}
    root = root_of(project)
    wanted = [str(cid) for cid in cue_ids if cid]
    if root is not None:
        found = {cid: root.tree.get_by_id(cid) for cid in wanted}
    else:
        index = {cue.id: cue for cue in read_records_only(project)}
        found = {cid: index.get(cid) for cid in wanted}
    return {cid: int(getattr(cue, "start_ms", 0) or 0) for cid, cue in found.items() if cue is not None}


def jump_to_cue(page: Any, cue_id: str) -> bool:
    """Select the caption and move the playhead to it (the harvest window's time codes)."""
    starts = cue_starts(page, [cue_id])
    if cue_id not in starts:
        return False
    select = getattr(page, "select_cue", None)
    if callable(select):
        select(cue_id)
    seek = getattr(page, "_seek", None)
    if callable(seek):
        seek(starts[cue_id] / 1000.0)
    return True


# ------------------------------------------------------------------ the scheme card's pages
def _terms_stamp() -> tuple:
    try:
        import subtitle_core as legacy
        stat = Path(legacy.LEARNED_TERMS_PATH).stat()
        return (str(legacy.LEARNED_TERMS_PATH), stat.st_mtime_ns, stat.st_size)
    except (OSError, ImportError, AttributeError):
        return ("", 0, 0)


def library_rows(glossary_id: str) -> list[dict[str, Any]]:
    """The library's rows, read again only when the glossary file changed."""
    if not glossary_id:
        return []
    return _rows(glossary_id, _terms_stamp())


@lru_cache(maxsize=16)
def _rows(glossary_id: str, _stamp: tuple) -> list[dict[str, Any]]:
    return scheme_glossary.library_rows(glossary_id)


def _style_name(visual: dict) -> str:
    """The style preset's display name (schemes store its id; the name is looked up like the panel does)."""
    preset = str(visual.get("subtitle_style_preset") or visual.get("preset_id") or visual.get("preset") or "")
    try:
        from ..caption_style.style_presets import StylePresetStore
        style = StylePresetStore().all().get(preset)
        return str(getattr(style, "name", "") or visual.get("preset_name") or preset)
    except Exception:  # noqa: BLE001 - an unreadable preset store still names the preset by its id
        return str(visual.get("preset_name") or preset)


def scheme_view(page: Any, rec: Any, *, schemes=()) -> dict[str, Any]:
    """Everything the bound scheme card shows, as plain values."""
    from ..app.application_settings import series_episode_prompt_enabled
    catalog = _catalog()
    own = own_glossary(rec)
    shared = [(gid, catalog.get(gid, gid)) for gid in list(rec.glossary_ids)[1:]]
    style = rec.visual if isinstance(rec.visual, dict) else {}
    return {
        "id": rec.id, "name": rec.name,
        "episode": episode_label(rec, _title_hint(page)),
        "own": (own, catalog.get(own, own)) if own else None,
        "own_missing": bool(own) and own not in catalog,
        "shared": shared,
        "cast": [(member.name, member.color) for member in rec.cast],
        "style": _style_name(style) if has_saved_style(style) else "",
        "style_overrides": bool(style.get("style_overrides")),
        "auto": bool((rec.pipeline or {}).get("enabled")),
        "schemes": [(sid, name) for sid, name in schemes if sid != rec.id],
        "prompt": series_episode_prompt_enabled(),
        "new_library": new_library_name(page, rec),
    }


def create_view(page: Any, *, schemes=(), borrowed: str = "", visual=None) -> dict[str, Any]:
    """What the 「给这个系列建一份方案」 card prefills."""
    from ..app.application_settings import series_episode_prompt_enabled
    project = getattr(page, "project", None)
    ids, _source = finish.project_glossaries(page)
    catalog = _catalog()
    style = finish.current_style_visual(project) if visual is None else visual
    name = series_title(_title_hint(page))
    return {
        "name": name,
        "glossaries": [(gid, catalog[gid]) for gid in ids if gid in catalog]
                      + [(gid, label) for gid, label in catalog.items() if gid not in ids][:30],
        "cast": [row["name"] for row in finish._named_speakers(project)] if project is not None else [],
        "style": str(style.get("preset_name") or ""),
        "prompt": series_episode_prompt_enabled(),
        "schemes": list(schemes),
        "borrowed": borrowed,
    }


def add_word(page: Any, wrong: str, right: str) -> str:
    """「加一个词」 on the 术语 page: into the scheme's own library (made first when it has none)."""
    store, rec = bound_scheme(page)
    if rec is None:
        return "先给这个系列建一份方案。"
    right = str(right or "").strip()
    if not right:
        return "请填写规范词。"
    gid = own_glossary(rec)
    if not gid or gid not in _catalog():
        gid = ensure_library(page, "new:" + new_library_name(page, rec))
    try:
        added = scheme_glossary.add_word(gid, wrong, right)
    except (OSError, ValueError) as exc:
        return f"没加上：{exc}"
    _remember_new_terms(page, [right])
    name = scheme_glossary.library_name(gid)
    shown = f"{wrong.strip()} → {right}" if str(wrong or "").strip() and wrong.strip() != right else right
    return f"已把「{shown}」加进「{name}」。" if added else f"「{name}」里已经有「{shown}」了。"


def remove_word(page: Any, row: dict[str, Any]) -> str:
    """× on a 术语 row: delete the term from the scheme's library; 「撤销」 puts it back."""
    _store, rec = bound_scheme(page)
    gid = own_glossary(rec)
    term = str(row.get("term") or "")
    if not gid or not term:
        return ""
    try:
        edit = scheme_glossary.remove_term(gid, row)
    except (OSError, ValueError) as exc:
        return f"没删掉：{exc}"
    if not edit:
        return f"「{term}」已经不在「{scheme_glossary.library_name(gid)}」里了。"
    page._scheme_term_undo = (edit, term)
    hidden = "（内置词条，在术语库里隐藏）" if row.get("builtin") else ""
    return f"已从「{scheme_glossary.library_name(gid)}」删除「{term}」{hidden}。"


def undo_remove(page: Any) -> str:
    pending = getattr(page, "_scheme_term_undo", None)
    if not pending:
        return ""
    edit, term = pending
    page._scheme_term_undo = None
    try:
        scheme_glossary.undo_removal(edit)
    except (OSError, ValueError) as exc:
        return f"没能放回「{term}」：{exc}"
    return f"已放回「{term}」。"


def create_scheme(page: Any, form: dict[str, Any], *, store: SeriesStore | None = None):
    """「建好并用在本片」: a scheme with its own library, the episode's cast and style, bound here."""
    from ..app.application_settings import save_series_episode_prompt
    project = getattr(page, "project", None)
    if project is None:
        return None
    store = store or SeriesStore()
    name = " ".join(str(form.get("name") or "").split()) or series_title(_title_hint(page))
    rec = store.find_by_name(name) or store.create(name)
    choice = str(form.get("glossary") or "")
    ids, source = finish.project_glossaries(page)
    current = list(ids) if source != "none" else []
    own = ""
    if form.get("use_glossary", True):
        own = scheme_glossary.create_library(f"{name} · 专名") if choice in ("", "new") else choice
    library_order = [gid for gid in dict.fromkeys([own] + current) if gid]
    items: list[dict[str, Any]] = [{"kind": "glossary_link", "checked": True, "payload": {"glossary_id": gid}}
                                   for gid in library_order if gid not in rec.glossary_ids]
    if form.get("cast", True):
        items += [{"kind": "cast_add", "checked": True, "payload": row} for row in finish._named_speakers(project)]
    visual = finish.current_style_visual(project)
    if form.get("style", True) and visual:
        items.append({"kind": "visual", "checked": True, "payload": visual})
    rec = store.settle(rec.id, items, episode_label=finish._project_title(project))
    if own and rec.glossary_ids[:1] != [own]:
        rec.glossary_ids = [own] + [g for g in rec.glossary_ids if g != own]
        rec = store.save(rec)
    save_series_episode_prompt(bool(form.get("prompt", True)))
    project_ids = [gid for gid in dict.fromkeys(current + ([own] if own else [])) if gid]
    finish._set_project_setting(page, f"本片使用方案「{rec.name}」",
                                binding={"series_id": rec.id, "series_name": rec.name}, glossary_ids=project_ids)
    finish._after_bind(page, rec, store)   # last used, this episode noted, the 「新一集」 question gone
    finish.refresh_finish_checklist(page)
    parts = []
    if own:
        parts.append(f"术语库「{scheme_glossary.library_name(own)}」")
    if rec.cast:
        parts.append(f"人名 {len(rec.cast)} 位")
    if has_saved_style(rec.visual):
        parts.append(f"样式「{rec.visual.get('preset_name') or rec.visual.get('subtitle_style_preset')}」")
    finish._status(page, f"已建好「{rec.name}」并用在本片" + ("：" + "、".join(parts) if parts else "") + "。")
    return rec


def use_scheme(page: Any, series_id: str) -> str:
    """An existing scheme's chip, or 「套用」 on the 新一集 prompt: bind it and apply it once."""
    rec = finish.bind_scheme(page, series_id)
    if rec is None:
        return ""
    hide_episode_prompt(page)
    return finish.run_scheme_now(page)


def set_episode_prompt(enabled: bool) -> None:
    from ..app.application_settings import save_series_episode_prompt
    save_series_episode_prompt(bool(enabled))


# ------------------------------------------------------------------ 「这像是『X』的新一集」
def offered_schemes(store: SeriesStore, keep: str = "") -> list:
    return [rec for rec in store.list() if rec.id == keep or not is_unused_profile_copy(rec)]


def check_episode_prompt(page: Any, records=None) -> Any:
    """On opening a project: offer the scheme it most likely continues (or hide the prompt)."""
    from ..app.application_settings import series_episode_prompt_enabled
    project = getattr(page, "project", None)
    state = getattr(project, "studio_state", None) if project is not None else None
    guess = None
    if isinstance(state, dict) and not isinstance(state.get("series_binding"), dict) and series_episode_prompt_enabled():
        if records is None:
            records = offered_schemes(SeriesStore())
        declined = str(state.get("series_prompt_declined") or "")
        title = finish._project_title(project)
        path = str(getattr(getattr(project, "media", None), "path", "") or "")
        guess = guess_series(title, path, [rec for rec in records if rec.id != declined])
    from .series_episode_prompt import show_prompt
    show_prompt(page, guess)
    return guess


def hide_episode_prompt(page: Any) -> None:
    from .series_episode_prompt import show_prompt
    show_prompt(page, None)


def decline_episode_prompt(page: Any, series_id: str) -> None:
    """「不是」: this project is not asked about that scheme again (``studio_state["series_prompt_declined"]``).

    Written into the project's state without an undo step or a save of its own: it is kept with the
    next save of the project; until then it holds for this session."""
    project = getattr(page, "project", None)
    state = getattr(project, "studio_state", None) if project is not None else None
    if isinstance(state, dict) and series_id:
        state["series_prompt_declined"] = str(series_id)
    hide_episode_prompt(page)


def project_opened(page: Any) -> None:
    """Another project is in the panel: forget the last delete's undo and ask about the series again."""
    page._scheme_term_undo = None
    panel = getattr(page, "finish_checklist_panel", None)
    if panel is not None and hasattr(panel, "_term_undo_text"):
        panel._term_undo_text = ""
        panel._term_query = ""
    try:
        check_episode_prompt(page)
    except (OSError, ValueError):
        hide_episode_prompt(page)


# ------------------------------------------------------------------ the panel's signals
def install_panel_wiring(page: Any, panel: Any) -> None:
    """Connect the folder card and the 「建一份方案」 card (called once by ``install_studio_finish_wiring``)."""
    panel.folder_rows_provider = library_rows

    def refresh(message: str = "") -> None:
        finish.refresh_finish_checklist(page)
        if message:
            finish._status(page, message)

    def accept(cards) -> None:
        try:
            started = accept_default(page, tuple(cards))
        except (OSError, ValueError) as exc:   # making the scheme's new library failed
            from ..i18n import tr
            finish._status(page, tr("没收下：{error}", error=str(exc)[:120]))
            return
        if not started:
            finish._status(page, "上一步还没写完，稍等再点。")

    def dismiss(card) -> None:
        if not dismiss_harvest(page, (card,)):
            finish._status(page, "上一步还没写完，稍等再点。")

    def add(wrong: str, right: str) -> None:
        panel._term_undo_text = ""
        refresh(add_word(page, wrong, right))

    def remove(row) -> None:
        panel._term_undo_text = remove_word(page, row)
        refresh()

    def undo() -> None:
        panel._term_undo_text = ""
        refresh(undo_remove(page))

    def make_library() -> None:
        _store, rec = bound_scheme(page)
        if rec is None:
            return
        try:
            gid = ensure_library(page, "new:" + new_library_name(page, rec))
        except (OSError, ValueError) as exc:
            refresh(f"没建好：{exc}")
            return
        refresh(f"已新建「{scheme_glossary.library_name(gid)}」，作为「{rec.name}」自己的术语库。")

    def create(form) -> None:
        try:
            create_scheme(page, dict(form or {}))
        except (OSError, ValueError) as exc:
            finish._status(page, f"没建好：{exc}")

    def toggle_prompt(on: bool) -> None:
        set_episode_prompt(on)
        finish._status(page, "打开同系列的新工程时会问你要不要套用。" if on else "不再问「这像是哪个方案的新一集」。")

    panel.harvest_accept_requested.connect(accept)
    panel.harvest_dismiss_requested.connect(dismiss)
    panel.harvest_open_requested.connect(lambda card: open_harvest(page, card))
    panel.term_add_requested.connect(add)
    panel.term_remove_requested.connect(remove)
    panel.term_undo_requested.connect(undo)
    panel.library_create_requested.connect(make_library)
    panel.scheme_create_requested.connect(create)
    panel.scheme_use_requested.connect(lambda series_id: use_scheme(page, series_id))
    panel.episode_prompt_toggled.connect(toggle_prompt)


__all__ = [
    "accept_default", "accept_harvest", "add_word", "bound_scheme", "check_episode_prompt", "create_scheme",
    "create_view", "cue_starts", "decline_episode_prompt", "dismiss_harvest", "ensure_library",
    "harvest_destinations", "harvest_target_name", "install_panel_wiring", "jump_to_cue", "library_rows",
    "new_library_name", "new_terms", "note_episode", "offered_schemes", "open_harvest", "own_glossary",
    "project_opened", "remove_word", "scheme_view", "set_episode_prompt", "undo_remove", "use_scheme",
]
