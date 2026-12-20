"""Fetch and persist the configured public Kolkata datasets.

Run from the project root: python sync_datasets.py
Optional historical weather import: python sync_datasets.py --history-days 7
"""
import argparse
import json
from datetime import date, timedelta

from app.data_sources import (
    ingest_weather_live, ingest_weather_historical, ingest_transport_static,
    ingest_transport_live_network, ingest_ndma_alerts,
)


def main():
    parser = argparse.ArgumentParser(description="Sync GHOST SIGNAL Kolkata public datasets")
    parser.add_argument("--history-days", type=int, default=0,
                        help="also import this many completed days of historical weather (1-32)")
    args = parser.parse_args()
    if args.history_days < 0 or args.history_days > 32:
        parser.error("--history-days must be between 0 and 32")
    jobs = [
        ("weather_live", ingest_weather_live),
        ("transport_static_gtfs", ingest_transport_static),
        ("transport_osm_network", ingest_transport_live_network),
        ("disaster_ndma_cap", ingest_ndma_alerts),
    ]
    if args.history_days:
        end = date.today() - timedelta(days=1)
        start = end - timedelta(days=args.history_days - 1)
        jobs.insert(1, ("weather_historical", lambda: ingest_weather_historical(start, end)))
    results = {}
    for name, operation in jobs:
        try:
            results[name] = {"status": "success", **operation()}
        except Exception as exc:
            results[name] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps({"location": "Kolkata, West Bengal, India", "results": results,
                      "succeeded": sum(x["status"] == "success" for x in results.values()),
                      "total": len(jobs)}, indent=2, default=str))
    if any(x["status"] == "error" for x in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
