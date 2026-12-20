# GHOST SIGNAL — Feature completion map

This release implements the Milestone 2.3 feature set proposed in the project conversation.

| Feature | Status | Where |
|---|---|---|
| External source ingestion | Implemented: pull RSS 2.0 and Atom feeds | `POST /ingest/rss`, dashboard feed form |
| Automated source verification | Implemented: bounded HTTP HEAD reachability check | `POST /sources/verify` |
| AI-powered investigation | Implemented: optional Strands agent with deterministic fallback | `POST /investigate`, dashboard investigator |
| Historical incident tracking | Implemented: entity/topic incident register and signal event history | `GET /incidents`, `GET /timeline` |
| Alert severity prediction | Implemented as transparent deterministic triage rules, not ML prediction | `classify_severity`, `GET /incidents` |
| Interactive claim/evidence timeline | Implemented as filterable API timeline with dashboard event list and evidence links | `GET /timeline`, dashboard |
| Human verification and feedback | Implemented: verified/incorrect/inconclusive review; decisive verdicts update source posterior | `POST /signals/{id}/review`, `GET /reviews` |

## Intentionally not claimed as complete

- Continuous web crawling or automatic discovery of arbitrary feeds. RSS ingestion is an explicit pull operation.
- A trained severity-prediction model. Current triage is deterministic and explainable.
- Truth certification from URL reachability. A reachable source is not necessarily accurate.
- Live AWS deployment. DynamoDB, EventBridge and Bedrock require account setup, IAM permissions, model access, deployment and validation.
- Production security certification. Authentication, authorization, audit retention policies, rate limiting, controlled egress, and operational monitoring are deployment requirements.

## Milestone 2.4 — Operational hardening
- Optional API-key middleware (`X-API-Key`) for shared demonstrations.
- Per-process rate limiting with configurable request budget/window.
- Append-only audit events for signal creation, review, reliability feedback, RSS ingestion and CSV export.
- Readiness probe, operational metrics endpoint and CSV evidence export.
- Operational/security setup notes and explicit production boundaries in README.


## 2.5 Decision assurance (new)
- Leave-one-provenance-cluster-out robustness analysis
- Source concentration / HHI diagnostic
- Ranked verification priorities
- 1h / 6h / 24h freshness forecast
- SHA-256 hash-linked audit integrity verification
- Analyst alert acknowledgement workflow

These are explainability and governance aids. They are not calibrated risk probabilities, causal inference, signed audit records, or automatic incident resolution.


## 2.7 Kolkata real-world dataset integration
- Open-Meteo current conditions and next-24-hour forecast importer.
- Open-Meteo historical archive importer with bounded date range.
- Community Kolkata GTFS import (routes, stops, trips, stop times, agencies, calendars).
- OpenStreetMap Overpass live mapped public-transport infrastructure snapshot.
- NDMA SACHET India CAP RSS and linked CAP XML disaster-alert ingestion with Kolkata/West Bengal text matching plus cached, official CAP polygon-intersection fallback when a polygon URL is supplied. Numeric LGD codes are preserved, not guessed into district names.
- Separate persistent external-record catalog so reference datasets are not misrepresented as claims; weather and local CAP alerts are also normalized into the existing evidence engine.
- Dataset status, record inspection and Kolkata summary APIs; dashboard sync controls; audit events for syncs.

### Data-source boundaries
- No verified public Kolkata GTFS-Realtime feed is included; static GTFS and OSM snapshots are not live operational train/bus status.
- Open-Meteo values are model/reanalysis products, not direct local station measurements.
- NDMA RSS is India-wide; local text/area matching may miss abbreviated or geocoded-only alerts.
- Connector tests use mocked HTTP; live provider calls must be manually verified in the target environment.
