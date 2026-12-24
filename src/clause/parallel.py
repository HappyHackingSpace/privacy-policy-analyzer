"""Run independent per-site work a few at a time."""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")


def map_bounded(fn: Callable[[T], Any], items: Sequence[T], jobs: int) -> list[Any]:
    """``fn`` over ``items``, at most ``jobs`` at once, results in item order.

    On Ctrl-C or an error, the items not started yet are cancelled, so only the running
    ones finish.
    """
    if jobs <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    pool = ThreadPoolExecutor(max_workers=min(jobs, len(items)))
    try:
        return list(pool.map(fn, items))
    finally:
        # Executor.map cancels the rest only once it has submitted every item; a Ctrl-C
        # while it is still submitting would otherwise leave the queued items to run.
        pool.shutdown(wait=True, cancel_futures=True)
