"""One catalog entry for the visible Studio AI actions page and command palette."""
from __future__ import annotations

from ..recognition.nextgen_delivery import enabled


def director_entry(action, group, scope):
    return action("director", group, "多模态导演", "高能、运镜、声纹与画面词", "fa5s.video",
                  frozenset({scope}), lambda page, _scope: open_dialog(page),
                  ("导演", "声纹", "叠话", "运镜", "画面词", "director", "daoyan"),
                  unsupported="对整个工程运行")


def open_dialog(page):
    if not enabled() or getattr(page, "project", None) is None:
        return None
    dialog = getattr(page, "_director_dialog", None)
    if dialog and not dialog._alive():
        dialog.close()
        dialog = None
    if dialog is None:
        from .director_panel import DirectorDialog
        dialog = DirectorDialog(page)
        page._director_dialog = dialog
        dialog.finished.connect(lambda: setattr(page, "_director_dialog", None))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
