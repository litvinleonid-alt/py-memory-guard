"""py-memory-guard: Runtime memory watchdog and memory-safety patterns for Python apps."""
from .guard import (
    AlertLevel,
    MemoryGuard,
    MemorySnapshot,
    MemoryThresholds,
    format_bytes,
    start_guard,
    status_snapshot,
)
from .metrics import MemoryMetricsServer, format_prometheus_metrics
from .patterns import (
    BoundedFileCache,
    BuildCallFinding,
    CachedServiceFactory,
    TkTimerGuard,
    closing_images,
    scan_uncached_builds,
)

__version__ = "1.1.0"

__all__ = [
    "AlertLevel",
    "BoundedFileCache",
    "BuildCallFinding",
    "CachedServiceFactory",
    "MemoryGuard",
    "MemoryMetricsServer",
    "MemorySnapshot",
    "MemoryThresholds",
    "TkTimerGuard",
    "closing_images",
    "format_bytes",
    "format_prometheus_metrics",
    "scan_uncached_builds",
    "start_guard",
    "status_snapshot",
    "__version__",
]
