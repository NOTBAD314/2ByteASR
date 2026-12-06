"""Wire the real async completion signal into isolated completion-page fixtures."""
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtWidgets import QWidget,QStackedWidget


def bind_completion(shell,page):
    shell.pages = QStackedWidget(shell)
    for widget in (QWidget(),QWidget(),page):
        shell.pages.addWidget(widget)
    shell.pages.setCurrentIndex(1)
    shell._completion_loaded.connect(shell._completion_received)
    original=shell._handle_result
    def deliver(result,prepared=None):
        original(result,prepared)
        if prepared is None:
            deadline=time.monotonic()+10
            while getattr(shell,'_pending_completion',None) is result:
                if time.monotonic()>deadline:
                    raise AssertionError('completion worker did not return')
                QApplication.processEvents()
                time.sleep(.005)
    shell._handle_result=deliver
