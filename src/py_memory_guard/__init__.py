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
from .patterns import (
    BoundedFileCache,
    BuildCallFinding,
    CachedServiceFactory,
    TkTimerGuard,
    closing_images,
    scan_uncached_builds,
)

__version__ = "1.0.0"

__all__ = [
    "AlertLevel",
    "BoundedFileCache",
    "BuildCallFinding",
    "CachedServiceFactory",
    "MemoryGuard",
    "MemorySnapshot",
    "MemoryThresholds",
    "TkTimerGuard",
    "closing_images",
    "format_bytes",
    "scan_uncached_builds",
    "start_guard",
    "status_snapshot",
    "__version__",
]
