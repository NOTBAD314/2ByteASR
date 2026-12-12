"""Independent subscriptions to the same GUI event-loop heartbeat."""
from PySide6.QtCore import QCoreApplication,QObject,QTimer,Qt,Signal


class GuiHeartbeat(QObject):
    timeout=Signal()

    def __init__(self,parent,interval=50):
        super().__init__(parent)
        self.ms=interval
        self.connection=None
        self._owner=None

    def start(self):
        if self.connection is not None:return
        app=QCoreApplication.instance()
        if app is None:return
        timers=vars(app).setdefault('_twobyte_heartbeats',{})
        if self.ms not in timers:
            timer=QTimer(app);timer.setTimerType(Qt.PreciseTimer);timer.setInterval(self.ms)
            timers[self.ms]=timer
        self._owner=timer=timers[self.ms]
        self.connection=timer.timeout.connect(self.timeout)
        if not timer.isActive():timer.start()

    def stop(self):
        if self.connection is None:return
        timer=self._owner
        QObject.disconnect(self.connection)
        self.connection=self._owner=None
        if timer.receivers('2timeout()')==0:timer.stop()

    def isActive(self):
        return self.connection is not None

    def interval(self):
        return self.ms
