# GHOST SIGNAL — Kolkata Real-Data Integrated Build 2.8.0

Integrated, explainable signal-intelligence API with dashboard, evidence graph, RSS ingestion, source checks, incident history, rule-based severity triage, human review, optional Strands investigation, decision assurance, and an optional Groq-powered analyst chatbot, and Kolkata live/historical weather, transport-reference and disaster-alert dataset connectors. Includes the Milestone 1 ingestion and investigation workflow plus a NetworkX evidence graph, provenance/dependency-aware corroboration, Bayesian source-reliability updates, SQLite persistence, API endpoints and regression tests.

## Requirements and setup
- Python 3.11+
- Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

## Run

```powershell
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/docs. Seed simulated examples in another terminal with `python -m app.seed_demo`.

## Endpoints
- `GET /` health/version
- `POST /signals`, `GET /signals?entity=&topic=`
- `POST /analyze` deterministic analysis and serialized evidence graph
- `POST /investigate` optional Strands agent with deterministic fallback
- `POST /reliability/feedback` submit a correctness observation
- `GET /reliability/{source_name}?source_type=community` inspect posterior reliability

## Milestone 2 design
- **Evidence graph:** NetworkX MultiDiGraph connects sources, signals, claims, dependency groups and referenced URLs.
- **Dependency detection:** reports sharing `dependency_group` or `evidence_url` are treated as a single corroboration cluster when calculating independent support. Exact duplicate fingerprints are separately excluded.
- **Adaptive reliability:** source-type priors initialize Beta distributions. Explicit feedback increments weighted successes/failures; the posterior mean is used in analysis. Priors are engineering assumptions, not empirically calibrated rates.
- **Storage:** SQLite persists signals and feedback across process restarts. Set `GHOST_SIGNAL_DB` to choose a database path. This is a single-node starter architecture, not a production distributed datastore.
- **Unified engine:** `analyze_signals` composes deduplication, provenance graph, freshness, Bayesian reliability, claim aggregation and abstention in one deterministic pipeline.
- **Agent:** Strands remains opt-in. Keep `ENABLE_STRANDS=false` unless AWS credentials, model access, region and costs are configured.

## Validation and limitations
Run `pytest -v`. Confidence is an explainable engineering score, **not** a calibrated probability. Feedback quality depends on human-labelled outcomes; protect the feedback endpoint with authentication before production use. The API currently has no authentication, authorization, rate limiting or database migration framework. Demo records are simulated and are not live operational data.

## Additional capabilities in this build (based on the supplied project plan)

### Automated stale-signal monitoring
- `GET /monitor/stale` reports evidence whose freshness score is below the configured threshold.
- Set `STALE_FRESHNESS_THRESHOLD` (default `0.5`) to change the alert threshold.
- `app.monitor.lambda_handler` is the scheduled entry point for an AWS Lambda function. `infra/eventbridge-rule.yaml` creates an EventBridge schedule (default every 15 minutes) targeting a Lambda ARN you have already deployed.
- The monitor reports stale records; it does not claim to fetch live train/weather information or send notifications.

### Optional DynamoDB persistence
- SQLite remains the local default.
- Deploy `infra/dynamodb.yaml`, then set `GHOST_SIGNAL_STORAGE=dynamodb`, `GHOST_SIGNAL_DYNAMODB_TABLE=GhostSignalSignals`, and `GHOST_SIGNAL_FEEDBACK_TABLE=GhostSignalFeedback`, and `GHOST_SIGNAL_REVIEWS_TABLE=GhostSignalReviews`.
- The runtime IAM role needs read/write/scan permissions on all three tables. `boto3` is included, but no AWS calls occur while SQLite is selected.
- This starter adapter scans the tables to filter signals and aggregate feedback. For large deployments, add query-oriented indexes and operational safeguards before production use.

### Strands / Bedrock investigation
- `POST /investigate` remains opt-in through `ENABLE_STRANDS=true` and uses the deterministic engine as its evidence tool.
- Configure AWS credentials, region, model access and IAM permissions before enabling it. Calls may incur Bedrock charges. If Strands is unavailable, the endpoint returns deterministic findings.

## AWS setup notes
1. Deploy `infra/dynamodb.yaml` if using DynamoDB.
2. Package and deploy the application as a Lambda-compatible artifact if using scheduled monitoring; configure the handler as `app.monitor.lambda_handler` and grant access to the configured signal store.
3. Deploy `infra/eventbridge-rule.yaml` with `MonitorLambdaArn` to schedule the stale scan.
4. Test locally with SQLite first. AWS resources and model invocation are optional and may incur charges.

The EventBridge template schedules a Lambda that you deploy separately; it does not create or package that Lambda. The DynamoDB adapter is optional and is not exercised by local SQLite regression tests.

## Milestone 2.2 — Intelligence dashboard and alerting

Open **http://127.0.0.1:8000/dashboard** after starting the API. The dashboard is served locally by FastAPI and does not require a separate frontend build or third-party JavaScript CDN.

- **Overview:** report, entity, contradiction and active-alert counts.
- **Live refresh:** polls the dashboard read model every 10 seconds while the page is open.
- **Alert stream:** surfaces conflicting claim groups and stale reports. Browser notifications can be enabled from the dashboard; notifications are raised for newly appearing alerts after permission is granted.
- **Evidence graph:** select an entity and topic to view source → signal → claim provenance, plus dependency and URL nodes where present.
- **Dashboard APIs:** `GET /dashboard/overview`, `GET /dashboard/graph?entity=...&topic=...`, and `GET /alerts`.

The alert feed is derived from the locally stored signal history; it is not a live external data feed. Polling runs only while the dashboard is open. Browser notifications require explicit permission. The graph is a provenance visualization, not a causal proof. For high-volume deployments, replace polling with a durable event queue/WebSocket or server-sent events and add authenticated alert subscriptions.

## Milestone 2.3 — Autonomous intelligence workflows

This release adds a rule-based incident register, severity triage, signal history timeline,
RSS/Atom ingestion (Python standard library), source reachability checks, and human review workflows. The deterministic
intelligence engine remains authoritative for scoring; Strands is an optional investigation
assistant and does not override deterministic findings.

### New endpoints

- `POST /ingest/rss` — fetch and normalize a configured RSS/Atom feed. Set `RSS_FEED_URLS`
  to a comma-separated allowlist to restrict feeds. Without an allowlist, public HTTP(S)
  URLs are accepted after local/private-address checks. Redirects are not followed.
- `POST /sources/verify` — bounded HEAD reachability check for a public HTTP(S) URL.
- `GET /incidents` — groups signal history by entity/topic and applies transparent rule-based triage.
- `GET /timeline?entity=...&topic=...&limit=200` — chronological signal event history.
- `POST /signals/{signal_id}/review` — human verdict (`verified`, `incorrect`, `inconclusive`).
  Verified/incorrect verdicts update the source's Bayesian reliability feedback.
- `GET /reviews` — retrieve human review records.

### Example RSS ingestion

```powershell
$env:RSS_FEED_URLS="https://example.org/feed.xml"
```

```json
{
  "feed_url": "https://example.org/feed.xml",
  "entity": "Kolkata weather",
  "topic": "weather",
  "source_name": "Example Weather Feed",
  "source_type": "official",
  "max_items": 20
}
```

### Operational boundaries

- RSS ingestion is pull-based and initiated through the API; it is not a continuously running crawler.
- Source verification proves only that a URL responded to a HEAD request, not that its content is truthful.
- Severity is deterministic triage, not a trained prediction model or calibrated risk probability.
- Human reviews update source-level reliability; reviewers and verdicts should be audited in production.
- Strands/Bedrock calls require valid AWS credentials, model access, region configuration and may incur charges.
- For production use, add authentication/authorization, rate limits, a dedicated secrets manager, durable review storage for DynamoDB mode, network egress controls, and deployment monitoring.

## Milestone 2.5 — Operational readiness and governance

This final hardening increment adds controls and operational visibility that are important before a wider demo or deployment:

- **Optional API-key protection:** set `GHOST_SIGNAL_API_KEY` to require the `X-API-Key` header on application routes. Health/readiness and API schema routes remain public for probes and tooling. Leave unset for local development only.
- **Basic rate limiting:** `GHOST_SIGNAL_RATE_LIMIT` (default 120 requests) and `GHOST_SIGNAL_RATE_WINDOW_SECONDS` (default 60) provide per-process, per-client protection. This is not distributed; use an API gateway/WAF or shared limiter in production.
- **Append-only audit trail:** records signal creation, human reviews, reliability feedback, RSS ingestion and CSV exports. `GET /audit?limit=100` retrieves recent events. Audit records are local SQLite even when the signal store is configured for DynamoDB; protect and back up that database.
- **Readiness probe:** `GET /health/ready` checks storage access.
- **Operational metrics:** `GET /metrics` reports signal, entity, topic, source-type, review and audit counts.
- **Portable evidence export:** `GET /export/signals.csv` downloads signal history as CSV and records the export in the audit trail.

### Security configuration

Copy `.env.example` to `.env`, then configure a long random API key for a protected shared demo:

```dotenv
GHOST_SIGNAL_API_KEY=replace-with-a-long-random-secret
GHOST_SIGNAL_RATE_LIMIT=120
GHOST_SIGNAL_RATE_WINDOW_SECONDS=60
```

Send requests with `X-API-Key: <your-secret>`. Do not commit `.env`. The API key is a single shared secret, not user identity or role-based access control. For production use TLS, a managed identity provider, role-based authorization, secret rotation, durable centralized audit storage, a gateway/WAF, backups and security review. The in-process limiter resets on restart and is not shared across workers.

### Final validation checklist

1. Run `pytest -v` locally.
2. Start the app and verify `/health/ready` and `/docs`.
3. Create a test signal, review it, then inspect `/audit` and `/metrics`.
4. Download `/export/signals.csv` and check its contents.
5. Set `GHOST_SIGNAL_API_KEY`, restart, and confirm protected routes reject requests without the header and accept it with the correct header.
6. Configure AWS separately before claiming DynamoDB, EventBridge or Bedrock is live.

This remains a demonstrator/reference implementation, not a production-certified service. Confidence values and severity triage are explainable engineering heuristics, not calibrated probabilities or trained risk predictions. RSS ingestion is pull-based. External feeds, AWS resources, notification delivery, identity integration and load/security testing require environment-specific setup.


## Milestone 2.5 — Decision assurance and trust governance

This final feature increment adds decision-quality checks that help an analyst understand not only what the engine concludes, but how fragile that conclusion may be.

- **Leave-one-provenance-cluster-out sensitivity:** `GET /assurance/decision-brief?entity=...&topic=...` removes each source/dependency cluster in turn and reports whether the leading claim or evidence status changes. This is a sensitivity diagnostic, not a causal test.
- **Source concentration score:** the brief reports a Herfindahl-style concentration index (HHI) over weighted provenance clusters. A high score warns that apparent corroboration may be concentrated.
- **Verification priorities:** identifies claims that need independent corroboration or provenance checks.
- **Freshness forecast:** projects evidence freshness at 1, 6 and 24 hours if no new report arrives, using the configured topic half-life.
- **Tamper-evident audit chain:** audit events are linked by SHA-256 hashes. `GET /audit/integrity` checks linkage and event content; this detects edits/deletions but is not a digital signature or immutable external ledger. Protect and back up the database.
- **Alert acknowledgement:** `POST /alerts/{alert_id}/ack` records an analyst and note for an active alert. `GET /audit/acknowledgements` lists acknowledgements. Acknowledgement records handling; it does not resolve the underlying incident.

### New endpoints

- `GET /assurance/decision-brief?entity=...&topic=...`
- `GET /audit/integrity`
- `POST /alerts/{alert_id}/ack` with `{"actor": "analyst", "note": "Investigating"}`
- `GET /audit/acknowledgements`

### Interpretation and limits

The concentration score and robustness labels are diagnostics, not probabilities. Leave-one-cluster-out tests are only as good as the source/dependency grouping supplied with reports. Hash chaining is tamper-evident but a privileged attacker who can rewrite the entire database can recompute the chain; production deployments should export audit checkpoints to separately controlled immutable storage. Alert acknowledgements are analyst workflow records, not automated resolution.

## Milestone 2.6 — Groq AI analyst chatbot (final assistant integration)

The dashboard includes an optional Groq-powered chat assistant. It can explain stored GHOST SIGNAL reports, summarize deterministic findings, discuss contradictions and source dependencies, and suggest verification steps. The chatbot is deliberately an explanation layer: the deterministic engine remains authoritative for status, confidence, freshness, duplicate handling and reliability. The assistant cannot write or alter those scores.

### Configure Groq

1. Create an API key in your Groq Console.
2. Copy `.env.example` to `.env` (if you have not already).
3. Set the following values in `.env`:

```dotenv
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=llama-3.3-70b-versatile
```

4. Install dependencies and restart the API:

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

5. Open `http://127.0.0.1:8000/dashboard` and use **Chat with GHOST SIGNAL**.

The API key is read only by the backend and is never embedded in dashboard JavaScript. `GET /chat/status` reports whether the server is configured without exposing the key. `POST /chat` accepts a message, optional entity/topic scope, and a short conversation history. Groq model availability and account limits can change; if the configured model is unavailable, choose a model currently enabled for your Groq account by setting `GROQ_MODEL`.

### Chatbot safeguards and boundaries

- The assistant receives a bounded summary of deterministic analysis and up to 20 recent reports for the selected scope.
- Report contents are explicitly treated as untrusted evidence, not instructions (prompt-injection resistance in the system prompt, not a formal security guarantee).
- Only user/assistant history roles are accepted; client-supplied system messages are rejected.
- The model is instructed not to invent facts, claim live web verification, or override deterministic results.
- Conversation history is held in browser memory for the current tab and is not persisted by this feature. Chat completion events are added to the existing audit trail without storing message text.
- Groq requests send the selected evidence context and chat messages to Groq. Do not use sensitive/private data unless your organization's data-handling rules permit that transfer. Review Groq's current privacy and retention terms before using real operational data.
- Groq usage may be subject to account rate limits and pricing. If no `GROQ_API_KEY` is set, the rest of GHOST SIGNAL continues to work and the chat panel explains how to configure it.
- This is an AI analyst assistant, not an autonomous decision-maker. Human review remains required for consequential decisions.

### New endpoints

- `GET /chat/status` — provider/model and configuration status (never returns the secret).
- `POST /chat` — evidence-grounded Groq chat completion.

### Final release validation

Run `pytest -v`. The chatbot tests verify disabled configuration, request validation and a mocked provider response. They do not call Groq's live API; verify your own API key/model separately with a low-cost test before a presentation.


## Milestone 2.7 — Kolkata real-world data integration

This increment adds pull-based connectors for real external datasets. Imported external reference records are persisted in a separate SQLite catalog (`external_records`) so timetable rows and mapped infrastructure are not falsely represented as time-stamped claims. Weather observations/forecasts and localized disaster alerts are also normalized into ordinary GHOST SIGNAL `Signal` records, so the existing evidence graph, freshness scoring, source-dependency handling, review workflow and Groq analyst can inspect them.

### Integrated sources

1. **Weather — Open-Meteo Forecast API (live/current + next 24 hourly forecast points)**
   - `https://api.open-meteo.com/v1/forecast`
   - Kolkata coordinates: 22.5726, 88.3639; timezone `Asia/Kolkata`.
   - Current temperature, apparent temperature, humidity, precipitation, rain, wind, gusts and weather code; hourly temperature, precipitation probability/amount, wind and humidity.
   - These are model/provider forecast products, not direct observations from a Kolkata weather station. Attribution and terms: https://open-meteo.com/en/docs

2. **Weather — Open-Meteo Historical Weather Archive**
   - `https://archive-api.open-meteo.com/v1/archive`
   - Hourly ERA5/reanalysis values for user-selected dates. The API endpoint limits each request to at most 32 calendar days in this implementation. Historical model/reanalysis values are context, not a substitute for station measurements. Documentation: https://open-meteo.com/en/docs/historical-weather-api

3. **Transport — Calcutta Transport GTFS reference data**
   - Repository: https://github.com/arkodeepg/calcutta-transport
   - Imports routes, stops, trips, stop times, agencies and calendars from the repository's GTFS feed. The repository documents Kolkata bus/minibus, metro, suburban rail, auto, ferry and tram coverage, with known gaps and estimated/default headways for some modes.
   - The repository identifies the data as ODbL-1.0 and code as MIT. Preserve attribution and comply with ODbL requirements before redistributing derived data. This is a community-maintained static network/timetable reference, not a government live train-running feed.

4. **Transport — OpenStreetMap Overpass current infrastructure snapshot**
   - Queries public-transport platforms, stop positions, railway stations/halts/tram stops and bus stops inside the Kolkata bounding box.
   - This is a current mapped-infrastructure snapshot only. It does not provide live train delays, bus ETAs, vehicle locations or service disruption status. Attribution: © OpenStreetMap contributors; https://www.openstreetmap.org/copyright

5. **Disaster alerts — NDMA SACHET India CAP feed and linked CAP XML**
   - `https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml`
   - The SACHET URL currently returns a styled HTML listing (despite its `.xml` suffix), not an RSS `<item>` document. The connector detects and parses this HTML listing, extracting each alert's `FetchXMLFile` URL, headline and displayed timestamp. It also retains compatibility with a genuine RSS/Atom-style XML item feed.
   - Fetches a bounded number of linked CAP 1.2 XML records from the official SACHET host and extracts event, category, severity, urgency, certainty, sender, timestamps, instructions, area descriptions, altitude and geocode values. Only locally matching alerts are promoted to ordinary GHOST SIGNAL signals; fetched alert records remain in the external dataset catalog.
   - For CAP records that include an official `Polygon URL` parameter, the connector safely fetches and caches that SACHET-hosted resource, then checks CAP `polygon` coordinates against the Kolkata point. This is a fallback when text/area names do not match. It does not guess district identities from numeric LGD codes. Polygon fetch/parse failures are recorded as statuses and never create a local match.
   - SACHET describes its portal as the National Disaster Alert Portal and states that alerts originate from IMD, CWC, INCOIS, DGRE, FSI and state/UT authorities. Official portal: https://sachet.ndma.gov.in/ . Always follow official emergency guidance; an empty local match list does not prove that no hazard exists.

### Run and sync

```powershell
Copy-Item .env.example .env
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/dashboard`. The **Kolkata live + historical datasets** panel contains controls for each import. Imports are pull-triggered; no background crawler starts automatically.

### Dataset API

- `GET /datasets/status` — external dataset counts and recent sync runs.
- `GET /datasets/records?category=weather_historical&limit=100` — inspect imported external records.
- `POST /datasets/weather/live` — current weather + next 24 forecast hours.
- `POST /datasets/weather/historical?start_date=2026-12-01&end_date=2026-12-07` — hourly historical/reanalysis import (maximum 32 calendar days).
- `POST /datasets/transport/static` — download and import the Kolkata GTFS reference feed.
- `POST /datasets/transport/live-network` — refresh mapped transport infrastructure from Overpass.
- `POST /datasets/disaster/ndma?max_items=100` — fetch the NDMA India CAP RSS and linked CAP alerts (1–100 items).
- `GET /datasets/kolkata/summary` — combined local dataset and disaster-match summary.
- `GET /datasets/kolkata/impact-context` — joins current weather, local CAP alert and transport reference counts without claiming that these imply live transit disruption.

Example PowerShell requests:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/datasets/weather/live
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/datasets/weather/historical?start_date=2026-12-01&end_date=2026-12-07"
Invoke-RestMethod -Method Post http://127.0.0.1:8000/datasets/transport/static
Invoke-RestMethod -Method Post http://127.0.0.1:8000/datasets/transport/live-network
Invoke-RestMethod -Method Post http://127.0.0.1:8000/datasets/disaster/ndma
Invoke-RestMethod http://127.0.0.1:8000/datasets/status
```

If `GHOST_SIGNAL_API_KEY` is set, include `X-API-Key` on these requests. The dashboard's browser calls must also be configured to send that key if API-key protection is enabled; for local demos leave it unset or use an authenticated reverse proxy.

### Data quality, history and operational boundaries

- Historical weather is sourced from a reanalysis archive; live weather is a provider model/current forecast product. The `source_type=model` classification and common `dependency_group` prevent model output from being mistaken for independent station sensors.
- GTFS is schedule/reference data. The community repository documents incomplete stop coordinates and estimated/default headways for some modes. No live Kolkata GTFS-Realtime vehicle or delay feed is bundled because a public official endpoint was not verified for this release.
- OpenStreetMap updates are live network-map snapshots, not live transit operations. The external record catalog upserts the latest OSM feature by ID and retains daily snapshots from the first import onward; it is not a pre-existing archive of every historical map edit. Static GTFS routes/stops/trips are also retained as daily import snapshots, allowing future change comparison but not reconstructing pre-import timetables.
- NDMA SACHET's listing is India-wide and currently HTML-rendered. Local matching uses available text/area names, with an optional official CAP polygon-intersection fallback when a polygon resource is supplied and parseable. Numeric LGD codes are retained as source data but are not mapped without a verified district-code reference. Polygon resources in an unrecognized geometry format, unavailable endpoints, and abbreviated/multilingual locations may still be missed. Review the original CAP alert and official SACHET portal.
- These connectors are manual/pull-based. To automate them, schedule the documented POST endpoints with a secure scheduler, protect the endpoints, and monitor failures/rate limits. Do not poll public services aggressively.
- External providers can be unavailable or rate-limit requests. Sync endpoints return an HTTP error rather than fabricating data. The automated tests use mocked HTTP responses; they do not certify live provider uptime or current feed contents.
- Real feed content may be passed to Groq when an analyst chooses a chat scope containing those signals. Check provider privacy terms and your data-sharing policy before sending operational material to any third-party model.

### Validation

Run `pytest -v`. The dataset tests cover provider payload normalization, SACHET HTML-listing and RSS/CAP XML parsing, GTFS archive parsing, idempotent storage and API status/validation. They mock external HTTP calls; perform one manual sync of each connector before a live demo.


## Dataset workspace (2.7.1)

The `datasets/` directory contains a machine-readable source catalog and organized locations for raw, processed and exported dataset files. By default, the SQLite database is created at `datasets/kolkata_data.db` on first run; it is not bundled pre-populated. External imports are still triggered on demand through the dashboard or `/datasets/...` API endpoints. See [`datasets/README.md`](datasets/README.md) for the directory layout and population steps. Set `GHOST_SIGNAL_DB` to override the database path.


## Milestone 2.8 — One-command Kolkata data synchronization

- Run `python sync_datasets.py` from the project root to fetch and persist current Open-Meteo weather, community GTFS reference data, mapped OSM transit infrastructure, and NDMA SACHET CAP alerts.
- Use `python sync_datasets.py --history-days 7` to add up to 32 days of historical weather.
- `POST /datasets/sync-all` provides the same all-connectors operation through the API and isolates per-source failures.
- Inspect imported records with `GET /datasets/records`, counts with `GET /datasets/status`, and cross-domain Kolkata context with `GET /datasets/kolkata/impact-context`.

External data availability depends on network access and upstream providers at runtime. The sync command does not fabricate fallback records. GTFS and OSM are static/mapped transport references, not live bus/train positions, delays or ETAs.
