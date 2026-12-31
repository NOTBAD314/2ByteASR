"""Give all CUDA lanes one interruptible tail budget and preserve native owners on timeout."""
from contextlib import ExitStack, contextmanager
import logging
from queue import Full
import threading
import time

from .export_failure import ExportFailure

FLUSH_SECONDS = 30.
STOP_SECONDS = 2.
POLL_SECONDS = .05


class DrainTimeout(ExportFailure):
    def __init__(self, resource):
        self.reclaimer = None
        super().__init__(f'{resource}未按时退出，已停止发布。仍在使用的资源将在调用返回后释放。',
                         stage='encode', category='stuck')


@contextmanager
def running_threads(workers, stop):
    """Stop and join earlier workers even if the OS refuses the next thread."""
    try:
        for worker in workers:
            worker.start()
        yield
    except BaseException:
        stop.set()
        raise
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.join()


def finish_encoders(lanes, halted, stop):
    """Send EOF without serialising lane flushes. Cancellation can arrive during either wait."""
    pending = [lane for lane in lanes if lane.worker is not None]
    sent = set()
    deadline = time.monotonic() + FLUSH_SECONDS
    stopping = False
    while pending:
        if not stopping and (halted() or any(lane.failure for lane in lanes)):
            stopping = True
            stop.set()
            deadline = min(deadline, time.monotonic()+STOP_SECONDS)
        for lane in pending:
            if not stopping and id(lane) not in sent:
                try:
                    lane.ready.put_nowait(None)
                except Full:
                    continue
                sent.add(id(lane))
        pending = [lane for lane in pending if lane.worker.is_alive()]
        if not pending:
            return
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            stop.set()
            raise DrainTimeout('显卡编码线程')
        pending[0].worker.join(min(POLL_SECONDS, remaining))


def release(pump, lanes, mux=None):
    """Release AV references before freeing the surfaces they borrow."""
    with ExitStack() as stack:
        stack.callback(pump.close)
        stack.callback(account, lanes)
        for lane in reversed(lanes):
            stack.callback(lane.close)
        if mux is not None:
            stack.callback(mux.close)


def account(lanes):
    """A picture comes back when its encoder is closed, so none may be out now. If one is, say so and collect as a last resort."""
    left = sum(lane.lent for lane in lanes)
    if left:
        import gc
        from .export_run_log import note_export
        gc.collect()
        note_export('card_pictures_left', dict(before=left, after=sum(lane.lent for lane in lanes)))


def defer_release(workers, cleanup):
    """Never close a handle under a blocked native caller, even after the job has failed."""
    def reap():
        try:
            for worker in workers:
                if worker.is_alive():
                    worker.join()
            cleanup()
        except Exception:
            logging.getLogger(__name__).exception('延后释放显卡导出资源失败')
    reclaimer = threading.Thread(target=reap, name='cuda-export-reclaim', daemon=True)
    reclaimer.start()
    return reclaimer


def retain_until_idle(pump, lanes, mux):
    # Pump.__init__ pushed a thread-local CUDA context. Transfer the cleanup
    # to a new thread, retaining the pool, decoder and shared NUT mux together.
    pump.driver.pop()
    def cleanup():
        pump.driver.push()
        release(pump, lanes, mux)
    return defer_release([lane.worker for lane in lanes if lane.worker is not None], cleanup)
