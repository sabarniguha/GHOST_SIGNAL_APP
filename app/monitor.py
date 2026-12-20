"""Staleness monitor usable by the API and an AWS EventBridge-triggered Lambda."""
import os
from datetime import datetime, timezone
from app.intelligence import freshness_score
from app.store import list_signals


def find_stale_signals(entity=None, topic=None, threshold=None, now=None):
    threshold = float(threshold if threshold is not None else os.getenv("STALE_FRESHNESS_THRESHOLD", "0.5"))
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    now = now or datetime.now(timezone.utc)
    stale = []
    for signal in list_signals(entity, topic):
        score = freshness_score(signal, now)
        if score < threshold:
            stale.append({
                "signal_id": signal.id,
                "entity": signal.entity,
                "topic": signal.topic,
                "value": signal.value,
                "source_name": signal.source_name,
                "observed_at": signal.observed_at.isoformat(),
                "freshness": round(score, 4),
                "threshold": threshold,
                "status": "stale",
            })
    return {"checked_at": now.isoformat(), "threshold": threshold, "stale_count": len(stale), "stale_signals": stale}


def lambda_handler(event, context):
    """Configure this as the target of an EventBridge scheduled rule."""
    return find_stale_signals()
