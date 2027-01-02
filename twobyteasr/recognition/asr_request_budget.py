"""Per-range POST and elapsed-time allowances for the initial scan and recovery."""
import time


class Exhausted(RuntimeError):
    pass


class SubmissionUncertain(Exhausted):
    """A POST timed out without proof that the server rejected it."""


class UnreadableReply(SubmissionUncertain):
    """The server answered 200 in a shape that holds no transcript we can read.

    It has been charged. The same request gets the same shape again, so the
    range is left as a gap to re-run by hand instead of being paid for again."""


class AccountRefused(RuntimeError):
    """The key or the balance was refused: the next request gets the same answer."""

    def __init__(self, kind, message):
        super().__init__(str(message))
        self.kind = kind


class RequestBudget:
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
