from datetime import datetime, timedelta, timezone
from app.models import Signal, SourceType
from app.monitor import find_stale_signals


def test_stale_monitor_identifies_old_reports(monkeypatch):
    from app import monitor
    now = datetime.now(timezone.utc)
    old = Signal(
        entity="Demo route", topic="train_status", value="delayed",
        source_name="Old bulletin", source_type=SourceType.official,
        observed_at=now - timedelta(hours=4),
    )
    fresh = Signal(
        entity="Demo route", topic="train_status", value="normal",
        source_name="Current station report", source_type=SourceType.community,
        observed_at=now - timedelta(minutes=2),
    )
    monkeypatch.setattr(monitor, "list_signals", lambda entity=None, topic=None: [old, fresh])
    result = find_stale_signals(threshold=0.5, now=now)
    assert result["stale_count"] == 1
    assert result["stale_signals"][0]["signal_id"] == old.id


def test_stale_monitor_rejects_invalid_threshold():
    import pytest
    with pytest.raises(ValueError):
        find_stale_signals(threshold=1.5)
