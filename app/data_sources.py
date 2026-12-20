"""Real-data connectors for Kolkata weather, transport and disaster alerts.

Weather: Open-Meteo forecast + historical archive.
Transport: community-maintained Calcutta Transport GTFS reference feed and
           live OpenStreetMap Overpass infrastructure snapshot. Neither is a
           live train/bus operations feed.
Disaster: NDMA SACHET India CAP RSS and linked CAP XML alerts.
"""
from __future__ import annotations
import csv
import io
from html.parser import HTMLParser
import json
import os
import re
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse, urljoin, urlunparse
from zoneinfo import ZoneInfo
import httpx
import xml.etree.ElementTree as ET

from app.external_store import upsert_record, upsert_many, record_sync, get_http_cache, set_http_cache
from app.models import Signal
from app.store import add_signal

KOLKATA = {"name": "Kolkata, West Bengal, India", "latitude": 22.5726, "longitude": 88.3639,
           "timezone": "Asia/Kolkata"}
WEATHER_SOURCE = "Open-Meteo"
NDMA_RSS_URL = os.getenv("NDMA_CAP_RSS_URL", "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml").strip()
TRANSPORT_REPO_ZIP = "https://github.com/arkodeepg/calcutta-transport/archive/refs/heads/main.zip"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
LOCAL_TERMS = ("kolkata", "calcutta", "west bengal", "howrah", "hooghly", "hugli",
               "north 24 parganas", "south 24 parganas", "nadia", "purba medinipur",
               "east midnapore", "paschim medinipur", "west midnapore", "bankura",
               "purulia", "birbhum", "murshidabad", "bardhaman", "burdwan", "barrackpore",
               "darjeeling", "kalimpong", "jalpaiguri", "alipurduar", "cooch behar",
               "uttar dinajpur", "dakshin dinajpur", "malda", "jhargram",
               "purba bardhaman", "paschim bardhaman", "east burdwan", "west burdwan")


def _now():
    return datetime.now(timezone.utc)


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        # Open-Meteo is requested with Asia/Kolkata and returns local wall-clock
        # timestamps without an offset in its ISO strings.
        parsed = parsed.replace(tzinfo=ZoneInfo(KOLKATA["timezone"]))
    return parsed.astimezone(timezone.utc)


def _signal_id(source: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ghost-signal:{source}:{key}"))


def _store_weather_observation(source_label: str, timestamp: str, metric: str, value: Any,
                               unit: str, evidence_url: str, kind: str):
    if value is None:
        return False
    observed = _parse_dt(timestamp)
    rendered = f"{value} {unit}".strip()
    key = f"{timestamp}:{metric}"
    payload = {"location": KOLKATA["name"], "metric": metric, "value": value, "unit": unit,
               "time": observed.isoformat(), "data_kind": kind, "provider": WEATHER_SOURCE,
               "evidence_url": evidence_url}
    upsert_record(f"weather_{kind}", WEATHER_SOURCE, key, payload, observed.isoformat())
    signal = Signal(id=_signal_id(source_label, key), entity="Kolkata", topic=f"weather_{metric}",
                    value=rendered, source_name=source_label, source_type="model", observed_at=observed,
                    location=KOLKATA["name"], details=f"Open-Meteo {kind} weather data; model-derived provider data, not a local station observation.",
                    evidence_url=evidence_url, dependency_group="open-meteo-kolkata-weather")
    add_signal(signal)
    return True


def ingest_weather_live() -> dict:
    started = _now().isoformat()
    url = "https://api.open-meteo.com/v1/forecast"
    params = {"latitude": KOLKATA["latitude"], "longitude": KOLKATA["longitude"],
              "timezone": KOLKATA["timezone"], "forecast_days": 2,
              "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,wind_speed_10m,wind_gusts_10m,weather_code",
              "hourly": "temperature_2m,precipitation_probability,precipitation,wind_speed_10m,relative_humidity_2m"}
    response = httpx.get(url, params=params, timeout=20, follow_redirects=True,
                         headers={"User-Agent": "GhostSignal/2.7 (open-data integration)"})
    response.raise_for_status()
    data = response.json()
    current = data.get("current", {})
    current_units = data.get("current_units", {})
    imported = 0
    current_time = current.get("time")
    for metric, value in current.items():
        if metric == "time":
            continue
        imported += _store_weather_observation("Open-Meteo Current", current_time, metric, value,
                    current_units.get(metric, ""), url, "live")
    hourly = data.get("hourly", {})
    hourly_units = data.get("hourly_units", {})
    times = hourly.get("time", [])
    # Keep the next 24 forecast hours in the normalized evidence stream.
    for idx, stamp in enumerate(times[:24]):
        for metric, values in hourly.items():
            if metric == "time" or idx >= len(values):
                continue
            imported += _store_weather_observation("Open-Meteo Forecast", stamp, metric, values[idx],
                        hourly_units.get(metric, ""), url, "forecast")
    result = {"dataset": "kolkata_weather_live", "provider": WEATHER_SOURCE,
              "location": KOLKATA["name"], "records_upserted": imported,
              "current": current, "hourly_forecast_hours": min(24, len(times)),
              "source_url": url, "data_note": "Forecast/model data; not a substitute for official warnings or station observations."}
    record_sync("kolkata_weather_live", "success", imported, {"current_metrics": len(current)-1,
                "forecast_hours": min(24, len(times))}, started)
    return result


def ingest_weather_historical(start: date, end: date) -> dict:
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    if (end - start).days > 31:
        raise ValueError("Historical weather import is limited to 32 calendar days per request")
    started = _now().isoformat()
    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {"latitude": KOLKATA["latitude"], "longitude": KOLKATA["longitude"],
              "start_date": start.isoformat(), "end_date": end.isoformat(),
              "timezone": KOLKATA["timezone"],
              "hourly": "temperature_2m,relative_humidity_2m,precipitation,rain,wind_speed_10m,weather_code"}
    response = httpx.get(url, params=params, timeout=35, follow_redirects=True,
                         headers={"User-Agent": "GhostSignal/2.7 (open-data integration)"})
    response.raise_for_status()
    data = response.json()
    hourly = data.get("hourly", {})
    units = data.get("hourly_units", {})
    times = hourly.get("time", [])
    imported = 0
    for idx, stamp in enumerate(times):
        for metric, values in hourly.items():
            if metric == "time" or idx >= len(values):
                continue
            imported += _store_weather_observation("Open-Meteo Historical Archive", stamp, metric,
                        values[idx], units.get(metric, ""), url, "historical")
    result = {"dataset": "kolkata_weather_historical", "provider": WEATHER_SOURCE,
              "location": KOLKATA["name"], "start_date": start.isoformat(), "end_date": end.isoformat(),
              "records_upserted": imported, "hours": len(times), "source_url": url,
              "data_note": "ERA5/reanalysis model data; suitable for historical context, not a direct station reading."}
    record_sync("kolkata_weather_historical", "success", imported, {"hours": len(times)}, started)
    return result


def _zip_text_file(archive: zipfile.ZipFile, basename: str) -> list[dict]:
    candidates = [n for n in archive.namelist() if n.lower().endswith("/" + basename.lower()) or n.lower() == basename.lower()]
    if not candidates:
        return []
    # Prefer a GTFS-root file over similarly named documentation files.
    candidates.sort(key=lambda n: ("/gtfs/" not in n.lower(), len(n)))
    raw = archive.read(candidates[0]).decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(raw)))


def ingest_transport_static() -> dict:
    started = _now().isoformat()
    response = httpx.get(TRANSPORT_REPO_ZIP, timeout=45, follow_redirects=True,
                         headers={"User-Agent": "GhostSignal/2.7 (GTFS dataset importer)"})
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        # Support both committed GTFS text files and a nested GTFS ZIP inside
        # the repository archive.
        nested = [name for name in archive.namelist()
                  if name.lower().endswith(".zip") and "/gtfs/" in name.lower()]
        feed = zipfile.ZipFile(io.BytesIO(archive.read(nested[0]))) if nested else archive
        routes = _zip_text_file(feed, "routes.txt")
        stops = _zip_text_file(feed, "stops.txt")
        trips = _zip_text_file(feed, "trips.txt")
        stop_times = _zip_text_file(feed, "stop_times.txt")
        agencies = _zip_text_file(feed, "agency.txt")
        calendars = _zip_text_file(feed, "calendar.txt")
        if nested:
            feed.close()
    if not routes and not stops:
        raise ValueError("The transport repository archive did not contain readable GTFS routes.txt/stops.txt files")
    for row in stop_times[:50000]:
        row["record_key"] = f"{row.get('trip_id', '')}:{row.get('stop_sequence', '')}"
    snapshot_id = _now().date().isoformat()
    for row in routes:
        row["snapshot_record_key"] = f"{snapshot_id}:{row.get('route_id', '')}"
    for row in stops:
        row["snapshot_record_key"] = f"{snapshot_id}:{row.get('stop_id', '')}"
    for row in trips[:20000]:
        row["snapshot_record_key"] = f"{snapshot_id}:{row.get('trip_id', '')}"
    counts = {
        "transport_static_routes": upsert_many("transport_static_routes", "Calcutta Transport GTFS", routes, "route_id"),
        "transport_static_stops": upsert_many("transport_static_stops", "Calcutta Transport GTFS", stops, "stop_id"),
        "transport_static_trips": upsert_many("transport_static_trips", "Calcutta Transport GTFS", trips[:20000], "trip_id"),
        "transport_static_stop_times": upsert_many("transport_static_stop_times", "Calcutta Transport GTFS", stop_times[:50000], "record_key"),
        "transport_static_agencies": upsert_many("transport_static_agencies", "Calcutta Transport GTFS", agencies, "agency_id"),
        "transport_static_calendars": upsert_many("transport_static_calendars", "Calcutta Transport GTFS", calendars, "service_id"),
        "transport_gtfs_route_snapshots": upsert_many("transport_gtfs_route_snapshots", "Calcutta Transport GTFS", routes, "snapshot_record_key"),
        "transport_gtfs_stop_snapshots": upsert_many("transport_gtfs_stop_snapshots", "Calcutta Transport GTFS", stops, "snapshot_record_key"),
        "transport_gtfs_trip_snapshots": upsert_many("transport_gtfs_trip_snapshots", "Calcutta Transport GTFS", trips[:20000], "snapshot_record_key"),
    }
    total = sum(counts.values())
    result = {"dataset": "kolkata_transport_static_gtfs", "source_url": "https://github.com/arkodeepg/calcutta-transport",
              "source_license_note": "Repository identifies code as MIT and data as ODbL-1.0; retain attribution and comply with ODbL when redistributing derived databases.",
              "records_upserted": total, "counts": counts,
              "data_note": "Community-maintained static network and timetable reference. It is not a live train/bus delay or vehicle-position feed; the source documents estimated/default headways for some modes."}
    record_sync("kolkata_transport_static_gtfs", "success", total, counts, started)
    return result


def ingest_transport_live_network() -> dict:
    """Fetch current OSM public-transport infrastructure; not vehicle operations."""
    started = _now().isoformat()
    south, west, north, east = 22.35, 88.15, 22.85, 88.60
    query = f"""[out:json][timeout:25];(
      node[\"public_transport\"~\"platform|stop_position\"]({south},{west},{north},{east});
      node[\"railway\"~\"station|halt|tram_stop\"]({south},{west},{north},{east});
      node[\"highway\"=bus_stop]({south},{west},{north},{east});
    );out body;"""
    response = httpx.post(OVERPASS_URL, data={"data": query}, timeout=40,
                          headers={"User-Agent": "GhostSignal/2.7 (OpenStreetMap public data importer)"})
    response.raise_for_status()
    elements = response.json().get("elements", [])
    rows = []
    for item in elements:
        tags = item.get("tags", {})
        rows.append({"osm_id": f"{item.get('type')}:{item.get('id')}", "osm_type": item.get("type"),
                     "latitude": item.get("lat"), "longitude": item.get("lon"),
                     "name": tags.get("name"), "tags": tags, "snapshot_at": _now().isoformat(),
                     "source_url": "https://www.openstreetmap.org/"})
    saved = upsert_many("transport_live_network", "OpenStreetMap Overpass", rows, "osm_id", "snapshot_at")
    snapshot_id = _now().date().isoformat()
    for row in rows:
        row["snapshot_record_key"] = f"{snapshot_id}:{row['osm_id']}"
    historical_saved = upsert_many("transport_network_snapshots", "OpenStreetMap Overpass", rows,
                                   "snapshot_record_key", "snapshot_at")
    result = {"dataset": "kolkata_transport_live_network", "provider": "OpenStreetMap Overpass",
              "records_upserted": saved, "historical_snapshot_records": historical_saved, "bbox": {"south": south, "west": west, "north": north, "east": east},
              "source_url": OVERPASS_URL,
              "data_note": "Current mapped stops/stations/infrastructure snapshot only. OpenStreetMap does not provide live train delays, bus ETAs or vehicle positions."}
    record_sync("kolkata_transport_live_network", "success", saved, {"elements": len(elements)}, started)
    return result


def _local_match(text: str) -> bool:
    normalized = (text or "").casefold()
    return any(term in normalized for term in LOCAL_TERMS)


def _local_name(element: ET.Element, name: str) -> str | None:
    for child in element.iter():
        if child.tag.split("}")[-1] == name and child.text:
            return child.text.strip()
    return None


def _parse_cap_xml(content: bytes) -> dict:
    """Parse CAP 1.2 XML while preserving structured area/geocode data."""
    root = ET.fromstring(content)
    def children_named(element: ET.Element, name: str):
        return [node for node in element.iter() if node.tag.split("}")[-1] == name]
    def value(element: ET.Element, name: str):
        nodes = children_named(element, name)
        return next((node.text.strip() for node in nodes if node.text and node.text.strip()), None)

    infos = children_named(root, "info")
    info = infos[0] if infos else root
    areas, area_details = [], []
    for area in children_named(info, "area"):
        desc = value(area, "areaDesc")
        geocodes = []
        for geocode in children_named(area, "geocode"):
            name = value(geocode, "valueName")
            code = value(geocode, "value")
            if name or code:
                geocodes.append({"value_name": name, "value": code})
        detail = {"area_desc": desc, "geocodes": geocodes,
                  "polygon": [n.text.strip() for n in children_named(area, "polygon") if n.text],
                  "circle": [n.text.strip() for n in children_named(area, "circle") if n.text]}
        if desc:
            areas.append(desc)
        area_details.append(detail)
    parsed = {"identifier": value(root, "identifier"), "sender": value(root, "sender"),
              "sent": value(root, "sent"), "status": value(root, "status"),
              "msg_type": value(root, "msgType"), "source": value(info, "senderName"),
              "event": value(info, "event"), "headline": value(info, "headline"),
              "description": value(info, "description"), "instruction": value(info, "instruction"),
              "severity": value(info, "severity"), "urgency": value(info, "urgency"),
              "certainty": value(info, "certainty"), "effective": value(info, "effective"),
              "onset": value(info, "onset"), "expires": value(info, "expires"),
              "areas": areas, "area_details": area_details, "category": value(info, "category"),
              "altitude": value(info, "altitude"), "ceiling": value(info, "ceiling"),
              "response_type": value(info, "responseType"),
              "references": value(root, "references"), "web": value(info, "web"),
              "contact": value(info, "contact"),
              "parameter": [{"value_name": value(p, "valueName"), "value": value(p, "value")}
                            for p in children_named(info, "parameter")]}
    parsed["info_blocks"] = []
    for block in infos[1:]:
        parsed["info_blocks"].append({"language": value(block, "language"),
            "event": value(block, "event"), "headline": value(block, "headline"),
            "description": value(block, "description"), "instruction": value(block, "instruction"),
            "severity": value(block, "severity"), "urgency": value(block, "urgency"),
            "certainty": value(block, "certainty"), "expires": value(block, "expires")})
    return parsed


class _SachetHTMLFeedParser(HTMLParser):
    """Parse SACHET's HTML-rendered feed page (not an RSS document)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self._anchor: dict | None = None
        self._anchor_text: list[str] = []
        self._span_class = ""
        self._span_text: list[str] = []
        self._last_timestamp = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "a":
            href = attrs.get("href", "")
            if "FetchXMLFile" in href:
                self._anchor = {"link": href}
                self._anchor_text = []
        elif tag.lower() == "span":
            self._span_class = attrs.get("class", "")
            self._span_text = []

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor_text.append(data)
        if self._span_class == "comments":
            self._span_text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "span" and self._span_class:
            if "comments" in self._span_class.split():
                self._last_timestamp = " ".join("".join(self._span_text).split())
            self._span_class = ""
            self._span_text = []
        elif tag.lower() == "a" and self._anchor is not None:
            title = " ".join("".join(self._anchor_text).split())
            row = {**self._anchor, "title": title, "description": title,
                   "pubdate": self._last_timestamp}
            self.items.append(row)
            self._anchor = None
            self._anchor_text = []


def _rss_items(xml_text: str) -> list[dict]:
    # SACHET's public URL currently serves a styled HTML listing with linked
    # FetchXMLFile records, despite its .xml suffix. Keep native RSS support too.
    if re.search(r"<\s*(?:!doctype\s+html|html\b)", xml_text[:1000], re.I):
        parser = _SachetHTMLFeedParser()
        parser.feed(xml_text)
        return [row for row in parser.items if row.get("title") and row.get("link")]
    root = ET.fromstring(xml_text)
    items = []
    for item in (x for x in root.iter() if x.tag.split("}")[-1].lower() == "item"):
        row = {}
        for child in item:
            key = child.tag.split("}")[-1].lower()
            if key in {"title", "link", "guid", "description", "pubdate"}:
                row[key] = (child.text or "").strip()
        if row.get("title") or row.get("link"):
            items.append(row)
    return items


def _normalize_cap_url(value: str) -> str:
    # Feed entries may contain relative FetchXMLFile links.
    raw = (value or "").strip()
    if raw and not urlparse(raw).scheme and not raw.startswith("/"):
        # The RSS URL is nested under /rss/, while the CAP endpoint is a
        # sibling under /cap_public_website/ rather than /rss/FetchXMLFile.
        url = urljoin(NDMA_RSS_URL, "/cap_public_website/" + raw.lstrip("./"))
    else:
        url = urljoin(NDMA_RSS_URL, raw)
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"sachet.ndma.gov.in", "www.sachet.ndma.gov.in"}:
        return ""
    if not parsed.path.lower().startswith("/cap_public_website/fetchxmlfile"):
        return ""
    return urlunparse(("https", parsed.netloc, parsed.path, "", parsed.query, ""))


def _safe_ndma_cap_url(value: str) -> bool:
    return bool(_normalize_cap_url(value))


def _sachet_polygon_url(cap: dict) -> str:
    """Return only the allow-listed SACHET polygon endpoint from CAP parameters."""
    for parameter in cap.get("parameter", []) or []:
        if str(parameter.get("value_name", "")).strip().casefold() != "polygon url":
            continue
        raw = str(parameter.get("value", "")).strip()
        parsed = urlparse(raw)
        if (parsed.scheme == "https" and parsed.hostname in {"sachet.ndma.gov.in", "www.sachet.ndma.gov.in"}
                and parsed.path.lower().startswith("/cap_public_website/fetchpolygonxmlfile")):
            return urlunparse(("https", parsed.netloc, parsed.path, "", parsed.query, ""))
    return ""


def _point_in_ring(point_lon: float, point_lat: float, ring: list[tuple[float, float]]) -> bool:
    """Ray-casting test. Ring entries are (latitude, longitude) per CAP 1.2."""
    inside = False
    if len(ring) < 3:
        return False
    j = len(ring) - 1
    for i, (lat_i, lon_i) in enumerate(ring):
        lat_j, lon_j = ring[j]
        if ((lon_i > point_lon) != (lon_j > point_lon)):
            cross_lat = (lat_j - lat_i) * (point_lon - lon_i) / (lon_j - lon_i) + lat_i
            if point_lat < cross_lat:
                inside = not inside
        j = i
    return inside


def _cap_polygon_texts(content: bytes) -> list[str]:
    """Extract CAP polygon coordinate strings without guessing other geometry axes."""
    root = ET.fromstring(content)
    return [node.text.strip() for node in root.iter()
            if node.tag.split("}")[-1].casefold() == "polygon" and node.text and node.text.strip()]


def _polygon_text_matches_kolkata(polygon_texts: list[str]) -> bool:
    for polygon_text in polygon_texts:
        ring = []
        for pair in polygon_text.replace(";", " ").split():
            bits = pair.split(",")
            if len(bits) != 2:
                continue
            try:
                lat, lon = float(bits[0]), float(bits[1])
            except ValueError:
                continue
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                ring.append((lat, lon))
        if _point_in_ring(KOLKATA["longitude"], KOLKATA["latitude"], ring):
            return True
    return False


def _fetch_sachet_polygon_match(cap: dict) -> tuple[bool, str]:
    """Fetch/cached CAP polygon data; failures remain non-matches, never fabricated."""
    url = _sachet_polygon_url(cap)
    if not url:
        return False, "not_provided"
    cache_key = "ndma-sachet-polygon:" + str(uuid.uuid5(uuid.NAMESPACE_URL, url))
    cached = get_http_cache(cache_key)
    body = cached.get("body") if cached else None
    if body is None:
        try:
            response = httpx.get(url, timeout=12, follow_redirects=True, max_redirects=4,
                                 headers={"User-Agent": "GhostSignal/2.8 (NDMA CAP consumer)",
                                          "Accept": "application/xml,text/xml"})
            response.raise_for_status()
            final = urlparse(str(response.url)) if getattr(response, "url", None) else urlparse(url)
            if final.scheme != "https" or final.hostname not in {"sachet.ndma.gov.in", "www.sachet.ndma.gov.in"}:
                return False, "rejected_redirect"
            if not response.content or len(response.content) > 1_000_000:
                return False, "invalid_size"
            body = response.text
            set_http_cache(cache_key, body, response.headers.get("ETag"), response.headers.get("Last-Modified"))
        except (httpx.HTTPError, ValueError, TypeError):
            return False, "fetch_failed"
    try:
        matched = _polygon_text_matches_kolkata(body.encode("utf-8"))
        return matched, "matched" if matched else "no_intersection"
    except ET.ParseError:
        return False, "unrecognized_geometry"


def _fetch_cap(item: dict) -> dict | None:
    link = _normalize_cap_url(item.get("link", ""))
    if not link:
        return None
    try:
        # Some SACHET endpoints redirect the CAP download; follow redirects but
        # validate the final host before parsing the response body.
        response = httpx.get(link, timeout=15, follow_redirects=True, max_redirects=5,
                             headers={"User-Agent": "GhostSignal/2.8 (NDMA CAP consumer)",
                                      "Accept": "application/xml,text/xml,*/*"})
        response.raise_for_status()
        final = urlparse(str(response.url)) if getattr(response, "url", None) else urlparse(link)
        if final.hostname not in {"sachet.ndma.gov.in", "www.sachet.ndma.gov.in"}:
            return None
        content = response.content
        if not content or b"<" not in content[:512]:
            return None
        return _parse_cap_xml(content)
    except (httpx.HTTPError, ET.ParseError, ValueError, TypeError):
        return None


def ingest_ndma_alerts(max_items: int = 30) -> dict:
    started = _now().isoformat()
    cache = get_http_cache("ndma-sachet-india-cap-rss")
    headers = {"User-Agent": "GhostSignal/2.7 (NDMA CAP RSS consumer)"}
    if cache and cache.get("etag"):
        headers["If-None-Match"] = cache["etag"]
    if cache and cache.get("last_modified"):
        headers["If-Modified-Since"] = cache["last_modified"]
    response = httpx.get(NDMA_RSS_URL, timeout=20, follow_redirects=False, headers=headers)
    if response.status_code == 304 and cache:
        rss_body = cache["body"]
        cache_status = "not_modified_304"
    else:
        response.raise_for_status()
        rss_body = response.text
        set_http_cache("ndma-sachet-india-cap-rss", rss_body,
                       response.headers.get("ETag"), response.headers.get("Last-Modified"))
        cache_status = "updated_200"
    items = _rss_items(rss_body)[:max(1, min(max_items, 100))]
    caps: dict[int, dict | None] = {}
    # Fetch every retained listing item, not only title-matched alerts. The CAP
    # area may be the only place where a district/locality is identified.
    fetch_indices = [i for i, item in enumerate(items) if _normalize_cap_url(item.get("link", ""))]
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_cap, items[idx]): idx for idx in fetch_indices}
        for future in as_completed(futures):
            try:
                caps[futures[future]] = future.result()
            except Exception:
                caps[futures[future]] = None
    # Fetch optional polygon resources concurrently and only for alerts that
    # did not already match a Kolkata/West Bengal place name.
    polygon_results: dict[int, tuple[bool, str]] = {}
    polygon_indices = [i for i in fetch_indices if caps.get(i) and _sachet_polygon_url(caps[i])
                       and not _local_match(" ".join([
                           caps[i].get("headline") or items[i].get("title", ""),
                           caps[i].get("description") or items[i].get("description", ""),
                           "; ".join(caps[i].get("areas", []))]))]
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_sachet_polygon_match, caps[i]): i for i in polygon_indices}
        for future in as_completed(futures):
            try:
                polygon_results[futures[future]] = future.result()
            except Exception:
                polygon_results[futures[future]] = (False, "fetch_failed")
    imported = 0
    local_alerts = 0
    polygon_matches = 0
    for idx, item in enumerate(items):
        cap = caps.get(idx) or {}
        area_text = "; ".join(cap.get("areas", []))
        geocode_text = "; ".join(str(code.get("value", "")) for area in cap.get("area_details", [])
                                  for code in area.get("geocodes", []) if code.get("value"))
        title = cap.get("headline") or item.get("title", "NDMA CAP alert")
        description = cap.get("description") or item.get("description", "")
        event = cap.get("event") or "Disaster alert"
        sent = cap.get("sent") or item.get("pubdate")
        try:
            observed = _parse_dt(sent) if sent and "T" in sent else parsedate_to_datetime(sent).astimezone(timezone.utc) if sent else _now()
        except (ValueError, TypeError, OverflowError):
            observed = _now()
        # Text matching remains the primary path. If no place name matches,
        # use the official CAP Polygon URL when supplied; LGD numeric codes are
        # deliberately not interpreted without a verified district-code table.
        text_local = _local_match(" ".join([title, description, area_text]))
        polygon_local, polygon_status = polygon_results.get(
            idx, (False, "not_provided" if cap and not _sachet_polygon_url(cap) else "not_checked"))
        local = text_local or polygon_local
        polygon_matches += int(polygon_local)
        record = {"guid": item.get("guid") or item.get("link") or str(idx), "title": title,
                  "event": event, "description": description, "areas": cap.get("areas", []),
                  "area_geocodes": [code for area in cap.get("area_details", []) for code in area.get("geocodes", [])],
                  "severity": cap.get("severity"), "urgency": cap.get("urgency"),
                  "certainty": cap.get("certainty"), "sent": observed.isoformat(),
                  "expires": cap.get("expires"), "local_match": local,
                  "local_match_method": "text" if text_local else ("cap_polygon" if polygon_local else None),
                  "polygon_match_status": polygon_status,
                  "cap": cap, "cap_fetch_status": "parsed" if cap else ("failed" if item.get("link") else "no_link"),
                  "cap_xml_url": _normalize_cap_url(item.get("link", "")),
                  "rss_title": item.get("title"), "rss_description": item.get("description"),
                  "rss_pubdate": item.get("pubdate"), "rss_guid": item.get("guid"),
                  "rss_link": item.get("link"), "source_url": NDMA_RSS_URL}
        key = str(record["guid"])
        upsert_record("disaster_ndma_cap", "NDMA SACHET CAP", key, record, observed.isoformat())
        imported += 1
        if local:
            local_alerts += 1
            area = area_text or "Kolkata region (RSS text match)"
            signal = Signal(id=_signal_id("NDMA SACHET CAP", key), entity=area[:120],
                            topic="disaster_" + re.sub(r"[^a-z0-9]+", "_", event.casefold()).strip("_")[:70],
                            value=title[:200], source_name="NDMA SACHET CAP", source_type="official",
                            observed_at=observed, location=area[:200],
                            details=(description or "")[:1000] + f" | CAP severity={cap.get('severity')}; urgency={cap.get('urgency')}; certainty={cap.get('certainty')}",
                            evidence_url=item.get("link") or NDMA_RSS_URL,
                            dependency_group="ndma-sachet-cap-alert-system")
            add_signal(signal)
    result = {"dataset": "ndma_sachet_cap", "provider": "NDMA SACHET CAP feed (HTML listing/RSS compatible)",
              "feed_url": NDMA_RSS_URL, "cache_status": cache_status, "items_seen": len(items), "records_upserted": imported,
              "kolkata_west_bengal_matches": local_alerts,
              "cap_xml_attempted": len(fetch_indices),
              "cap_xml_parsed": sum(1 for i in fetch_indices if caps.get(i)),
              "cap_xml_failed": sum(1 for i in fetch_indices if not caps.get(i)),
              "polygon_matches": polygon_matches,
              "data_note": "Official India-wide SACHET feed listing (currently HTML-rendered, with linked CAP XML records). Only alerts whose listing/CAP text mentions Kolkata or a configured West Bengal place are promoted to local GHOST SIGNAL claim signals. A zero local count does not mean there is no hazard; inspect the official portal.",
              "portal_url": "https://sachet.ndma.gov.in/"}
    record_sync("ndma_sachet_cap", "success", imported, {"local_matches": local_alerts}, started)
    return result
