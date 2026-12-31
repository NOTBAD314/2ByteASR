"""Real Qt smoke. All inputs, preferences and output live under a new test root."""
import os
from pathlib import Path
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
base = root.parents[1] / "tmp" if root.parent.name == "sources" else root / "tmp"
base.mkdir(exist_ok=True)
sandbox = Path(tempfile.mkdtemp(dir=base, prefix="center-ui-"))
os.environ["TWOBYTEASR_TEST_ROOT"] = str(sandbox)
from twobyteasr.test_isolation import install, install_pytest_network_guard
install()
install_pytest_network_guard()
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from twobyteasr.app import ui
from quick_start import PIPELINE_BUILD_ID
from twobyteasr.app.recognition_entry import RecognitionEntry
from twobyteasr.design.icon_fonts import install as install_fonts

app = QApplication([])
entry = RecognitionEntry(root, str(root/"quick_start.py"), PIPELINE_BUILD_ID)
install_fonts()
window = ui.MainWindow([], entry.legacy, entry.pipeline, None)
window.show()
print(sandbox, flush=True)
samples = []
timer = QTimer(interval=16)
timer.timeout.connect(lambda: samples.append(time.monotonic()))
timer.start()


def pump(done, timeout=12):
    limit = time.monotonic()+timeout
    while time.monotonic()<limit:
        app.processEvents()
        if done():
            return
        time.sleep(.004)
    raise AssertionError("timeout")


pump(lambda: window.isVisible() and window.task_center_button.isVisible())
window.grab().scaledToWidth(970).save(str(sandbox/"home.png"))
window.task_center_button.click()
panel = window.user_tasks
try:
    pump(lambda: panel.isVisible())
    folder = sandbox/"media"
    folder.mkdir()
    for i in range(6):
        (folder/f"片段 {i+1}.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n",encoding="utf8")
    panel.steps = ["quality","text"]
    panel.plan.setText("流程  ·  检查 SRT 字幕 等 2 步")
    panel.enqueue([str(folder)])
    samples.clear()
    panel.hide()
    pump(lambda: len(list(folder.glob("*.txt")))>=2)
    window.task_center_button.click()
    pump(lambda: sum(r["state"]=="Completed" for r in panel.records.values())==12)
    panel.table.setCurrentItem(panel.table.topLevelItem(0))
    assert panel.actions["open"].isEnabled() and not panel.actions["retry"].isEnabled()
    panel.grab().save(str(sandbox/"panel.png"))
    print("platform",app.platformName(),"frames",len(samples),"max_gap_ms",
          round(1000*max(b-a for a,b in zip(samples,samples[1:]))),flush=True)
finally:
    panel.service.shutdown()
    assert not panel.service.thread.is_alive()
    window.hide()
    app.processEvents()



from twobyteasr.app.task_center_ui import Panel
standalone = Panel(sandbox/"independent")
standalone.show()
try:
    samples.clear()
    standalone.service.send("mode", "仅空闲时")
    standalone.last_edit = time.monotonic()+30
    standalone.refresh()
    standalone.steps = ["quality"]
    sample = sandbox/"standalone.srt"
    sample.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n",encoding="utf8")
    standalone.enqueue([str(sample)])
    pump(lambda: standalone.table.topLevelItemCount()==1)
    standalone.table.setCurrentItem(standalone.table.topLevelItem(0))
    for action, expected in [("pause","Paused"),("resume","WaitingForResource"),("cancel","Cancelled")]:
        assert standalone.actions[action].isEnabled(), action
        standalone.actions[action].click()
        pump(lambda: standalone.current()["state"]==expected)
    standalone.service.send("mode","平衡")
    standalone.actions["retry"].click()
    pump(lambda: standalone.current()["state"]=="Completed")
    assert standalone.current()["attempt"]==1
    print("standalone pause/resume/cancel/retry passed","max_gap_ms",
          round(1000*max(b-a for a,b in zip(samples,samples[1:]))))
finally:
    standalone.service.shutdown()
    standalone.hide()
