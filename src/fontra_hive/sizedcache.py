"""A cache bounded in bytes and in entries (:class:`SizedCache`), and the
estimate of a value's size it uses (:func:`approx_size`).

Used by the project manager (the history's descriptions, the merge
catalogs…) and by :mod:`fontra_hive.gitstore` (the list of a commit's
``glyphs/`` folder).

Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
"""

from __future__ import annotations

import collections
import dataclasses
import threading


def approx_size(value, depth: int = 0) -> int:
    """About how many bytes ``value`` holds (strings, containers,
    dataclasses such as fontdiff.FontChange): for :class:`SizedCache`."""
    if isinstance(value, (str, bytes)):
        return 50 + len(value)
    if depth > 8:
        return 64
    if isinstance(value, dict):
        return 64 + sum(
            approx_size(k, depth + 1) + approx_size(v, depth + 1)
            for k, v in value.items()
        )
    if isinstance(value, (list, tuple, set, frozenset)):
        return 56 + sum(approx_size(v, depth + 1) for v in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return 64 + approx_size(vars(value), depth + 1)
    return 32


class SizedCache:
    """A cache bounded in bytes and in entries, the oldest entries leaving
    first; safe for the threads that read the history. A value larger than
    the whole cache is not kept."""

    def __init__(self, maxBytes: int, maxEntries: int):
        self.maxBytes = maxBytes
        self.maxEntries = maxEntries
        self.size = 0
        self._data: collections.OrderedDict = collections.OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key, default=None):
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return default
            self._data.move_to_end(key)
            return entry[0]

    def __setitem__(self, key, value) -> None:
        self.set(key, value)

    def set(self, key, value, size: int | None = None) -> None:
        """Keep ``value``; ``size``: its size in bytes when the caller knows
        it better than :func:`approx_size` (a large dict, counted once)."""
        size = (approx_size(value) if size is None else size) + approx_size(key)
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self.size -= old[1]
            if size > self.maxBytes:
                return
            self._data[key] = (value, size)
            self.size += size
            while self._data and (
                self.size > self.maxBytes or len(self._data) > self.maxEntries
            ):
                _, (_, dropped) = self._data.popitem(last=False)
                self.size -= dropped
