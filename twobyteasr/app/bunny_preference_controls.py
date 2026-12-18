"""Resident and sound controls apply independently of permission form edits."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from ..i18n import bind_text
from . import bunny_audio_policy, bunny_events


def add_live_controls(dialog, layout, section, row, toggle, hints):
    display = section(layout, '显示与行为 · 即时保存')
    audio = dialog.bunny_sound_rows = section(layout, '声音与互动 · 即时保存')
    sound = bunny_audio_policy.load()

    def write(key, value, control=None):
        if key in sound:
            bunny_audio_policy.save({key: value})
        else:
            from . import bunny_resident
            change = {key: value}
            if key == 'resident' and value:
                change['quiet_day'] = ''
            bunny_events.save(change)
            parent = dialog.parentWidget()
            if parent is not None:
                bunny_resident.refresh_visibility(parent.window())
        if control is not None:
            dialog.accept_external_value(control)

    def switch(area, key, name, label, note=''):
        button = toggle(sound[key] if key in sound else hints.get(key, True))
        setattr(dialog, 'bunny_' + key, button)
        button.setObjectName(name)
        bind_text(button, label, property='accessibleName')
        row(area, label, button, note)
        button.toggled.connect(lambda value: write(key, value, button))

    switch(display, 'resident', 'bunnyResidentSetting', '常驻显示兔白',
           '关闭后不再自动出现。仍可从「问问兔白」临时唤出。')
    switch(display, 'hide_in_studio', 'bunnyHideInStudio', '进入字幕工作台时自动隐藏',
           '离开工作台后恢复常驻显示，不挡住剪辑按钮。')
    switch(display, 'animate', 'bunnyAnimate', '兔白登场与退场动画')
    for track, name, title, note in (
        ('effects', 'Effects', '动作与互动音效', '走路、跳跃、碰撞、摸头和呼噜'),
        ('voice', 'Voice', '兔白说话音', '聊天与教学播报，不影响工程音轨和导出'),
    ):
        switch(audio, 'mute_' + track, 'bunnyMute' + name, '静音' + title, note)
        key = track + '_volume'
        strip = QWidget()
        line = QHBoxLayout(strip)
        line.setContentsMargins(0, 0, 0, 0)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName('bunny' + name + 'Volume')
        slider.setMinimumWidth(144)
        slider.setMinimumHeight(24)
        slider.setStyleSheet(
            'QSlider{border:0;background:transparent;padding:0 2px}'
            'QSlider::groove:horizontal{height:4px;background:palette(mid);border-radius:2px}'
            'QSlider::sub-page:horizontal{background:palette(highlight);border-radius:2px}'
            'QSlider::handle:horizontal{width:14px;margin:-6px 0;background:palette(text);'
            'border:1px solid palette(base);border-radius:8px}'
            'QSlider::handle:horizontal:focus{border:2px solid palette(highlight)}')
        slider.setRange(0, 100)
        slider.setValue(sound[key])
        bind_text(slider, title + '音量', property='accessibleName')
        value = QLabel(f'{slider.value()}%')
        value.setMinimumWidth(value.fontMetrics().horizontalAdvance('100%') + 8)
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(slider)
        line.addWidget(value)
        row(audio, title + '音量', strip)
        setattr(dialog, 'bunny_' + key, slider)
        slider.valueChanged.connect(lambda n, label=value: label.setText(f'{n}%'))
        slider.valueChanged.connect(lambda n, setting=key: write(setting, n))
