"""Packaged-program check of 兔白's sounds (2026-12-11: her purr and three sound styles).

A daily's acceptance audit calls ``run(window, output, check, settle, result)`` inside the real app
(source or frozen, isolated data). It covers what packaging can break; her reactions themselves are
checked from source by ``scripts/verify_bunny_purr_headed.py``.

* B1: the sound bank the program reads holds every style's own sounds (every variant), and when frozen
  it is the one next to the program.
* B2: her audio process (the program itself with ``--mascot-audio``) opens the sound device on its own
  within a few seconds — it used to wait for her first sound — then gets a purr breath on the 'purr'
  channel in the bunny and the cat style, and fades that channel.
* B3: settings → 兔白权限 shows 「兔白声音风格」 with 小兔 / 小猫 / 安静, 小兔 chosen.
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path


def run(window, output: Path, check, settle, result) -> None:
    for step in (bank, audio, setting):
        began = time.monotonic()
        try:
            step(window, output, check, settle, result)
        except Exception:  # noqa: BLE001
            result['errors'].append(f'bunny {step.__name__}: ' + traceback.format_exc())
        result['metrics'][f'bunny_{step.__name__}_s'] = round(time.monotonic() - began, 1)


def bank(_window, _output, check, _settle, result):
    import zipfile
    from ..app import bunny_sfx
    from ..app.bunny_sound_recipes import NAMES, STYLES, VARIANTS, own
    path = Path(bunny_sfx._bank_path())
    inside = True
    if result.get('frozen'):
        inside = path.resolve().is_relative_to(Path(sys.executable).resolve().parent)
    names = set(zipfile.ZipFile(path).namelist()) if path.is_file() else set()
    wanted = {bunny_sfx.bank_key(name, style, variant) for style in STYLES for name in NAMES if own(name, style)
              for variant in range(VARIANTS)}
    missing = sorted(wanted - names)
    detail = dict(path=str(path), bytes=path.stat().st_size if path.is_file() else None, keys=len(names),
                  wanted=len(wanted), missing=missing[:8], inside=inside)
    result['metrics']['bunny_bank'] = detail
    check(f'B1: 声音包有三套风格各自的 {len(wanted)} 段声音（含三种呼噜），冻结时在程序旁边',
          path.is_file() and inside and not missing, detail)


def audio(_window, _output, check, settle, result):
    import os
    from ..app.tour_mascot import MascotVoice, set_voice_enabled
    os.environ['TWOBYTEASR_BUNNY_ENTRY_AUDIT'] = '1'     # her audio process answers every request
    set_voice_enabled(True)
    voice = MascotVoice()
    live = voice._audio
    try:
        began = time.monotonic()
        voice.warm_up()
        opened = settle(12000, until=lambda: live.device_status is not None or live._failed)
        opened_s = round(time.monotonic() - began, 2)
        device = dict(live.device_status or {})
        check('B2: 她的播放进程自己打开声卡，不等第一个声音（12 秒内）',
              opened and device.get('result') == 'started',
              dict(seconds=opened_s, device=device, failed=live._failed))
        heard = {}
        for style in ('bunny', 'cat'):
            live.last_pcm = None
            sent = voice.play_effect('purr', 0, 1.0, 1.0, style, 'purr')
            settle(4000, until=lambda: live.last_pcm is not None)
            heard[style] = dict(sent=sent, receipt=dict(live.last_pcm or {}))
        check('B2: 小兔和小猫两种呼噜都送到播放进程的「purr」声道',
              all(item['sent'] and item['receipt'].get('effect') == 'purr' and item['receipt'].get('style') == style
                  and item['receipt'].get('channel') == 'purr' and int(item['receipt'].get('pcm_bytes') or 0) > 48000
                  for style, item in heard.items()), heard)
        live.last_fade = None
        faded = voice.fade_channel('purr', 0.5)
        settle(3000, until=lambda: live.last_fade is not None)
        receipt = dict(live.last_fade or {})
        check('B2: 停手时「purr」声道在播放进程里淡出', faded and receipt.get('channel') == 'purr',
              dict(sent=faded, receipt=receipt))
        result['metrics']['bunny_audio'] = dict(opened_s=opened_s, device=device, heard=heard, fade=receipt)
    finally:
        voice.close()
        settle(600)


def setting(window, output, check, settle, result):
    from PySide6.QtWidgets import QComboBox, QScrollArea
    from ..app.application_settings_ui import ApplicationSettingsDialog
    folder = output / 'bunny-settings-root'
    folder.mkdir(exist_ok=True)
    dialog = ApplicationSettingsDialog(window, {}, folder, browse=lambda *a: None,
                                       clear_recent=lambda: None, reset_layout=lambda: None)
    try:
        dialog.resize(980, 760)
        dialog.show()
        opened = dialog.ensure_section('兔白权限')
        settle(900)
        combo = dialog.findChild(QComboBox, 'bunnySoundStyleSetting')
        items = [] if combo is None else [combo.itemData(i) for i in range(combo.count())]
        labels = [] if combo is None else [combo.itemText(i) for i in range(combo.count())]
        if combo is not None:
            area = combo.parentWidget()
            while area is not None and not isinstance(area, QScrollArea):
                area = area.parentWidget()
            if area is not None:
                area.ensureWidgetVisible(combo, 0, 200)
            settle(600)
        dialog.grab().save(str(output / 'bunny-sound-style-setting.png'))
        result['shots'].append('bunny-sound-style-setting.png')
        check('B3: 设置 → 兔白权限有「兔白声音风格」：小兔 / 小猫 / 安静，默认小兔',
              opened and items == ['bunny', 'cat', 'quiet'] and combo.currentData() == 'bunny',
              dict(opened=opened, items=items, labels=labels,
                   current=None if combo is None else combo.currentData()))
    finally:
        dialog.hide()
        dialog.deleteLater()
        settle(400)
