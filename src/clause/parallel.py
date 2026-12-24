"""Run independent per-site work a few at a time."""

from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from typing import Any, TypeVar

T = TypeVar("T")
# How long the main thread may go without checking for Ctrl-C while sites run.
_WAKE_SECONDS = 0.1


def map_bounded(fn: Callable[[T], Any], items: Sequence[T], jobs: int) -> list[Any]:
    """``fn`` over ``items``, at most ``jobs`` at once, results in item order.

    On Ctrl-C or an error, the items not started yet are cancelled, so only the running
    ones finish.
    """
    if jobs <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    pool = ThreadPoolExecutor(max_workers=min(jobs, len(items)))
    try:
        futures = [pool.submit(fn, item) for item in items]
        pending = set(futures)
        while pending:
            # Short waits, not one long block: on Linux a Ctrl-C can land on a worker thread,
            # and the main thread raises KeyboardInterrupt only when it next wakes, by which
            # time a finished worker would already have started the next queued item.
            done, pending = wait(pending, timeout=_WAKE_SECONDS, return_when=FIRST_EXCEPTION)
            for future in done:
                if future.exception() is not None:
                    raise future.exception()  # type: ignore[misc]
        return [future.result() for future in futures]
    finally:
        # Cancel what has not started, whether Ctrl-C, an error, or a Ctrl-C that landed
        # while items were still being submitted.
        pool.shutdown(wait=True, cancel_futures=True)
