"""推荐搭配: which set of models is in use, and what a chip, a card or a cell of the book changes (2026-12-20).

User: the sets say what goes together, and every model in them stays changeable. A recommended set is never
overwritten: what differs from it is counted (改了 N 处), can be put back (还原) or kept as one's own
(存成我的, a ``ProjectProfile``). A set chosen here is saved at once, also when its files are still to be
downloaded; the card then says so and offers the download.

The state is the window's own (the saved ``models`` settings and the active profile). The one thing kept
here is which recommended set the models started from: ``ui.recognition_pairing`` in the settings.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, replace

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMessageBox

from ..i18n import tr
from ..recognition.recognition_plans import CLOUD_MODELS, matching_plan, plan_options, recognition_plan
from .pairing_sets import CONFIG_KEYS, ROLES, ModelSet, catalog_model, language_group, name_of, short_list

PLAN, MINE = "plan", "mine"
REVIEWERS = ("local", "whisper_turbo", "sensevoice")       # what the switch turns on when nothing was chosen before


class PairingDesk(QObject):
    def __init__(self, window, strip):
        super().__init__(window)
        self.window, self.strip = window, strip
        self._reviewer = ""             # the last review model that was on
        self._origin = ""               # the recommended set that was last in use as it is
        self._from_book = ""            # a set of the book that came into the row: it keeps its place there
        self._popup = None
        strip.chosen.connect(self.use)
        strip.save_requested.connect(self.save_as_mine)
        strip.book_requested.connect(self.open_book)

    # ---- what is in use ---------------------------------------------------------------
    def spoken(self) -> str:
        if self.window.__dict__.get("recognition_language") is None:
            return ""
        return str(self.window._subtitle_language_options()["recognition_language"] or "")

    def host(self):
        host = self.window.__dict__.get("_home_host_profile")
        if host is None:
            from ..recognition.recognition_choices import host_profile
            host = self.window._home_host_profile = host_profile()
        return host

    def models(self) -> ModelSet:
        window = self.window
        if "qwen_asr_api_url" not in window.__dict__:       # the model form is built after the page stands
            return ModelSet.of_settings(window.legacy.RUNTIME_SETTINGS.get("models"))
        return ModelSet(*window._shown_asr_backends(), provider=str(window.qwen_asr_api_provider.currentData() or ""),
                        model=window.qwen_asr_api_model.text().strip(), url=window.qwen_asr_api_url.text().strip())

    def _kept(self) -> str:
        key = str((self.window.legacy.RUNTIME_SETTINGS.get("ui") or {}).get("recognition_pairing") or "")
        return key if any(plan.key == key for plan in plan_options()) else ""

    def base(self) -> tuple[str, str]:
        """(PLAN or MINE, its key) the models started from; ("", "") when they are a set of their own."""
        profile = self.window.current_project_profile
        if profile is not None:
            return MINE, profile.id
        models, kept = self.models(), self._kept() or self._origin
        away = len(self._changed(models, PLAN, kept)) if kept else 3
        if away:
            exact = matching_plan(models.primary, models.timeline, models.review, self.spoken(), models.provider, models.model)
            if exact != "custom" and away > 1:
                return PLAN, exact          # chosen somewhere else (the first-run window, the assistant)
        return (PLAN, kept) if away < 3 else ("", "")

    def main_plans(self) -> list:
        """The sets of the strip. A computer that cannot run one gets 没有显卡，或录音很长 instead."""
        from ..recognition.recognition_choices import unavailable_on_host
        plans = list(plan_options("main"))
        fits = [plan for plan in plans if not unavailable_on_host("primary", plan.primary, self.host())]
        return fits if len(fits) == len(plans) else [recognition_plan("cloud_long"), *fits]

    def set_of(self, kind: str, key: str) -> ModelSet:
        if kind == PLAN:
            return ModelSet.of_plan(recognition_plan(key), self.spoken(), self.host())
        return set_of_profile(self.window.profile_store.get(key) if kind == MINE else None, self.models())

    def _changed(self, models: ModelSet, kind: str, key: str) -> tuple[str, ...]:
        if not kind:
            return ()
        if kind == MINE:
            profile = self.window.current_project_profile
            return models.changed(set_of_profile(profile, models)) if profile is not None and profile.id == key else ()
        timelines = recognition_plan(key).timelines
        return tuple(role for role in models.changed(self.set_of(PLAN, key))
                     if not (role == "timeline" and models.timeline in timelines))

    def changed(self) -> tuple[str, ...]:
        return self._changed(self.models(), *self.base())

    def recommended(self, role: str) -> str:
        """The model the recommended set in use has here; of one's own set, what its language would get."""
        kind, key = self.base()
        if kind != PLAN:
            key = {"zh": "quality", "ja": "japanese"}.get(language_group(self.spoken()), "english")
        return self.set_of(PLAN, key).value(role)

    # ---- changing it ------------------------------------------------------------------
    def service_for(self, cloud: str) -> str:
        """The service for a cloud model: the saved one when it runs it, else one with a key, else the first."""
        from .bunny_pairings import saved_key
        models = self.window.legacy.RUNTIME_SETTINGS.get("models") or {}
        offered, saved = CLOUD_MODELS[cloud].providers, str(models.get("qwen_asr_api_provider") or "")
        order = [saved, *offered] if saved in offered else list(offered)
        return next((service for service in order if saved_key(service, models)), order[0])

    def endpoint(self, target: ModelSet) -> dict[str, str]:
        """The service, protocol, model and address for ``target`` (nothing when it uses no cloud service)."""
        if "api" not in (target.primary, target.review):
            return {}
        from .ui import ASR_API_PRESETS
        saved = self.window.legacy.RUNTIME_SETTINGS.get("models") or {}
        cloud = target.cloud()
        provider = self.service_for(cloud) if cloud else target.provider
        preset = ASR_API_PRESETS.get(provider)
        if preset is None or not provider:
            return {}
        ours = provider == saved.get("qwen_asr_api_provider")
        model, url = (str(saved.get(f"qwen_asr_api_{name}") or "") if ours else "" for name in ("model", "url"))
        if cloud and not CLOUD_MODELS[cloud].is_it(provider, model or None):
            model = ""
        if provider == "qwen_audio_4" and not url:
            from ..providers.qwen4_asr import starting_url
            url = starting_url(str(saved.get("qwen_asr_api_url") or ""))    # the site whose key is already here
        return {"qwen_asr_api_provider": provider, "qwen_asr_api_protocol": str(preset["protocol"]),
                "qwen_asr_api_model": model or str(preset["model"]) or target.model,
                "qwen_asr_api_url": url or str(preset["url"]) or target.url}

    def apply(self, target: ModelSet, base: str = "") -> bool:
        """Use these models from now on. ``base``: the recommended set they started from."""
        window = self.window
        if window._run_in_progress or (window.worker is not None and window.worker.isRunning()):
            QMessageBox.information(window, tr("任务运行中"), tr("这次识别结束后再换模型。"))
            return False
        from . import ui
        values = {**window._asr_values(), **{CONFIG_KEYS[role]: getattr(target, role) for role in ROLES},
                  **self.endpoint(target)}
        try:
            ui.persist_asr_configuration(window.legacy, values)
        except Exception as exc:  # noqa: BLE001 - an address that does not fit, or an unwritable disk
            QMessageBox.warning(window, tr("没有换成"), str(exc))
            return False
        self._keep_base(base)
        self._activate_aligner(target)
        window._asr_config_dirty = False
        window._keep_in_active_profile(values)
        self.show_saved()
        window._refresh_workshop_after_asr_change()
        return True

    def _activate_aligner(self, target: ModelSet) -> None:
        """Qwen3 对齐 means its Ultra version once that has passed its check here (as 使用 in the workshop does)."""
        if target.timeline != "qwen_aligner" or self.window.legacy.RUNTIME_SETTINGS["models"].get("qwen_alignment_profile"):
            return
        from ..recognition.qwen_upgrade import activate_if_ready
        settings = copy.deepcopy(self.window.legacy.RUNTIME_SETTINGS)
        if activate_if_ready(settings, persist=False):
            self._save(settings)

    def _keep_base(self, key: str) -> None:
        if key == self._kept():
            return
        settings = copy.deepcopy(self.window.legacy.RUNTIME_SETTINGS)
        settings.setdefault("ui", {})["recognition_pairing"] = key
        self._save(settings)

    def _save(self, settings: dict) -> None:
        from ..storage.settings import save_runtime_settings
        try:
            settings, _path, warnings = save_runtime_settings(settings)
        except (OSError, ValueError, RuntimeError):
            return                      # only where the models started from; they themselves are saved
        self.window.legacy.adopt_profile_runtime_settings(settings, warnings)

    def keep_base_of_change(self) -> None:
        """The models were changed outside this page: remember what they started from before that."""
        kind, key = self.base()
        if kind == PLAN:
            self._keep_base(key)

    def show_saved(self) -> None:
        """Bring the window's selectors and cards to the saved settings."""
        window = self.window
        from . import ui
        saved = window.legacy.RUNTIME_SETTINGS
        applying, window._applying_profile = getattr(window, "_applying_profile", False), True
        try:
            window._apply_profile_asr_config(saved.get("models") or {}, persist=False)
            window._missing_saved_asr_backends = ui.populate_available_asr_choices(
                window.primary_asr_backend, window.qwen_asr_backend, window.firered_asr_backend, saved,
                installed=window._cached_home_model_keys(), scan_status=window._home_scan_status)
        finally:
            window._applying_profile = applying
        window._refresh_recognition_recommendation()
        window._apply_asr_backend_mode()

    def use(self, kind: str, key: str) -> None:
        """Change to a recommended set or to one of one's own."""
        window = self.window
        window._ensure_recognition_page()
        if kind == MINE:
            window.project_profile_combo.setCurrentIndex(window.project_profile_combo.findData(key))
            self.refresh()
            return
        if window.current_project_profile is not None:
            window.project_profile_combo.setCurrentIndex(0)     # asks first when something is unsaved
            if window.current_project_profile is not None:
                self.refresh()
                return
        plan = recognition_plan(key)
        if self.apply(self.set_of(PLAN, key), base=key) and plan.cloud:
            window._remind_plan_api_key(plan)
        self.refresh()

    def set_role(self, role: str, value: str) -> None:
        self.window._ensure_recognition_page()
        kind, key = self.base()
        if self.apply(self.models().with_role(role, value), base=key if kind == PLAN else "") and value.startswith("cloud:"):
            cloud = value.partition(":")[2]         # a cheaper or older model may be in no recommended set
            plan = next((plan for plan in plan_options() if plan.cloud == cloud),
                        replace(recognition_plan("custom"), key=value, cloud=cloud))
            self.window._remind_plan_api_key(plan)

    def restore(self, role: str) -> None:
        kind, key = self.base()
        if kind:
            self.set_role(role, self.set_of(kind, key).value(role))

    # ---- the review switch --------------------------------------------------------------
    def reviewer(self) -> str:
        """The model that reviews when the switch is on."""
        review = self.models().review
        if review != "off":
            return review
        if self._reviewer:
            return self._reviewer
        kind, key = self.base()
        wanted = self.set_of(kind, key).review if kind else "off"
        if wanted != "off":
            return wanted
        from ..recognition.recognition_choices import unavailable_on_host
        return next((value for value in REVIEWERS if not unavailable_on_host("review", value, self.host())), REVIEWERS[0])

    def switch_review(self, on: bool) -> None:
        reviewer = self.reviewer()
        self.set_role("review", reviewer if on else "off")
        self._reviewer = reviewer
        self.refresh()

    # ---- what the page shows ------------------------------------------------------------
    def refresh(self) -> None:
        """The strip, 还原 on the cards and the switch. Called whenever the cards are written."""
        models = self.models()
        if models.review != "off":
            self._reviewer = models.review
        kind, key = self.base()
        changed = self._changed(models, kind, key)
        if kind == PLAN and not changed:
            self._origin = key
        plans = [(plan.key, tr(plan.label)) for plan in self.main_plans()]
        if kind == PLAN and key not in dict(plans):
            self._from_book = key
        if self._from_book and self._from_book not in dict(plans):
            plans.append((self._from_book, tr(recognition_plan(self._from_book).label)))
        profiles = self.window.__dict__.get("_project_profiles", ())
        mine = [(profile.id, profile.name) for profile in profiles]
        self.strip.show_sets(plans, mine, (kind, key), len(changed), own=not kind and models.primary != "none")
        sets = [self.set_of(PLAN, plan) for plan, _label in plans] + [set_of_profile(profile, models) for profile in profiles]
        self.window.recognition_plan.set_other_names(
            tr(name_of(role, one.value(role), one)).partition(" · ")[0] for one in sets for role in ROLES)
        cards = self.window.recognition_plan.cards
        for role, card in cards.items():
            card.set_changed(role in changed and not (role == "review" and models.review == "off"))
        self._show_review(cards["review"], models)

    def _show_review(self, card, models: ModelSet) -> None:
        on = models.review != "off"
        card.set_switch(on)
        card.set_off(not on)
        if on:
            card.set_note("再听一遍挑错词 · 适合 10 分钟左右的素材")
            return
        reviewer = self.reviewer()
        card.set_state(tr(name_of("review", reviewer, models)), "", "", "muted")
        card.set_model(catalog_model("review", reviewer, models.provider))
        card.set_note("只转写一遍 · 长素材省很多时间")

    # ---- windows ------------------------------------------------------------------------
    def open_models(self, role: str) -> None:
        """The short list under a model card, as wide as the card."""
        from .home_pairing import ModelPopup
        if self._popup is None:
            self._popup = ModelPopup(self.window)
            self._popup.picked.connect(self.set_role)
            self._popup.all_requested.connect(self.window._open_model_picker)
        self.window._ensure_recognition_page()
        models, plan = self.models(), None
        kind, key = self.base()
        if kind == PLAN:
            plan = recognition_plan(key)
        current = models.value(role)
        self._popup.open_at(self.window.recognition_plan.cards[role], role,
                            short_list(role, language_group(self.spoken(), plan), current), current,
                            self.recommended(role), models, self.host())

    def open_book(self) -> None:
        self.window._ensure_recognition_page()
        from .pairing_book import PairingBook
        book = PairingBook(self)

        def retire_book():
            # The host detaches reusable sheets. This one is single-use and may
            # still be draining its worker when the close animation finishes.
            panel = book.guide
            if panel is not None and panel.process is not None:
                panel.process.destroyed.connect(book.deleteLater)
                panel.stop()
            else:
                book.deleteLater()
            self.refresh()

        self.window._modal_host.show_content(book, size=book.wanted_size(), min_size=(760, 420), bare=True,
                                             on_closed=retire_book, animate_card=True)

    # ---- one's own sets -------------------------------------------------------------------
    def add_mine(self, name: str, models: ModelSet, note: str = "", source=None):
        """Keep ``models`` as a set of one's own, with the window's other settings (or ``source``'s).
        The set in use stays the one in use."""
        store = self.window.profile_store
        last, taken = store.last_selected_id(), {profile.name.casefold() for profile in store.list()}
        free, number = name, 2
        while free.casefold() in taken:
            free, number = f"{name} {number}", number + 1
        values = asdict(source) if source is not None else self.window._profile_configuration()
        for key in ("id", "name", "created_at", "updated_at", "last_used_at", "use_count"):
            values.pop(key, None)
        values.update(self._role_fields(models), recognition_plan="custom", note=note,
                      asr_config={**values["asr_config"], **self._config(models)})
        profile = store.create(free, **values)
        store.set_last_selected(last)
        self.window._refresh_project_profile_combo()
        return profile

    def _config(self, models: ModelSet) -> dict[str, str]:
        return {**{CONFIG_KEYS[role]: getattr(models, role) for role in ROLES}, **self.endpoint(models)}

    @staticmethod
    def _role_fields(models: ModelSet) -> dict[str, str]:
        return {"primary_asr": models.primary, "timestamp_model": models.timeline, "evidence_model": models.review}

    def change_mine(self, profile, role: str, value: str) -> None:
        if self.in_use(MINE, profile.id):
            self.set_role(role, value)
            return
        models = set_of_profile(profile, self.models()).with_role(role, value)
        self.window.profile_store.update(profile.id, **self._role_fields(models), recognition_plan="custom",
                                         asr_config={**profile.asr_config, **self._config(models)})

    def edit_mine(self, profile_id: str, **fields) -> None:
        """Name and note: they change nothing that is in use."""
        window = self.window
        profile = window.profile_store.rename(profile_id, fields["name"]) if "name" in fields else None
        if "note" in fields:
            profile = window.profile_store.update(profile_id, note=fields["note"])
        if self.in_use(MINE, profile_id):
            window.current_project_profile = profile
        window._refresh_project_profile_combo()

    def delete_mine(self, profile_id: str) -> None:
        self.window.profile_store.delete(profile_id)
        if self.in_use(MINE, profile_id):
            self.window.current_project_profile = None      # the models stay as they are
        self.window._refresh_project_profile_combo()

    def in_use(self, kind: str, key: str) -> bool:
        return self.base() == (kind, key)

    def save_as_mine(self) -> None:
        self.window._save_project_profile_as()
        self.refresh()


def set_of_profile(profile, models: ModelSet) -> ModelSet:
    """The models of a saved set. An old one without its service keeps the current service."""
    if profile is None:
        return models
    config = dict(profile.asr_config or {})
    for key, value in (("primary_asr_backend", profile.primary_asr), ("firered_asr_backend", profile.timestamp_model),
                       ("qwen_asr_backend", profile.evidence_model)):
        config.setdefault(key, value)
    if not config.get("qwen_asr_api_provider"):
        config.update(qwen_asr_api_provider=models.provider, qwen_asr_api_model=models.model, qwen_asr_api_url=models.url)
    return ModelSet.of_settings(config)


__all__ = ["MINE", "PLAN", "PairingDesk", "set_of_profile"]
