"""Standalone rescue front end. QProcess is the only connection to the renderer."""
from pathlib import Path
import json
import sys
from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent


class Rescue(QWidget):
    def __init__(self, worker):
        super().__init__()
        self.worker = str(worker)
        self.resize(720, 460)
        self.setWindowTitle("兔白字幕 · 獨立救援匯出")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 21)
        layout.setSpacing(12)
        layout.addWidget(QLabel("<h2>救援匯出</h2>只讀取已儲存的工程。確認素材後才會開始壓制。"))
        self.inputs = []
        self.source, self.output = QLineEdit(), QLineEdit()
        for label, edit, fn in [("選取工程", self.source, self.choose), ("另存影片", self.output, self.save)]:
            row = QHBoxLayout()
            button = QPushButton(label)
            button.clicked.connect(fn)
            self.inputs.extend([edit, button])
            row.addWidget(edit)
            row.addWidget(button)
            layout.addLayout(row)
        self.source.setPlaceholderText("工程副本（.2byteproj）")
        self.output.setPlaceholderText("新 MP4 路徑，既有檔案不會被覆寫")
        self.shadow = QCheckBox("接受舊救援 ASS 的柔化字影差異")
        self.inputs.append(self.shadow)
        layout.addWidget(self.shadow)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)
        self.status = QLabel("全時間軸  ·  H.264 NVENC P4  ·  VBR 10 / 12 Mbps  ·  AAC 192 kbps")
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setValue(0)
        layout.addWidget(self.bar)
        actions = QHBoxLayout()
        self.cancel, self.start = QPushButton("取消"), QPushButton("檢查素材")
        self.cancel.setEnabled(False)
        self.start.setDefault(True)
        actions.addStretch()
        actions.addWidget(self.cancel)
        actions.addWidget(self.start)
        layout.addLayout(actions)
        self.process = QProcess(self)
        self.start.clicked.connect(self.begin)
        self.cancel.clicked.connect(self.stop)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.readyReadStandardError.connect(self.errors)
        self.process.finished.connect(self.finish)
        self.process.errorOccurred.connect(self.failed)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "選取工程", "", "工程 (*.2byteproj);;所有檔案 (*)")
        if path:
            self.source.setText(path)

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "另存影片", "", "影片 (*.mp4)")
        if path:
            self.output.setText(path)

    def begin(self):
        if self.process.state() != QProcess.NotRunning:
            self.process.write(b"render\n")
            self.start.setEnabled(False)
            self.status.setText("正在探測素材…")
            return
        self.done = self.stopped = False
        self.log.clear()
        self.bar.setValue(0)
        for widget in self.inputs + [self.start]:
            widget.setEnabled(False)
        self.cancel.setEnabled(True)
        self.status.setText("正在讀取工程…")
        args = ["-X", "utf8", str(HERE / "rescue.py"), self.source.text(), self.output.text(),
                "--worker", self.worker, "--confirm"]
        if self.shadow.isChecked():
            args.append("--rescue-ass")
        self.process.start(sys.executable, args)

    def stop(self):
        self.stopped = True
        self.process.write(b"cancel\n")
        self.status.setText("正在取消…")
        self.start.setEnabled(False)
        self.cancel.setEnabled(False)

    def read(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            try:
                e = json.loads(line)
            except ValueError:
                self.log.appendPlainText(line.decode("utf8", "replace"))
                continue
            kind = e.get("event")
            if kind == "planned":
                self.log.appendPlainText(f"{e['clips']} 段畫面，{e['tracks']} 條音軌，{e['captions']} 條字幕")
                for a in e["assets"]:
                    self.log.appendPlainText(a["path"])
                self.log.appendPlainText("輸出 → " + e["output"])
            elif kind == "confirm" and not self.stopped:
                self.status.setText("請核對上方素材和輸出位置")
                self.start.setText("確認匯出")
                self.start.setEnabled(True)
            elif kind == "refused":
                self.log.appendPlainText(e["reason"])
            elif kind == "progress" and not self.stopped:
                self.bar.setMaximum(e["total_frames"])
                self.bar.setValue(e["frames"])
                self.status.setText(f"{e['stage']}  ·  已編碼 {e['frames']} / {e['total_frames']} 幀"
                                    f"  ·  本組 {e['speed'] or '—'}×")
            elif kind == "done":
                self.done = True

    def errors(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip())

    def failed(self, error):
        if error == QProcess.FailedToStart:
            self.log.appendPlainText(self.process.errorString())
            self.finish(1)

    def finish(self, code):
        self.read()
        for widget in self.inputs + [self.start]:
            widget.setEnabled(True)
        self.start.setText("檢查素材")
        self.cancel.setEnabled(False)
        self.status.setText("匯出完成" if code == 0 and self.done else
                            "已取消" if self.stopped else "匯出未完成，請查看上方訊息")

    def closeEvent(self, event):
        if self.process.state() != QProcess.NotRunning:
            self.stop()
            event.ignore()
        else:
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Rescue(sys.argv[1] if len(sys.argv) > 1 else HERE / "target/release/twobyte-render-worker.exe")
    window.show()
    sys.exit(app.exec())
