"""What can go wrong between the window and the Rust worker. Here, so that the player can know it without the studio."""


class WorkerLost(RuntimeError):
    """The process is gone, or never said whether it did the work. Whatever it held is void."""


class WorkerBusy(RuntimeError):
    """A question that was not answered in time. The process is alive and nothing was changed."""
