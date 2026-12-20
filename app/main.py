from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from dotenv import load_dotenv
load_dotenv()  # Load local .env before middleware and optional integrations are configured.
from pathlib import Path
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI,HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.agent import investigate_with_strands
from app.intelligence import analyze_signals,reliability_posterior
from app.models import AnalyzeRequest,InvestigateRequest,Signal,SignalCreate,ReliabilityFeedback,SourceType
from app.store import add_signal,list_signals,add_feedback,initialize
from app.monitor import find_stale_signals
from app.dashboard import build_overview, graph_for
from app.advanced import classify_severity, parse_rss_feed, verify_source_url, validate_public_http_url
from app.models import RSSIngestRequest, SourceVerifyRequest, SignalReviewCreate
from app.security import SecurityMiddleware
from app.store import (add_signal_review, list_signal_reviews, add_audit_event, list_audit_events,
                       verify_audit_chain, acknowledge_alert, list_alert_acknowledgements)
from app.models import AlertAcknowledgeCreate, AnalystChatRequest

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app=FastAPI(title="GHOST SIGNAL",description="Integrated explainable signal intelligence API",version="2.8.0",lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent.parent / "static")), name="static")
app.add_middleware(SecurityMiddleware)
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
@app.get("/")
def health(): return {"name":"GHOST SIGNAL","status":"running","version":"2.7.1"}

@app.get("/health/ready")
def readiness():
    try:
        count = len(list_signals())
        return {"status": "ready", "storage": "dynamodb" if __import__("os").getenv("GHOST_SIGNAL_STORAGE", "sqlite").casefold() == "dynamodb" else "sqlite", "signals": count}
    except Exception as exc:
        raise HTTPException(503, f"Storage readiness check failed: {type(exc).__name__}")

@app.get("/metrics")
def metrics():
    from collections import Counter
    signals = list_signals()
    by_topic = Counter(s.topic for s in signals)
    by_source_type = Counter(s.source_type.value for s in signals)
    return {"signal_count": len(signals), "entity_count": len({s.entity for s in signals}),
            "topic_counts": dict(by_topic), "source_type_counts": dict(by_source_type),
            "review_count": len(list_signal_reviews()), "audit_event_count": len(list_audit_events(500))}

@app.get("/export/signals.csv")
def export_signals_csv():
    import csv, io
    output = io.StringIO()
    fields = ["id", "entity", "topic", "value", "source_name", "source_type", "observed_at", "received_at", "location", "details", "evidence_url"]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for signal in list_signals():
        row = signal.model_dump(mode="json")
        row["source_type"] = signal.source_type.value
        writer.writerow(row)
    output.seek(0)
    add_audit_event("signals.exported", resource_type="signal_collection", details={"count": len(list_signals()), "format": "csv"})
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=ghost-signal-signals.csv"})

@app.get("/audit")
def audit_trail(limit: int = 100):
    if limit < 1 or limit > 500:
        raise HTTPException(400, "limit must be between 1 and 500")
    return list_audit_events(limit)
@app.get("/audit/integrity")
def audit_integrity():
    """Verify the append-only audit hash chain for accidental/tamper evidence."""
    return verify_audit_chain()


@app.get("/audit/acknowledgements")
def alert_acknowledgements():
    return list_alert_acknowledgements()


@app.post("/signals",response_model=Signal,status_code=201)
def create_signal(payload:SignalCreate):
    signal = add_signal(Signal(**payload.model_dump()))
    add_audit_event("signal.created", resource_type="signal", resource_id=signal.id, details={"entity": signal.entity, "topic": signal.topic})
    return signal
@app.get("/signals",response_model=list[Signal])
def get_signals(entity:str|None=None,topic:str|None=None): return list_signals(entity,topic)
@app.post("/analyze")
def analyze(req:AnalyzeRequest):
    data=list_signals(req.entity,req.topic)
    if not data: raise HTTPException(404,"No signals found for this entity and topic.")
    result = analyze_signals(data)
    result["triage"] = classify_severity(result)
    return result
@app.get("/assurance/decision-brief")
def decision_assurance_brief(entity: str, topic: str):
    from app.assurance import build_decision_brief
    records = list_signals(entity, topic)
    if not records:
        raise HTTPException(404, "No signals found for this entity and topic.")
    return build_decision_brief(records)


@app.post("/investigate")
def investigate(req:InvestigateRequest):
    if not list_signals(req.entity,req.topic): raise HTTPException(404,"No signals found for this entity and topic.")
    return investigate_with_strands(req.entity,req.topic,req.question)
@app.post("/reliability/feedback",status_code=201)
def reliability_feedback(req:ReliabilityFeedback):
    add_feedback(req.source_name,req.source_type.value,req.correct,req.weight)
    add_audit_event("reliability.feedback", resource_type="source", resource_id=req.source_name, details={"correct": req.correct, "weight": req.weight})
    return {"source_name":req.source_name,"source_type":req.source_type.value,"posterior_reliability":round(reliability_posterior(req.source_name,req.source_type.value),4)}
@app.get("/reliability/{source_name}")
def get_reliability(source_name:str,source_type:SourceType):
    return {"source_name":source_name,"source_type":source_type.value,"posterior_reliability":round(reliability_posterior(source_name,source_type.value),4)}


@app.get("/monitor/stale")
def stale_signals(entity: str | None = None, topic: str | None = None, threshold: float | None = None):
    try:
        return find_stale_signals(entity=entity, topic=topic, threshold=threshold)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/datasets/status")
def dataset_status():
    from app.external_store import counts
    return {"location": "Kolkata, West Bengal, India", "datasets": counts(),
            "connectors": {"weather_live_and_historical": "Open-Meteo",
                           "transport_static": "Calcutta Transport community GTFS",
                           "transport_live_network": "OpenStreetMap Overpass",
                           "disaster_alerts": "NDMA SACHET India CAP RSS"}}


@app.post("/datasets/sync-all")
def sync_all_kolkata_datasets():
    """Run each configured public-data connector; failures are isolated per source."""
    from app.data_sources import (ingest_weather_live, ingest_transport_static,
                                  ingest_transport_live_network, ingest_ndma_alerts)
    jobs = [
        ("weather_live", ingest_weather_live),
        ("transport_static_gtfs", ingest_transport_static),
        ("transport_osm_network", ingest_transport_live_network),
        ("disaster_ndma_cap", ingest_ndma_alerts),
    ]
    results = {}
    for name, operation in jobs:
        try:
            results[name] = {"status": "success", **operation()}
        except Exception as exc:
            results[name] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    succeeded = sum(1 for value in results.values() if value["status"] == "success")
    add_audit_event("datasets.sync_all_completed", resource_type="dataset",
                    details={"succeeded": succeeded, "total": len(jobs)})
    return {"location": "Kolkata, West Bengal, India", "succeeded": succeeded,
            "total": len(jobs), "status": "success" if succeeded == len(jobs) else "partial",
            "results": results,
            "note": "A successful connector run means source records were fetched and stored. GTFS/OSM are reference infrastructure, not live vehicle operations."}


@app.get("/datasets/records")
def dataset_records(category: str | None = None, source: str | None = None, limit: int = 100):
    if limit < 1 or limit > 1000:
        raise HTTPException(400, "limit must be between 1 and 1000")
    from app.external_store import list_records
    return list_records(category=category, source=source, limit=limit)


@app.post("/datasets/weather/live")
def sync_kolkata_weather_live():
    from app.data_sources import ingest_weather_live
    try:
        result = ingest_weather_live()
    except Exception as exc:
        raise HTTPException(502, f"Open-Meteo live weather ingestion failed: {type(exc).__name__}: {exc}")
    add_audit_event("dataset.weather.live_synced", resource_type="dataset", details={"records": result["records_upserted"]})
    return result


@app.post("/datasets/weather/historical")
def sync_kolkata_weather_historical(start_date: date, end_date: date):
    from app.data_sources import ingest_weather_historical
    try:
        result = ingest_weather_historical(start_date, end_date)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"Open-Meteo historical weather ingestion failed: {type(exc).__name__}: {exc}")
    add_audit_event("dataset.weather.historical_synced", resource_type="dataset",
                    details={"start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
                             "records": result["records_upserted"]})
    return result


@app.post("/datasets/transport/static")
def sync_kolkata_transport_static():
    from app.data_sources import ingest_transport_static
    try:
        result = ingest_transport_static()
    except Exception as exc:
        raise HTTPException(502, f"Kolkata GTFS import failed: {type(exc).__name__}: {exc}")
    add_audit_event("dataset.transport.static_synced", resource_type="dataset", details=result["counts"])
    return result


@app.post("/datasets/transport/live-network")
def sync_kolkata_transport_live_network():
    from app.data_sources import ingest_transport_live_network
    try:
        result = ingest_transport_live_network()
    except Exception as exc:
        raise HTTPException(502, f"OpenStreetMap transport network sync failed: {type(exc).__name__}: {exc}")
    add_audit_event("dataset.transport.live_network_synced", resource_type="dataset",
                    details={"records": result["records_upserted"]})
    return result


@app.post("/datasets/disaster/ndma")
def sync_kolkata_ndma_alerts(max_items: int = 100):
    from app.data_sources import ingest_ndma_alerts
    if max_items < 1 or max_items > 100:
        raise HTTPException(400, "max_items must be between 1 and 100")
    try:
        result = ingest_ndma_alerts(max_items)
    except Exception as exc:
        raise HTTPException(502, f"NDMA SACHET CAP ingestion failed: {type(exc).__name__}: {exc}")
    add_audit_event("dataset.disaster.ndma_synced", resource_type="dataset",
                    details={"items": result["records_upserted"], "local_matches": result["kolkata_west_bengal_matches"]})
    return result


@app.get("/datasets/kolkata/impact-context")
def kolkata_impact_context():
    """Cross-domain context view; intentionally does not infer transit disruption."""
    from app.external_store import counts, list_records
    from collections import Counter
    snapshot = counts()
    categories = snapshot["categories"]
    current_weather = [s for s in list_signals(entity="Kolkata")
                      if s.topic.startswith("weather_") and s.source_name == "Open-Meteo Current"]
    weather_by_metric = {}
    for signal in sorted(current_weather, key=lambda item: item.observed_at):
        weather_by_metric[signal.topic] = {"value": signal.value, "observed_at": signal.observed_at.isoformat(),
                                           "source": signal.source_name, "evidence_url": signal.evidence_url}
    disaster_rows = list_records("disaster_ndma_cap", limit=500)
    local_alerts = [row["payload"] for row in disaster_rows if row["payload"].get("local_match")]
    transport_categories = {key: value["records"] for key, value in categories.items()
                            if key.startswith("transport_")}
    return {"location": "Kolkata, West Bengal, India", "generated_at": datetime.now(timezone.utc).isoformat(),
            "weather_current": weather_by_metric, "local_disaster_alert_count": len(local_alerts),
            "latest_local_disaster_alerts": local_alerts[:10],
            "transport_reference_counts": transport_categories,
            "interpretation": "Cross-domain situational context only. Static GTFS and mapped OSM assets do not establish live service status; weather forecasts and disaster alerts do not prove a transit disruption. Verify operational decisions with the relevant transport operator and official alert authority."}


@app.get("/datasets/kolkata/summary")
def kolkata_dataset_summary():
    from app.external_store import counts, list_records
    from collections import Counter
    snapshot = counts()
    disaster = list_records("disaster_ndma_cap", limit=500)
    local_alerts = [r["payload"] for r in disaster if r["payload"].get("local_match")]
    return {"location": "Kolkata, West Bengal, India", "dataset_counts": snapshot["categories"],
            "local_disaster_alerts_cached": len(local_alerts),
            "latest_local_alerts": local_alerts[:10],
            "signal_topics": dict(Counter(s.topic for s in list_signals() if s.entity.casefold() == "kolkata"))}


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page():
    dashboard_file = Path(__file__).resolve().parent.parent / "static" / "index.html"
    return dashboard_file.read_text(encoding="utf-8")


@app.get("/dashboard/overview")
def dashboard_overview():
    return build_overview()


@app.get("/dashboard/graph")
def dashboard_graph(entity: str, topic: str):
    return graph_for(entity, topic)


@app.get("/alerts")
def current_alerts():
    overview = build_overview()
    return {"generated_at": overview["generated_at"], "count": len(overview["alerts"]), "alerts": overview["alerts"]}


@app.post("/alerts/{alert_id}/ack")
def acknowledge_current_alert(alert_id: str, req: AlertAcknowledgeCreate):
    current = {item["id"]: item for item in build_overview()["alerts"]}
    if alert_id not in current:
        raise HTTPException(404, "Active alert not found")
    result = acknowledge_alert(alert_id, req.actor, req.note)
    add_audit_event("alert.acknowledged", actor=req.actor, resource_type="alert", resource_id=alert_id,
                    details={"note": req.note})
    return {"alert": current[alert_id], "acknowledgement": result}


@app.post("/sources/verify")
def source_verify(req: SourceVerifyRequest):
    try:
        return verify_source_url(req.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ingest/rss", status_code=201)
def ingest_rss(req: RSSIngestRequest):
    import os, httpx
    from urllib.parse import urlparse
    try:
        validate_public_http_url(req.feed_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    allowed = [x.strip() for x in os.getenv("RSS_FEED_URLS", "").split(",") if x.strip()]
    if allowed and req.feed_url not in allowed:
        raise HTTPException(403, "Feed URL is not in RSS_FEED_URLS allowlist")
    try:
        response = httpx.get(req.feed_url, timeout=8.0, follow_redirects=False,
                             headers={"User-Agent": "GhostSignalFeedIngest/2.3"})
        response.raise_for_status()
        items = parse_rss_feed(response.text, entity=req.entity, topic=req.topic,
                               source_name=req.source_name, source_type=req.source_type.value)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, f"Feed retrieval or parsing failed: {type(exc).__name__}")
    created = []
    for item in items[:req.max_items]:
        try:
            created.append(add_signal(Signal(**item)))
        except Exception:
            continue
    add_audit_event("rss.ingested", resource_type="feed", resource_id=req.feed_url, details={"ingested": len(created)})
    return {"feed_url": req.feed_url, "ingested": len(created), "signals": created}


@app.get("/incidents")
def incidents():
    from collections import defaultdict
    from app.intelligence import analyze_signals
    groups = defaultdict(list)
    for signal in list_signals():
        groups[(signal.entity, signal.topic)].append(signal)
    results = []
    for (entity, topic), records in groups.items():
        analysis = analyze_signals(records)
        triage = classify_severity(analysis)
        results.append({"incident_id": f"{entity}::{topic}", "entity": entity,
                        "topic": topic, "first_seen": min(x.observed_at for x in records).isoformat(),
                        "last_seen": max(x.observed_at for x in records).isoformat(),
                        "report_count": len(records), "status": analysis["status"],
                        "confidence": analysis["confidence"], **triage})
    return sorted(results, key=lambda x: (x["triage_score"], x["last_seen"]), reverse=True)


@app.get("/timeline")
def incident_timeline(entity: str | None = None, topic: str | None = None, limit: int = 200):
    if limit < 1 or limit > 500:
        raise HTTPException(400, "limit must be between 1 and 500")
    records = list_signals(entity, topic)
    records.sort(key=lambda x: x.observed_at, reverse=True)
    return [{"event_id": s.id, "event_type": "signal_received", "entity": s.entity,
             "topic": s.topic, "value": s.value, "source": s.source_name,
             "observed_at": s.observed_at.isoformat(), "received_at": s.received_at.isoformat(),
             "evidence_url": s.evidence_url} for s in records[:limit]]


@app.post("/signals/{signal_id}/review", status_code=201)
def review_signal(signal_id: str, req: SignalReviewCreate):
    signal = next((s for s in list_signals() if s.id == signal_id), None)
    if signal is None:
        raise HTTPException(404, "Signal not found")
    review = add_signal_review(signal_id, req.reviewer, req.verdict, req.notes)
    add_audit_event("signal.reviewed", actor=req.reviewer, resource_type="signal", resource_id=signal_id, details={"verdict": req.verdict})
    # Verified/incorrect outcomes feed the adaptive source reliability model.
    if req.verdict in {"verified", "incorrect"}:
        add_feedback(signal.source_name, signal.source_type.value, req.verdict == "verified", 1.0)
    return {"signal_id": signal_id, "reviews": review,
            "reliability_updated": req.verdict in {"verified", "incorrect"}}


@app.get("/reviews")
def reviews(signal_id: str | None = None):
    return list_signal_reviews(signal_id)


@app.get("/chat/status")
def groq_chat_status():
    import os
    from app.chatbot import DEFAULT_MODEL
    return {"provider": "Groq", "configured": bool(os.getenv("GROQ_API_KEY", "").strip()),
            "model": os.getenv("GROQ_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
            "mode": "evidence-grounded analyst assistant"}


@app.post("/chat")
def groq_analyst_chat(req: AnalystChatRequest):
    from app.chatbot import ChatMessage, ChatRequest, groq_chat
    payload = ChatRequest(message=req.message, entity=req.entity, topic=req.topic,
                          history=[ChatMessage(role=m.role, content=m.content) for m in req.history])
    try:
        answer = groq_chat(payload)
    except TimeoutError as exc:
        raise HTTPException(504, str(exc))
    except RuntimeError as exc:
        message = str(exc)
        status = 503 if "not configured" in message else 502
        raise HTTPException(status, message)
    add_audit_event("analyst_chat.completed", resource_type="chat",
                    details={"entity": req.entity, "topic": req.topic, "provider": "Groq"})
    return {"provider": "Groq", "model": __import__("os").getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            "answer": answer, "grounded_scope": {"entity": req.entity, "topic": req.topic},
            "note": "Answer generated from stored GHOST SIGNAL evidence; not a live web search."}
