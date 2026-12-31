# Changelog

## [1.0.0] - 2026-12-31

### Added
- `MemoryGuard` 3-tier RSS & available-RAM daemon watchdog (`SOFT`, `HARD`, `PANIC`) with Tkinter hooks and custom callbacks.
- `CachedServiceFactory` for thread-safe reuse and clean transport shutdown of `googleapiclient.discovery.build()` clients.
- `closing_images`, `TkTimerGuard`, and `BoundedFileCache` helpers.
- Static regression scanner (`scan_uncached_builds`) and `py-memory-guard` CLI (`snapshot`, `scan`).
- Full cross-platform `pytest` test suite and GitHub Actions CI matrix.
