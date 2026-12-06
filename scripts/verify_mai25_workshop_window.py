"""MAI-Transcribe 2.5 in the real workshop and setup dialog (2026-12-04).

Builds the real ModelWorkshopPage and ApiSetupDialog (isolated settings, no
keys, nothing sent), checks the 主力转写 order and the MAI channel switch, and
saves pictures to ``<project root>/tmp/mai25-20261204/`` for a visual check.

    python -X utf8 scripts/verify_mai25_workshop_window.py [--out DIR]
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(condition), detail))
    print(f"[MAI25] {'PASS' if condition else 'FAIL'} {label} {detail}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    project = ROOT.parents[1] if ROOT.parent.name == "sources" else ROOT
    parser.add_argument("--out", default=str(project / "tmp" / "mai25-20261204"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="mai25-")

    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    from twobyteasr.providers.api_setup_dialog import ApiSetupDialog, SetupHost

    app = QApplication.instance() or QApplication([])
    page = ModelWorkshopPage(ROOT, {"models": {"qwen_asr_backend": "off"}})
    page.resize(1440, 900)
    page.show()
    QTest.qWait(300)
    page._set_role("primary")
    QTest.qWait(300)
    shown = sorted((card for card in page._cards.values() if card.isVisibleTo(page)),
                   key=lambda card: card.mapTo(page, card.rect().topLeft()).y())
    keys = [card.model.key for card in shown]
    check("主力转写: MAI-Transcribe 2.5 is the first card", keys[:1] == ["mai_latest"], str(keys[:4]))
    check("主力转写: MOSS Pro is second", keys[1:2] == ["mosi_moss_pro"], str(keys[:4]))
    first = shown[0] if shown else None
    check("MAI card carries the recommendation badge",
          first is not None and first.recommendation_badge is not None and first.recommendation_badge.isVisibleTo(page))
    page.grab().save(str(out / "workshop-primary.png"))
    page._set_role("api")
    QTest.qWait(300)
    shown = sorted((card for card in page._cards.values() if card.isVisibleTo(page)),
                   key=lambda card: card.mapTo(page, card.rect().topLeft()).y())
    check("在线 API: MAI-Transcribe 2.5 is the first card", [c.model.key for c in shown][:1] == ["mai_latest"])
    page.grab().save(str(out / "workshop-api.png"))

    saved = []
    host = SetupHost(settings=lambda: {"models": {}}, saved_key=lambda provider, url: "",
                     saved_oss_credentials=lambda: ("", ""),
                     save=lambda provider, values, primary: (saved.append((provider, values)) or (True, "已保存。")))
    dialog = ApiSetupDialog(None, host, kind="asr", initial="openrouter_word")
    dialog.show()
    QTest.qWait(300)
    box = dialog.mai_channel_box
    check("setup: channel switch visible with three channels", box.isVisible() and box.count() == 3,
          str([box.itemText(i) for i in range(box.count())]))
    for index, name in ((0, "openrouter"), (1, "azure"), (2, "vercel")):
        box.setCurrentIndex(index)
        QTest.qWait(300)
        dialog._go(len(dialog._pages) - 1)   # the 贴上检查 step with the fields
        QTest.qWait(300)
        dialog.grab().save(str(out / f"setup-{name}.png"))
    box.setCurrentIndex(1)
    QTest.qWait(200)
    check("setup: Azure page has endpoint and key fields", {"url", "api_key"} <= set(dialog._fields),
          str(sorted(dialog._fields)))
    dialog.close()
    page.close()
    app.processEvents()
    failed = [label for label, ok, _ in RESULTS if not ok]
    print(f"[MAI25] {len(RESULTS) - len(failed)}/{len(RESULTS)} passed; pictures in {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
