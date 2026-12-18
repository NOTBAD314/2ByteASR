"""Edit Bunny's outbound services independently of incoming MCP permissions."""
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from ..i18n import tr
from ..local_mcp.mcp_external_client import load_servers, save_servers


class ExternalServersDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("兔白的外部 MCP 服务"))
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        notice = QLabel(tr("只添加你信任的服务。查找工具时会联网或启动所填程序，调用工具前会逐次确认。"
                           "配置以明文保存在本机，请勿填入密钥。这里单独保存，立即生效。"))
        notice.setWordWrap(True)
        layout.addWidget(notice)
        example = QLabel(tr("配置示例（http 表示 Streamable HTTP，清空服务请填 {}）") +
                         '\n{\n  "本机": {"transport":"stdio", "command":"程序路径", "args":["参数"]},'
                         '\n  "远端": {"transport":"http", "url":"https://example.org/mcp"},'
                         '\n  "旧版": {"transport":"sse", "url":"https://example.org/sse"}\n}')
        example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(example)
        servers, recovered = load_servers()
        self.editor = QPlainTextEdit(json.dumps(servers, indent=2, ensure_ascii=False))
        self.editor.setAccessibleName(tr("外部 MCP 服务配置"))
        layout.addWidget(self.editor, 1)
        self.status = QLabel(tr("配置损坏，已暂停连接。请核对恢复内容后再保存。") if recovered else "")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr("保存并启用"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        try:
            save_servers(json.loads(self.editor.toPlainText()))
        except json.JSONDecodeError as exc:
            self.status.setText(tr("请检查 JSON 第 {line} 行第 {col} 列。", line=exc.lineno, col=exc.colno))
        except (OSError, ValueError, RecursionError) as exc:
            self.status.setText(str(exc))
        else:
            super().accept()
