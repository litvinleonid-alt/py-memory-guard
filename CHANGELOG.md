# Changelog

## [1.1.0] - 2026-12-31

### Added
- `MemoryMetricsServer` and `format_prometheus_metrics()` — zero-dependency HTTP server exposing Prometheus `/metrics` and JSON `/healthz` for headless services and containers.

### Changed
- Migrated `pyproject.toml` license metadata to PEP 639 (`license = "MIT"`).

## [1.0.0] - 2026-12-31

### Added
- `MemoryGuard` 3-tier RSS & available-RAM daemon watchdog (`SOFT`, `HARD`, `PANIC`) with Tkinter hooks and custom callbacks.
- `CachedServiceFactory` for thread-safe reuse and clean transport shutdown of `googleapiclient.discovery.build()` clients.
- `closing_images`, `TkTimerGuard`, and `BoundedFileCache` helpers.
- Static regression scanner (`scan_uncached_builds`) and `py-memory-guard` CLI (`snapshot`, `scan`).
- Full cross-platform `pytest` test suite and GitHub Actions CI matrix.
