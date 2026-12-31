"""Per-range POST and elapsed-time allowances for the initial scan and recovery."""
import time


class Exhausted(RuntimeError):
    pass


class SubmissionUncertain(Exhausted):
    """A dispatched request has no unambiguous terminal receipt."""

    category = "submission_uncertain"


class ResponseUnusable(SubmissionUncertain):
    """HTTP 200 arrived, so it is billed, but this program could not read it.

    Not a lost connection. Like every uncertain request it is never sent again by itself."""

    category = "response_unusable"

    def __init__(self, reason, where=""):
        self.reason, self.where = str(reason)[:160], str(where)
        super().__init__(f"服务端已返回结果，但其中的内容无法使用（{self.reason}），不自动重发")

    @property
    def remote_detail(self):
        return f"{self.where + '：' if self.where else ''}{self.reason}。"


class AccountRefused(RuntimeError):
    """The key or the balance was refused: the next request gets the same answer."""

    def __init__(self, kind, message):
        super().__init__(str(message))
        self.kind = kind


class RequestBudget:
    @classmethod
    def mai(cls):
        # One original range plus at most two levels of quiet-point splits
        # (seven nodes), with room for definite rejections and credit holds.
        return cls(seconds=600, posts=14)

    @classmethod
    def recovery(cls):
        # A late range may start recovery long after its initial deadline.
        # Across *all* sweeps allow at most two more POSTs and two minutes.
        return cls(seconds=120, posts=2)

    def __init__(self, seconds=240, posts=6):
        self.deadline = time.monotonic() + seconds
        self.posts = posts

    def check_time(self):
        if time.monotonic() >= self.deadline:
            raise Exhausted('该段转写达到总时限')

    def exhausted(self):
        return self.posts <= 0 or time.monotonic() >= self.deadline

    def timeout(self, limits):
        self.check_time()
        if self.posts <= 0:
            raise Exhausted('该段转写已达到请求上限')
        self.posts -= 1
        room = max(.002, self.deadline-time.monotonic())
        connect = min(limits[0], room/2)
        return connect, min(limits[1], room-connect)


def gap(start, end, index, total, provider, reason):
    return dict(start=float(start), end=float(end), text='', cloud_gap=dict(
        provider=provider, reason=reason, segment=[index+1, total], resplittable=False))
