"""Run independent per-site work a few at a time."""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")


def map_bounded(fn: Callable[[T], Any], items: Sequence[T], jobs: int) -> list[Any]:
    """``fn`` over ``items``, at most ``jobs`` at once, results in item order.

    On Ctrl-C or an error, ``Executor.map`` cancels the items not started yet, so only
    the running ones finish.
    """
    if jobs <= 1 or len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(jobs, len(items))) as pool:
        return list(pool.map(fn, items))
