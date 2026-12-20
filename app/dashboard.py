"""Read models used by the live dashboard and alert feed."""
from collections import defaultdict
from datetime import datetime, timezone
from app.intelligence import analyze_signals, normalize
from app.monitor import find_stale_signals
from app.store import list_signals


def _groups(signals):
    grouped = defaultdict(list)
    for signal in signals:
        grouped[(signal.entity, signal.topic)].append(signal)
    return grouped


def build_overview(now=None):
    now = now or datetime.now(timezone.utc)
    signals = list_signals()
    groups = _groups(signals)
    analyses = []
    alerts = []
    for (entity, topic), records in sorted(groups.items()):
        result = analyze_signals(records, now=now)
        analyses.append({
            "entity": entity, "topic": topic, "reports": len(records),
            "unique_evidence": result["unique_evidence"],
            "confidence": result["confidence"], "status": result["status"],
            "contradictions_detected": result["contradictions_detected"],
            "recommendation": result["recommendation"],
        })
        if result["contradictions_detected"]:
            alerts.append({"id": f"conflict:{entity}:{topic}", "severity": "high",
                "type": "contradiction", "entity": entity, "topic": topic,
                "message": f"Conflicting claims detected for {entity} ({topic}).",
                "created_at": now.isoformat()})
    stale = find_stale_signals(now=now)
    for item in stale["stale_signals"]:
        alerts.append({"id": f"stale:{item['signal_id']}", "severity": "medium",
            "type": "stale_signal", "entity": item["entity"], "topic": item["topic"],
            "message": f"A report from {item['source_name']} is stale ({item['freshness']:.2f} freshness).",
            "created_at": now.isoformat(), "signal_id": item["signal_id"]})
    alerts.sort(key=lambda a: (a["severity"] != "high", a["type"], a["entity"]))
    return {"generated_at": now.isoformat(), "totals": {
        "reports": len(signals), "entities": len({s.entity for s in signals}),
        "topics": len({s.topic for s in signals}), "contradictions": sum(x["contradictions_detected"] for x in analyses),
        "alerts": len(alerts)}, "analyses": analyses, "alerts": alerts}


def graph_for(entity, topic):
    records = list_signals(entity, topic)
    if not records:
        return {"entity": entity, "topic": topic, "nodes": [], "edges": []}
    analysis = analyze_signals(records)
    return {"entity": entity, "topic": topic, **analysis["graph"]}
