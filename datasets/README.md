# Dataset directory

This folder is the local data workspace for GHOST SIGNAL's Kolkata weather, transport and disaster datasets.

## Layout

- `kolkata_data.db` — created automatically at runtime; SQLite database containing the application store, normalized external dataset records, dataset sync history and HTTP cache. It is intentionally not shipped with the ZIP.
- `catalog.json` — machine-readable inventory of the integrated datasets, providers, refresh endpoints and known limitations.
- `raw/` — reserved for optional provider payload exports or source snapshots. The current connectors keep HTTP cache bodies in SQLite; they do not automatically write raw files here.
- `processed/` — reserved for derived/cleaned exports. Current normalized records are stored in SQLite, not automatically exported here.
- `exports/` — destination for user-created CSV/JSON extracts.

## Populate the datasets

Run all four live connectors in one command from the project root:

```powershell
python sync_datasets.py
```

To additionally import recent historical weather (up to 32 days):

```powershell
python sync_datasets.py --history-days 7
```

The equivalent API operation is `POST /datasets/sync-all`. It attempts each connector independently and reports partial failures rather than hiding them.

## Populate the datasets

Start the application, then use the dashboard's Kolkata dataset panel or call the API endpoints:

- `POST /datasets/weather/live`
- `POST /datasets/weather/historical?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD`
- `POST /datasets/transport/static`
- `POST /datasets/transport/live-network`
- `POST /datasets/disaster/ndma`

Inspect imported records at `GET /datasets/records` and sync history at `GET /datasets/status`. Imports are on-demand; the application does not run a background scheduler by default.

## Data quality and interpretation

- Open-Meteo data is forecast/model/reanalysis output, not direct station telemetry.
- Calcutta Transport GTFS is static schedule/reference data. It does not provide live bus/train positions, delays or ETAs.
- OpenStreetMap/Overpass represents mapped infrastructure, not operational service status.
- NDMA SACHET's `.xml` feed URL currently serves a styled HTML listing containing individual `FetchXMLFile` links. The connector parses this listing, fetches linked CAP 1.2 XML documents and stores normalized alert records. It remains compatible with a genuine RSS item feed if the provider changes the response format.
- SACHET is an India-wide alert source; local matching can miss alerts whose geography is only encoded in CAP polygons or abbreviated text.
- Transport snapshots only build history from the first import made by this application; they do not recreate older timetable versions.

See the root `README.md` for source attribution, licensing notes and setup instructions.

### NDMA SACHET CAP ingestion

The SACHET connector imports the India-wide listing and independently fetches each
retained `FetchXMLFile` link. CAP XML is parsed into the `cap` object, including
alert metadata, severity/urgency/certainty, effective/onset/expiry, instructions,
area descriptions, area geocodes, polygons and circles. Individual CAP fetch or
parse failures are retained as listing records with `cap_fetch_status=failed`;
they do not abort the sync. `cap_xml_attempted`, `cap_xml_parsed`, and
`cap_xml_failed` are reported by the sync result. National alerts remain stored;
Kolkata/West Bengal promotion is based on listing text and parsed CAP area text
and geocode values.
