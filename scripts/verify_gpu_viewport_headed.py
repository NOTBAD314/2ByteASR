"""在真实窗口里检查 GPU 视图部件（GpuViewportWidget）。

打开一个置顶的小窗口约 12 秒，不抢焦点、不动鼠标：播放演示场景（背景 + 三张不同远近的卡片 +
绑在空对象上的双节点摄像机），截取屏幕上视图所在的区域与引擎离屏渲染的同一帧对照，然后依次
改窗口大小、隐藏再显示、换父级、连同父级一起销毁，最后检查引擎不可用时的提示。

用法（源码树根目录）::

    python -X utf8 scripts/verify_gpu_viewport_headed.py --out <目录>

退出码 0 表示全部通过。结果写到 <目录>/gpu_viewport.json，截图写到 <目录>/gpu_viewport.png。
需要先构建引擎：python -X utf8 scripts/build_native_engine.py。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

COMPOSITION = (1280, 720)


def demo_scene(seconds: float):
    """背景视频位 + 三张不同 Z 的卡片 + 绑在空对象上的双节点摄像机；空对象绕 Y 轴来回摆。"""
    from twobyteasr.playback.gpu_scene import Camera, Card, Layer, Null, Scene, Transform, flat_card
    width, height = COMPOSITION
    swing = 28.0 * math.sin(seconds * 1.6)
    centre = [width / 2, height / 2, 0.0]
    cards = []
    for name, x, z in (('far', -330.0, 420.0), ('middle', 0.0, 0.0), ('near', 330.0, -260.0)):
        cards.append(Layer(name, Card(name, [-180.0, -120.0, 360.0, 240.0]), is_3d=True,
                           transform=Transform(position=[width / 2 + x, height / 2 + 20, z])))
    return Scene(width, height, time_seconds=seconds, background=[0.0, 0.0, 0.0, 1.0], active_camera='camera', layers=[
        flat_card('background', 'background', 0, 0, width, height),
        *cards,
        Layer('rig', Null(), is_3d=True, transform=Transform(position=centre, rotation=[0.0, swing, 0.0])),
        # 摄像机绑在空对象上：位置和目标点都是空对象自己坐标系里的值，目标点就是空对象的原点。
        Layer('camera', Camera(mode='two_node', point_of_interest=[0.0, 0.0, 0.0], focal_length_mm=35.0), parent_id='rig', is_3d=True,
              transform=Transform(position=[0.0, -60.0, -1250.0])),
    ])


def upload_pictures(engine) -> None:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
    width, height = COMPOSITION
    background = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(background)
    gradient = QLinearGradient(0, 0, 0, height)
    gradient.setColorAt(0.0, QColor(28, 36, 58))
    gradient.setColorAt(1.0, QColor(70, 52, 80))
    painter.fillRect(background.rect(), gradient)
    painter.end()
    engine.upload('background', width, height, background.constBits())
    for name, colour, letter in (('far', QColor(230, 90, 70), 'A'), ('middle', QColor(80, 190, 110), 'B'), ('near', QColor(70, 130, 235), 'C')):
        card = QImage(360, 240, QImage.Format.Format_ARGB32_Premultiplied)
        card.fill(Qt.GlobalColor.transparent)
        painter = QPainter(card)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        painter.drawRoundedRect(QRect(0, 0, 360, 240), 22, 22)
        painter.setPen(QColor(255, 255, 255))
        font = QFont()
        font.setPixelSize(150)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRect(0, 0, 360, 240), Qt.AlignmentFlag.AlignCenter, letter)
        painter.end()
        engine.upload(name, 360, 240, card.constBits())


def fit(frame, window):
    (fw, fh), (ww, wh) = frame, window
    if ww * fh <= wh * fw:
        width, height = ww, ww * fh / fw
    else:
        width, height = wh * fw / fh, wh
    return (ww - width) / 2, (wh - height) / 2, width, height


def small_bytes(image):
    """缩到 96×54 再比，避开缩放滤镜和边缘的细小差异。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    small = image.convertToFormat(QImage.Format.Format_RGB32).scaled(
        96, 54, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return bytes(small.constBits())


class FailingEngine:
    """一台建不出窗口表面的引擎：视图应当给出提示而不是崩溃。"""

    def create_surface(self, *_args, **_kwargs):
        raise RuntimeError('simulated: this adapter cannot present to the window')

    def destroy_surface(self, _surface):
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import QEventLoop, QRectF, Qt, QTimer
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

    from twobyteasr.playback import gpu_engine
    from twobyteasr.studio.gpu_viewport import GpuViewportWidget

    app = QApplication.instance() or QApplication(sys.argv[:1])
    results = {}
    engine = gpu_engine.shared()
    if engine is None:
        print(json.dumps({'error': gpu_engine.status()}, ensure_ascii=False, indent=2))
        return 2
    results['adapter'] = gpu_engine.status()['adapter']
    upload_pictures(engine)

    window = QWidget()
    window.setWindowTitle('GPU viewport check')
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    layout = QVBoxLayout(window)
    header = QLabel('Qt 画的标题栏：下面这块由 GPU 引擎直接画进原生窗口')
    footer = QLabel('Qt 画的底栏')
    holder = QWidget()
    holder_layout = QVBoxLayout(holder)
    holder_layout.setContentsMargins(0, 0, 0, 0)
    viewport = GpuViewportWidget()
    holder_layout.addWidget(viewport)
    layout.addWidget(header)
    layout.addWidget(holder, 1)
    layout.addWidget(footer)
    window.resize(960, 620)
    window.move(80, 80)
    failures = []
    viewport.unavailable.connect(failures.append)
    window.show()

    def wait(milliseconds):
        loop = QEventLoop()
        QTimer.singleShot(milliseconds, loop.quit)
        loop.exec()

    def play(seconds):
        """每 16 ms 换一帧场景；返回显示出的帧数和界面线程两次定时之间最长的间隔。"""
        started = time.perf_counter()
        before = viewport.frames_shown()
        last = [started]
        longest = [0.0]
        timer = QTimer()
        timer.setInterval(16)
        timer.setTimerType(Qt.TimerType.PreciseTimer)

        def tick():
            now = time.perf_counter()
            longest[0] = max(longest[0], now - last[0])
            last[0] = now
            viewport.show_scene(demo_scene(now - started))

        timer.timeout.connect(tick)
        timer.start()
        wait(int(seconds * 1000))
        timer.stop()
        elapsed = time.perf_counter() - started
        shown = viewport.frames_shown() - before
        return {'frames': shown, 'seconds': round(elapsed, 2), 'frames_per_second': round(shown / elapsed, 1),
                'longest_ui_gap_ms': round(longest[0] * 1000, 1)}

    # 软件渲染器（没有显卡时的后备）慢得多，只要求它出得来画面。
    software = results['adapter']['device_type'] == 'Cpu'
    enough = (lambda seconds: 2) if software else (lambda seconds: int(seconds * 15))

    # 0. 第一帧：第一次要先探测显卡能不能直接上屏，等它出来再计时。
    started = time.perf_counter()
    viewport.show_scene(demo_scene(0.0))
    while viewport.frames_shown() == 0 and not failures and time.perf_counter() - started < 20:
        wait(50)
    results['first_frame'] = {'seconds': round(time.perf_counter() - started, 2), 'mode': viewport.mode(),
                              'presents_to_windows': gpu_engine.status()['presents_to_windows'],
                              'passed': viewport.frames_shown() > 0}

    # 1. 播放：有画面出来，界面线程不被拖住。
    results['playback'] = play(2.0)
    results['playback']['passed'] = results['playback']['frames'] >= enough(2.0) and results['playback']['longest_ui_gap_ms'] < 120

    # 2. 屏幕上的像素就是引擎渲染的那一帧。
    still = demo_scene(0.6)
    before_still = viewport.frames_shown()
    viewport.show_scene(still)
    settled = time.perf_counter()
    last_count = before_still
    while time.perf_counter() - settled < 6:        # 等这一帧真的上屏：帧数涨过，并且安静了一会儿
        wait(100)
        if viewport.frames_shown() != last_count:
            last_count, quiet_since = viewport.frames_shown(), time.perf_counter()
        elif last_count > before_still and time.perf_counter() - quiet_since > (1.2 if software else 0.4):
            break
    ratio = viewport.devicePixelRatioF()
    physical = (round(viewport.width() * ratio), round(viewport.height() * ratio))
    origin = viewport.mapToGlobal(viewport.rect().topLeft())
    screen = window.screen()
    grabbed = screen.grabWindow(0, origin.x() - screen.geometry().x(), origin.y() - screen.geometry().y(),
                                viewport.width(), viewport.height()).toImage()
    grabbed.save(str(args.out / 'gpu_viewport.png'))
    report = engine.render(still.to_json())
    frame = QImage(engine.read(), report['width'], report['height'], report['width'] * 4, QImage.Format.Format_ARGB32_Premultiplied)
    expected = QImage(physical[0], physical[1], QImage.Format.Format_RGB32)
    expected.fill(Qt.GlobalColor.black)
    painter = QPainter(expected)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(*fit((report['width'], report['height']), physical)), frame)
    painter.end()
    expected.save(str(args.out / 'gpu_viewport_expected.png'))
    a, b = small_bytes(grabbed), small_bytes(expected)
    differences = [abs(x - y) for index, (x, y) in enumerate(zip(a, b)) if index % 4 != 3]
    results['on_screen'] = {'viewport_physical_size': physical, 'scale_factor': ratio,
                            'mean_difference': round(sum(differences) / len(differences), 2), 'worst_difference': max(differences),
                            'layers_drawn': report['layers_drawn'], 'runs': report['runs']}
    results['on_screen']['passed'] = results['on_screen']['mean_difference'] < 4.0 and report['layers_drawn'] == 4

    # 3. 改窗口大小后继续出画面。
    window.resize(720, 520)
    wait(300)
    results['after_resize'] = play(0.8)
    results['after_resize']['passed'] = results['after_resize']['frames'] >= enough(0.8)

    # 4. 隐藏再显示。
    viewport.hide()
    wait(200)
    hidden_frames = viewport.frames_shown()
    viewport.show_scene(demo_scene(1.0))
    wait(200)
    stayed_quiet = viewport.frames_shown() == hidden_frames
    viewport.show()
    wait(200)
    results['after_hide_and_show'] = play(0.8)
    results['after_hide_and_show']['no_frames_while_hidden'] = stayed_quiet
    results['after_hide_and_show']['passed'] = results['after_hide_and_show']['frames'] >= enough(0.8) and stayed_quiet

    # 5. 换父级（原生窗口可能被换掉）。
    other = QWidget()
    other_layout = QVBoxLayout(other)
    other_layout.setContentsMargins(0, 0, 0, 0)
    layout.insertWidget(2, other, 1)
    other_layout.addWidget(viewport)
    wait(300)
    results['after_reparent'] = play(0.8)
    results['after_reparent']['passed'] = results['after_reparent']['frames'] >= enough(0.8)

    # 6. 引擎建不出窗口表面：给提示，不崩溃。
    broken = GpuViewportWidget(engine=FailingEngine(), mode='surface')
    reasons = []
    broken.unavailable.connect(reasons.append)
    holder_layout.addWidget(broken)
    broken.show_scene(demo_scene(0.0))
    wait(500)
    notice = broken.findChild(QLabel, 'gpuViewportNotice')
    results['unavailable_notice'] = {'reason': reasons[:1], 'text_shown': notice.text() if notice.isVisible() else ''}
    results['unavailable_notice']['passed'] = bool(reasons) and 'simulated' in results['unavailable_notice']['text_shown']

    # 7. 还在播放时连同父级一起销毁。
    viewport.show_scene(demo_scene(2.0))
    other.deleteLater()
    wait(400)
    results['destroyed_while_visible'] = {'passed': True, 'driver_errors': engine.take_driver_errors()}
    results['destroyed_while_visible']['passed'] = not results['destroyed_while_visible']['driver_errors']

    window.close()
    wait(200)
    results['unexpected_failures'] = failures
    results['passed'] = not failures and all(value.get('passed', True) for value in results.values() if isinstance(value, dict))
    text = json.dumps(results, ensure_ascii=False, indent=2)
    (args.out / 'gpu_viewport.json').write_text(text + '\n', encoding='utf-8', newline='\n')
    print(text)
    return 0 if results['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
