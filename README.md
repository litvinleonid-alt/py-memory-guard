# py-memory-guard

[![CI](https://github.com/litvinleonid-alt/py-memory-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/litvinleonid-alt/py-memory-guard/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/py-memory-guard.svg)](https://pypi.org/project/py-memory-guard/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Runtime memory watchdog and 5-layer memory safety toolkit for long-running Python desktop (Tkinter/Qt), background worker, and API client applications.

Born out of a real production incident where uncached `googleapiclient.discovery.build()` HTTP transports, unclosed Pillow `Image` buffers, and overlapping Tkinter `after()` timers caused multi-gigabyte RSS leaks and forced remote-desktop host reboots.

## Why This Exists

Long-running Python GUI and automation apps often hit subtle, non-obvious memory leaks:

| Leak Source | Root Cause | Solution in `py-memory-guard` |
|---|---|---|
| `googleapiclient.discovery.build()` per request | Creates a new `httplib2` transport/connection pool on every call (~5–10 MB leaked each time) | `CachedServiceFactory` (thread-safe singleton + `cache_discovery=False` + clean `.close()`) |
| Unclosed `PIL.Image` intermediates | Background workers / Tkinter hold image buffers longer than expected | `closing_images()` context helper with deterministic `try/finally` close |
| Overlapping Tkinter `root.after()` chains | Recursive timers re-entered from UI events multiply exponentially | `TkTimerGuard` implementing automatic `after_cancel()` deduplication |
| Unbounded on-disk JSON/preview caches | Hundreds of thousands of stale files exhaust disk/inodes | `BoundedFileCache` mtime-based LRU rotation |
| Unknown/third-party native leaks | RSS silently climbs until OS / RDP becomes unresponsive | `MemoryGuard` 3-tier daemon watchdog (`SOFT` / `HARD` / `PANIC`) + static regression scanner |

## Installation

```bash
pip install py-memory-guard
```

For local development:

```bash
git clone https://github.com/litvinleonid-alt/py-memory-guard.git
cd py-memory-guard
pip install -e ".[dev]"
pytest
```

## Quick Start

### 1. Runtime Watchdog (`MemoryGuard`)

```python
from py_memory_guard import MemoryGuard, MemoryThresholds, start_guard

# Minimal drop-in setup (works with or without Tkinter root)
guard = start_guard(
    thresholds=MemoryThresholds(
        soft_rss_mb=1000,
        hard_rss_mb=1800,
        panic_rss_mb=2500,
        soft_avail_mb=1500,
        hard_avail_mb=800,
        panic_avail_mb=400,
    ),
    cache_reset_callbacks=[my_api_factory.reset],
)

print(guard.snapshot())
```

Escalation levels:
- **SOFT**: emits structured warning log + invokes `on_alert("soft", snap)` / updates GUI status.
- **HARD**: triggers `gc.collect()`, runs every registered `cache_reset_callback`, and calls `on_alert("hard", snap)`.
- **PANIC**: invokes `on_panic(reason, snap)` (or gracefully destroys the Tk root and exits cleanly before the host OS degrades).

### 2. Leak-Free Google API Service Cache

```python
from py_memory_guard import CachedServiceFactory

people_service = CachedServiceFactory(
    builder=lambda: build("people", "v1", credentials=get_creds(), cache_discovery=False),
)

svc = people_service.get()     # Built once, reused safely across threads
people_service.reset()         # Closes underlying _http.http transport and clears cache
```

### 3. Safe Recursive Tkinter Timers & Bounded Cache

```python
from py_memory_guard import BoundedFileCache, TkTimerGuard, closing_images

timers = TkTimerGuard(root)
timers.reschedule("queue_counter", 5000, update_queue_counter)

cache = BoundedFileCache("/var/cache/myapp", max_files=200, suffix=".json")
cache.rotate()
```

### 4. Static CI Regression Scanner (CLI)

Prevent developers from re-introducing uncached `googleapiclient.discovery.build(...)` calls anywhere in long-running modules:

```bash
py-memory-guard scan ./src --allow-file api_factory.py
py-memory-guard snapshot
```

Exits with code `1` if uncached `build("people"|"gmail"|"calendar"|"drive"|...)` calls are detected outside allowlisted files.

## Architecture

```text
src/py_memory_guard/
├── __init__.py   # Public API exports
├── guard.py      # 3-tier RSS/Available-RAM daemon watchdog + Tk integration
├── patterns.py   # CachedServiceFactory, BoundedFileCache, TkTimerGuard, closing_images, AST/regex scanner
└── cli.py        # CLI entry point (snapshot, scan)
```

## Contributing

Contributions, bug reports, and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
