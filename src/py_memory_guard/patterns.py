"""Reusable memory-safety patterns and static regression scanner."""
from __future__ import annotations

import contextlib
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Generic, Iterable, Iterator, TypeVar

T = TypeVar("T")


class CachedServiceFactory(Generic[T]):
    """Thread-safe singleton cache for heavy API clients (e.g. googleapiclient.discovery.build).

    Calling googleapiclient.discovery.build() per request allocates a new httplib2 transport
    that is rarely reclaimed in long-running processes. Wrapping it in CachedServiceFactory
    reuses one client and explicitly closes the underlying HTTP transport on reset().
    """

    def __init__(
        self,
        builder: Callable[[], T],
        closer: Callable[[T], Any] | None = None,
    ) -> None:
        self._builder = builder
        self._closer = closer
        self._instance: T | None = None
        self._lock = threading.RLock()

    def get(self) -> T:
        with self._lock:
            if self._instance is None:
                self._instance = self._builder()
            return self._instance

    @property
    def is_initialized(self) -> bool:
        with self._lock:
            return self._instance is not None

    def reset(self) -> bool:
        """Close the cached service (if initialized) and clear the reference."""
        with self._lock:
            inst = self._instance
            self._instance = None
            if inst is None:
                return False
            if self._closer is not None:
                self._closer(inst)
                return True
            # Best-effort cleanup for googleapiclient / httpx / requests clients
            for attr_chain in (("_http", "http", "close"), ("_http", "close"), ("close",)):
                obj: Any = inst
                ok = True
                for attr in attr_chain[:-1]:
                    obj = getattr(obj, attr, None)
                    if obj is None:
                        ok = False
                        break
                if ok:
                    fn = getattr(obj, attr_chain[-1], None)
                    if callable(fn):
                        try:
                            fn()
                        except Exception:
                            pass
                        break
            return True


@contextlib.contextmanager
def closing_images() -> Iterator[list[Any]]:
    """Collect intermediate PIL.Image objects and deterministically close them on exit."""
    tracked: list[Any] = []
    try:
        yield tracked
    finally:
        for img in reversed(tracked):
            if img is not None:
                close_fn = getattr(img, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass


class TkTimerGuard:
    """Prevents exponential accumulation of recursive Tkinter root.after() callbacks."""

    def __init__(self, root: Any) -> None:
        self._root = root
        self._ids: dict[str, Any] = {}

    def reschedule(self, name: str, delay_ms: int, callback: Callable[[], Any]) -> Any:
        self.cancel(name)
        timer_id = self._root.after(delay_ms, callback)
        self._ids[name] = timer_id
        return timer_id

    def cancel(self, name: str) -> bool:
        prev = self._ids.pop(name, None)
        if prev is None:
            return False
        try:
            self._root.after_cancel(prev)
        except Exception:
            pass
        return True

    def cancel_all(self) -> int:
        count = 0
        for name in list(self._ids.keys()):
            if self.cancel(name):
                count += 1
        return count


class BoundedFileCache:
    """Disk cache rotation helper keeping at most `max_files` newest files."""

    def __init__(
        self,
        cache_dir: str | Path,
        *,
        max_files: int = 200,
        suffix: str = ".json",
    ) -> None:
        if max_files < 1:
            raise ValueError("max_files must be >= 1")
        self.cache_dir = Path(cache_dir)
        self.max_files = int(max_files)
        self.suffix = suffix

    def rotate(self) -> list[Path]:
        if not self.cache_dir.exists():
            return []
        entries = [
            p
            for p in self.cache_dir.iterdir()
            if p.is_file() and (not self.suffix or p.name.endswith(self.suffix))
        ]
        if len(entries) <= self.max_files:
            return []
        entries.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        to_remove = entries[self.max_files :]
        removed: list[Path] = []
        for path in to_remove:
            try:
                os.remove(path)
                removed.append(path)
            except OSError:
                pass
        return removed


DEFAULT_GOOGLE_SERVICES = (
    "people",
    "gmail",
    "calendar",
    "drive",
    "sheets",
    "docs",
    "admin",
    "youtube",
)


@dataclass(frozen=True)
class BuildCallFinding:
    path: Path
    line: int
    snippet: str


def scan_uncached_builds(
    root_path: str | Path,
    *,
    services: Iterable[str] = DEFAULT_GOOGLE_SERVICES,
    allow_files: Iterable[str] = (),
    exclude_dirs: Iterable[str] = (".git", ".venv", "venv", "__pycache__", "node_modules", "tests"),
) -> list[BuildCallFinding]:
    """Static regression check for direct googleapiclient.discovery.build() calls."""
    root = Path(root_path)
    allow_set = {Path(a).name for a in allow_files}
    exclude_set = set(exclude_dirs)
    svc_pat = "|".join(re.escape(s) for s in services)
    pattern = re.compile(rf'\bbuild\(\s*["\']({svc_pat})["\']')

    findings: list[BuildCallFinding] = []
    py_files = [root] if root.is_file() else sorted(root.rglob("*.py"))

    for fp in py_files:
        if any(part in exclude_set for part in fp.parts):
            continue
        if fp.name in allow_set:
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            if pattern.search(line):
                findings.append(BuildCallFinding(path=fp, line=lineno, snippet=stripped))
    return findings
