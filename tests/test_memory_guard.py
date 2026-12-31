"""Unit tests for py-memory-guard."""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from py_memory_guard import (
    AlertLevel,
    BoundedFileCache,
    CachedServiceFactory,
    MemoryGuard,
    MemoryMetricsServer,
    MemorySnapshot,
    MemoryThresholds,
    TkTimerGuard,
    closing_images,
    format_bytes,
    format_prometheus_metrics,
    scan_uncached_builds,
    status_snapshot,
)
from py_memory_guard.cli import main as cli_main
from py_memory_guard.guard import MIB, classify_memory


def test_thresholds_validation() -> None:
    t = MemoryThresholds(soft_rss_mb=500, hard_rss_mb=1000, panic_rss_mb=1500)
    assert t.soft_rss_bytes == 500 * MIB
    with pytest.raises(ValueError):
        MemoryThresholds(soft_rss_mb=1200, hard_rss_mb=1000, panic_rss_mb=1500)
    with pytest.raises(ValueError):
        MemoryThresholds(soft_avail_mb=400, hard_avail_mb=800, panic_avail_mb=900)


def test_classify_memory_tiers() -> None:
    t = MemoryThresholds(
        soft_rss_mb=100,
        hard_rss_mb=200,
        panic_rss_mb=300,
        soft_avail_mb=1000,
        hard_avail_mb=500,
        panic_avail_mb=200,
    )
    assert classify_memory(50 * MIB, 2000 * MIB, t) == AlertLevel.OK
    assert classify_memory(150 * MIB, 2000 * MIB, t) == AlertLevel.SOFT
    assert classify_memory(250 * MIB, 2000 * MIB, t) == AlertLevel.HARD
    assert classify_memory(350 * MIB, 2000 * MIB, t) == AlertLevel.PANIC
    assert classify_memory(50 * MIB, 900 * MIB, t) == AlertLevel.SOFT
    assert classify_memory(50 * MIB, 400 * MIB, t) == AlertLevel.HARD
    assert classify_memory(50 * MIB, 100 * MIB, t) == AlertLevel.PANIC


def test_format_bytes() -> None:
    assert format_bytes(512) == "512.0 B"
    assert format_bytes(2048) == "2.0 KiB"
    assert format_bytes(5 * MIB) == "5.0 MiB"


def test_guard_escalation_callbacks(tmp_path: Path) -> None:
    alerts: list[AlertLevel] = []
    panics: list[str] = []
    reset_calls = 0

    def reset_cb() -> None:
        nonlocal reset_calls
        reset_calls += 1

    guard = MemoryGuard(
        cache_reset_callbacks=[reset_cb],
        on_alert=lambda lvl, _snap: alerts.append(lvl),
        on_panic=lambda reason, _snap: panics.append(reason),
        allow_hard_exit=False,
        log_file=tmp_path / "guard.log",
    )

    now = time.time()
    guard.check_once(MemorySnapshot(1, 50 * MIB, 4000 * MIB, 20.0, AlertLevel.OK, now))
    assert alerts == []
    assert reset_calls == 0

    guard.check_once(MemorySnapshot(1, 1200 * MIB, 4000 * MIB, 40.0, AlertLevel.SOFT, now + 1))
    assert alerts == [AlertLevel.SOFT]
    assert reset_calls == 0

    guard.check_once(MemorySnapshot(1, 2000 * MIB, 4000 * MIB, 60.0, AlertLevel.HARD, now + 2))
    assert alerts == [AlertLevel.SOFT, AlertLevel.HARD]
    assert reset_calls == 1

    guard.check_once(MemorySnapshot(1, 3000 * MIB, 200 * MIB, 95.0, AlertLevel.PANIC, now + 3))
    assert len(panics) == 1
    assert "RSS=" in panics[0]
    assert (tmp_path / "guard.log").exists()


def test_guard_background_start_stop() -> None:
    guard = MemoryGuard(check_interval_sec=0.05, allow_hard_exit=False)
    guard.start()
    assert guard.running
    snap = guard.snapshot()
    assert snap["rss_bytes"] > 0
    assert snap["avail_bytes"] > 0
    guard.stop(timeout=2.0)
    assert not guard.running


def test_status_snapshot() -> None:
    snap = status_snapshot()
    assert snap["pid"] == os.getpid()
    assert snap["rss_bytes"] > 0
    assert snap["level"] in {"ok", "soft", "hard", "panic"}


def test_cached_service_factory_reuses_and_closes() -> None:
    built: list[MagicMock] = []

    def make_service() -> MagicMock:
        svc = MagicMock(name=f"svc_{len(built)}")
        built.append(svc)
        return svc

    factory = CachedServiceFactory(builder=make_service)
    s1 = factory.get()
    s2 = factory.get()
    assert s1 is s2
    assert len(built) == 1
    assert factory.is_initialized

    assert factory.reset() is True
    assert not factory.is_initialized
    s1._http.http.close.assert_called_once()
    assert factory.reset() is False

    s3 = factory.get()
    assert s3 is not s1
    assert len(built) == 2


def test_closing_images_closes_all() -> None:
    img1 = MagicMock()
    img2 = MagicMock()
    with closing_images() as bag:
        bag.append(img1)
        bag.append(img2)
    img1.close.assert_called_once()
    img2.close.assert_called_once()


def test_tk_timer_guard_cancels_previous() -> None:
    root = MagicMock()
    root.after.side_effect = ["id1", "id2"]
    timers = TkTimerGuard(root)

    first = timers.reschedule("poll", 1000, lambda: None)
    second = timers.reschedule("poll", 1000, lambda: None)
    assert first == "id1"
    assert second == "id2"
    root.after_cancel.assert_called_once_with("id1")
    assert timers.cancel_all() == 1
    assert root.after_cancel.call_count == 2


def test_bounded_file_cache_rotation(tmp_path: Path) -> None:
    now = time.time()
    for idx in range(25):
        fp = tmp_path / f"item_{idx:03d}.json"
        fp.write_text("{}", encoding="utf-8")
        ts = now - (25 - idx) * 10
        os.utime(fp, (ts, ts))

    cache = BoundedFileCache(tmp_path, max_files=10, suffix=".json")
    removed = cache.rotate()
    assert len(removed) == 15
    remaining = sorted(p.name for p in tmp_path.glob("*.json"))
    assert len(remaining) == 10
    assert "item_024.json" in remaining
    assert "item_000.json" not in remaining
    assert cache.rotate() == []


def test_scan_uncached_builds_and_cli(tmp_path: Path) -> None:
    (tmp_path / "good_factory.py").write_text(
        'svc = build("people", "v1", cache_discovery=False)\n', encoding="utf-8"
    )
    (tmp_path / "leaking_ui.py").write_text(
        '# comment build("gmail", "v1")\n'
        'def refresh():\n'
        '    return build("gmail", "v1")\n',
        encoding="utf-8",
    )

    findings = scan_uncached_builds(tmp_path, allow_files=["good_factory.py"])
    assert len(findings) == 1
    assert findings[0].path.name == "leaking_ui.py"
    assert findings[0].line == 3

    assert cli_main(["scan", str(tmp_path), "--allow-file", "good_factory.py"]) == 1
    assert cli_main(["scan", str(tmp_path), "--allow-file", "good_factory.py", "--allow-file", "leaking_ui.py"]) == 0
    assert cli_main(["snapshot"]) == 0


def test_prometheus_metrics_and_http_server() -> None:
    import json
    import urllib.request

    snap = MemorySnapshot(1, 512 * MIB, 2048 * MIB, 42.5, AlertLevel.SOFT, time.time())
    text = format_prometheus_metrics(snap)
    assert "py_memory_guard_rss_bytes" in text
    assert "py_memory_guard_alert_level 1" in text

    with MemoryMetricsServer(host="127.0.0.1", port=0) as srv:
        with urllib.request.urlopen(f"{srv.url}/metrics", timeout=5) as resp:
            assert resp.status == 200
            body = resp.read().decode("utf-8")
            assert "py_memory_guard_rss_bytes" in body
            assert "py_memory_guard_available_bytes" in body

        with urllib.request.urlopen(f"{srv.url}/healthz", timeout=5) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["rss_bytes"] > 0
            assert payload["level"] in {"ok", "soft", "hard", "panic"}
