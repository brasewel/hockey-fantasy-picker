"""Graceful interruption handling for headless GM jobs."""

import signal

from contextlib import contextmanager


class GMInterrupted(BaseException):
    """Interrupt a GM job without ordinary exception suppression."""


@contextmanager
def graceful_interruptions():
    previous = {}
    interrupted = False

    def handler(signum, frame):
        nonlocal interrupted

        if interrupted:
            return

        interrupted = True

        raise GMInterrupted(
            f"Execution interrupted by signal {signum}"
        )

    try:
        for signum in (
            signal.SIGTERM,
            signal.SIGINT,
        ):
            previous[signum] = signal.getsignal(
                signum
            )

            signal.signal(signum, handler)

        yield

    finally:
        for signum, original in previous.items():
            signal.signal(signum, original)
