"""Runtime memory watchdog with 3-tier RSS and available-RAM escalation."""
from __future__ import annotations

import gc
import logging
import os
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

MIB = 1024 * 1024


class AlertLevel(str, Enum):
    OK = "ok"
    SOFT = "soft"
    HARD = "hard"
    PANIC = "panic"


@dataclass(frozen=True)
class MemoryThresholds:
    """RSS (upper bound) and system available RAM (lower bound) thresholds in MiB."""

    soft_rss_mb: float = 1000.0
    hard_rss_mb: float = 1800.0
    panic_rss_mb: float = 2500.0
    soft_avail_mb: float = 1500.0
    hard_avail_mb: float = 800.0
    panic_avail_mb: float = 400.0

    def __post_init__(self) -> None:
        if not (0 < self.soft_rss_mb <= self.hard_rss_mb <= self.panic_rss_mb):
            raise ValueError("RSS thresholds must satisfy 0 < soft <= hard <= panic")
        if not (0 <= self.panic_avail_mb <= self.hard_avail_mb <= self.soft_avail_mb):
            raise ValueError("Available RAM thresholds must satisfy 0 <= panic <= hard <= soft")

    @property
    def soft_rss_bytes(self) -> int:
        return int(self.soft_rss_mb * MIB)

    @property
    def hard_rss_bytes(self) -> int:
        return int(self.hard_rss_mb * MIB)

    @property
    def panic_rss_bytes(self) -> int:
        return int(self.panic_rss_mb * MIB)

    @property
    def soft_avail_bytes(self) -> int:
        return int(self.soft_avail_mb * MIB)

    @property
    def hard_avail_bytes(self) -> int:
        return int(self.hard_avail_mb * MIB)

    @property
    def panic_avail_bytes(self) -> int:
        return int(self.panic_avail_mb * MIB)


@dataclass(frozen=True)
class MemorySnapshot:
    pid: int
    rss_bytes: int
    avail_bytes: int
    sys_percent: float
    level: AlertLevel
    timestamp: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "rss_bytes": self.rss_bytes,
            "rss_human": format_bytes(self.rss_bytes),
            "avail_bytes": self.avail_bytes,
            "avail_human": format_bytes(self.avail_bytes),
            "sys_percent": round(self.sys_percent, 1),
            "level": self.level.value,
            "timestamp": self.timestamp,
        }


def format_bytes(num_bytes: int | float) -> str:
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(value) < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TiB"


def classify_memory(rss_bytes: int, avail_bytes: int, thresholds: MemoryThresholds) -> AlertLevel:
    if rss_bytes > thresholds.panic_rss_bytes or avail_bytes < thresholds.panic_avail_bytes:
        return AlertLevel.PANIC
    if rss_bytes > thresholds.hard_rss_bytes or avail_bytes < thresholds.hard_avail_bytes:
        return AlertLevel.HARD
    if rss_bytes > thresholds.soft_rss_bytes or avail_bytes < thresholds.soft_avail_bytes:
        return AlertLevel.SOFT
    return AlertLevel.OK


def _notify_tk_status(root: Any, message: str, level: AlertLevel) -> None:
    if root is None:
        return
    color_map = {
        AlertLevel.SOFT: "#FFA500",
        AlertLevel.HARD: "#DC2626",
        AlertLevel.PANIC: "#FF0000",
    }
    color = color_map.get(level, "#FFA500")
    try:
        for child in root.winfo_children():
            setter = getattr(child, "_set_status", None)
            if callable(setter):
                root.after(0, lambda fn=setter: fn(message, color))
                return
        root.after(0, lambda: root.title(f"[MemoryGuard] {message}"))
    except Exception:
        pass


class MemoryGuard:
    """Configurable background memory watchdog for long-running Python processes."""

    def __init__(
        self,
        thresholds: MemoryThresholds | None = None,
        *,
        root: Any = None,
        check_interval_sec: float = 30.0,
        snapshot_interval_sec: float = 60.0,
        cache_reset_callbacks: Iterable[Callable[[], Any]] = (),
        on_alert: Callable[[AlertLevel, MemorySnapshot], Any] | None = None,
        on_panic: Callable[[str, MemorySnapshot], Any] | None = None,
        allow_hard_exit: bool = True,
        log_file: str | Path | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.thresholds = thresholds or MemoryThresholds()
        self.root = root
        self.check_interval_sec = max(0.05, float(check_interval_sec))
        self.snapshot_interval_sec = max(0.1, float(snapshot_interval_sec))
        self._reset_callbacks: list[Callable[[], Any]] = list(cache_reset_callbacks)
        self.on_alert = on_alert
        self.on_panic = on_panic
        self.allow_hard_exit = allow_hard_exit
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_alert: AlertLevel = AlertLevel.OK
        self._last_snapshot_ts: float = 0.0

        self.log = logger or logging.getLogger("py_memory_guard")
        if log_file is not None:
            lf = Path(log_file)
            lf.parent.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(str(lf), encoding="utf-8")
            fh.setFormatter(
                logging.Formatter(
                    "[%(asctime)s] %(levelname)s %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S",
                )
            )
            self.log.addHandler(fh)
            if self.log.level == logging.NOTSET:
                self.log.setLevel(logging.INFO)

    def register_cache_reset(self, callback: Callable[[], Any]) -> None:
        with self._lock:
            self._reset_callbacks.append(callback)

    def _run_cache_resets(self) -> int:
        with self._lock:
            callbacks = list(self._reset_callbacks)
        ran = 0
        for cb in callbacks:
            try:
                cb()
                ran += 1
            except Exception as exc:
                self.log.warning("cache reset callback %r failed: %s", cb, exc)
        return ran

    def sample(self) -> MemorySnapshot:
        if psutil is None:
            raise RuntimeError("psutil is required for MemoryGuard. Install with: pip install psutil")
        proc = psutil.Process(os.getpid())
        rss = int(proc.memory_info().rss)
        vm = psutil.virtual_memory()
        avail = int(vm.available)
        level = classify_memory(rss, avail, self.thresholds)
        return MemorySnapshot(
            pid=proc.pid,
            rss_bytes=rss,
            avail_bytes=avail,
            sys_percent=float(vm.percent),
            level=level,
            timestamp=time.time(),
        )

    def snapshot(self) -> dict[str, Any]:
        return self.sample().to_dict()

    def check_once(self, snap: MemorySnapshot | None = None) -> MemorySnapshot:
        current = snap or self.sample()
        now = current.timestamp

        if now - self._last_snapshot_ts >= self.snapshot_interval_sec:
            self.log.info(
                "snapshot pid=%d rss=%s avail=%s sys=%.1f%% level=%s",
                current.pid,
                format_bytes(current.rss_bytes),
                format_bytes(current.avail_bytes),
                current.sys_percent,
                current.level.value,
            )
            self._last_snapshot_ts = now

        if current.level == AlertLevel.PANIC:
            reason = (
                f"RSS={format_bytes(current.rss_bytes)} (limit {format_bytes(self.thresholds.panic_rss_bytes)}), "
                f"avail={format_bytes(current.avail_bytes)} (min {format_bytes(self.thresholds.panic_avail_bytes)})"
            )
            self.log.critical("PANIC: %s", reason)
            self._handle_panic(reason, current)
            return current

        if current.level == AlertLevel.HARD:
            if self._last_alert != AlertLevel.HARD:
                self.log.warning(
                    "HARD rss=%s avail=%s -> gc.collect + cache resets",
                    format_bytes(current.rss_bytes),
                    format_bytes(current.avail_bytes),
                )
                self._last_alert = AlertLevel.HARD
            gc.collect()
            self._run_cache_resets()
            _notify_tk_status(
                self.root,
                f"Memory critical: RSS {format_bytes(current.rss_bytes)}, flushing caches",
                AlertLevel.HARD,
            )
            if self.on_alert:
                self.on_alert(AlertLevel.HARD, current)
            return current

        if current.level == AlertLevel.SOFT:
            if self._last_alert != AlertLevel.SOFT:
                self.log.info(
                    "SOFT rss=%s avail=%s",
                    format_bytes(current.rss_bytes),
                    format_bytes(current.avail_bytes),
                )
                self._last_alert = AlertLevel.SOFT
            _notify_tk_status(
                self.root,
                f"Memory warning: RSS {format_bytes(current.rss_bytes)}",
                AlertLevel.SOFT,
            )
            if self.on_alert:
                self.on_alert(AlertLevel.SOFT, current)
            return current

        self._last_alert = AlertLevel.OK
        return current

    def _handle_panic(self, reason: str, snap: MemorySnapshot) -> None:
        if self.on_panic is not None:
            self.on_panic(reason, snap)
            return
        if self.root is not None:
            try:
                self.root.after(0, self.root.destroy)
            except Exception:
                pass
        if self.allow_hard_exit:
            threading.Timer(3.0, lambda: os._exit(2)).start()

    def _loop(self) -> None:
        self.log.info(
            "MemoryGuard started pid=%d soft=%s hard=%s panic=%s",
            os.getpid(),
            format_bytes(self.thresholds.soft_rss_bytes),
            format_bytes(self.thresholds.hard_rss_bytes),
            format_bytes(self.thresholds.panic_rss_bytes),
        )
        while not self._stop_event.is_set():
            try:
                snap = self.check_once()
                if snap.level == AlertLevel.PANIC:
                    return
            except Exception as exc:
                self.log.warning("MemoryGuard check failed: %s", exc)
            self._stop_event.wait(self.check_interval_sec)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "MemoryGuard":
        with self._lock:
            if self.running:
                return self
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="py-memory-guard",
                daemon=True,
            )
            self._thread.start()
            return self

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)


_DEFAULT_GUARD: MemoryGuard | None = None
_DEFAULT_LOCK = threading.Lock()


def start_guard(
    root: Any = None,
    *,
    thresholds: MemoryThresholds | None = None,
    cache_reset_callbacks: Iterable[Callable[[], Any]] = (),
    check_interval_sec: float = 30.0,
    on_alert: Callable[[AlertLevel, MemorySnapshot], Any] | None = None,
    on_panic: Callable[[str, MemorySnapshot], Any] | None = None,
    allow_hard_exit: bool = True,
    log_file: str | Path | None = None,
) -> MemoryGuard:
    """Start the process-wide default MemoryGuard idempotently."""
    global _DEFAULT_GUARD
    with _DEFAULT_LOCK:
        if _DEFAULT_GUARD is not None and _DEFAULT_GUARD.running:
            return _DEFAULT_GUARD
        _DEFAULT_GUARD = MemoryGuard(
            thresholds=thresholds,
            root=root,
            check_interval_sec=check_interval_sec,
            cache_reset_callbacks=cache_reset_callbacks,
            on_alert=on_alert,
            on_panic=on_panic,
            allow_hard_exit=allow_hard_exit,
            log_file=log_file,
        ).start()
        return _DEFAULT_GUARD


def status_snapshot(thresholds: MemoryThresholds | None = None) -> dict[str, Any]:
    """Return an immediate JSON-serializable memory snapshot for diagnostics/UI."""
    return MemoryGuard(thresholds=thresholds, allow_hard_exit=False).snapshot()
