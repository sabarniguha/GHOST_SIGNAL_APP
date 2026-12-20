from datetime import datetime, timezone
import io
import zipfile


def test_external_dataset_records_are_idempotent(tmp_path, monkeypatch):
    from app import store
    from app.external_store import upsert_record, list_records, counts
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "external.db"))
    upsert_record("weather_live", "Open-Meteo", "2026-12-20T10:00:00:00:temperature", {"value": 25})
    upsert_record("weather_live", "Open-Meteo", "2026-12-20T10:00:00:00:temperature", {"value": 26})
    records = list_records("weather_live")
    assert len(records) == 1
    assert records[0]["payload"]["value"] == 26
    assert counts()["categories"]["weather_live"]["records"] == 1


def test_weather_live_connector_normalizes_real_provider_payload(tmp_path, monkeypatch):
    from app import store
    import app.data_sources as ds
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "weather.db"))

    class Response:
        def raise_for_status(self):
            return None
        def json(self):
            return {
                "current": {"time": "2026-12-20T12:00", "temperature_2m": 26.5, "wind_speed_10m": 8.0},
                "current_units": {"temperature_2m": "°C", "wind_speed_10m": "km/h"},
                "hourly": {"time": ["2026-12-20T13:00", "2026-12-20T14:00"],
                           "temperature_2m": [27.0, 27.5]},
                "hourly_units": {"temperature_2m": "°C"}
            }
    monkeypatch.setattr(ds.httpx, "get", lambda *args, **kwargs: Response())
    result = ds.ingest_weather_live()
    assert result["records_upserted"] == 4
    signals = store.list_signals(entity="Kolkata")
    assert len(signals) == 4
    assert {s.source_type.value for s in signals} == {"model"}
    assert all(s.dependency_group == "open-meteo-kolkata-weather" for s in signals)


def test_rss_and_cap_xml_parsers():
    from app.data_sources import _rss_items, _parse_cap_xml, _local_match
    rss = """<rss><channel><item><title>Heavy rain warning for Kolkata</title><link>https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=1</link><guid>1</guid></item></channel></rss>"""
    items = _rss_items(rss)
    assert len(items) == 1
    assert _local_match(items[0]["title"])
    cap = b"""<alert xmlns=\"urn:oasis:names:tc:emergency:cap:1.2\"><identifier>abc</identifier><sender>NDMA</sender><sent>2026-12-20T10:00:00+00:00</sent><info><event>Flood</event><headline>Flood watch</headline><severity>Severe</severity><area><areaDesc>Kolkata, Howrah</areaDesc></area></info></alert>"""
    parsed = _parse_cap_xml(cap)
    assert parsed["event"] == "Flood"
    assert parsed["severity"] == "Severe"
    assert parsed["areas"] == ["Kolkata, Howrah"]


def test_sachet_html_listing_parser_extracts_linked_cap_alerts():
    from app.data_sources import _rss_items, _parse_cap_xml
    html = """<!doctype html><html><body><span class="comments">Sun, 20 Dec 2026 10:16:49 GMT</span>
    <dd><a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=1797754677577011">Avalanche with medium danger level over Baramulla.</a></dd>
    </body></html>"""
    items = _rss_items(html)
    assert len(items) == 1
    assert items[0]["link"].endswith("identifier=1797754677577011")
    assert "Avalanche" in items[0]["title"]
    assert items[0]["pubdate"] == "Sun, 20 Dec 2026 10:16:49 GMT"
    cap = b"""<cap:alert xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2"><cap:identifier>IN-1</cap:identifier><cap:info><cap:event>Avalanche</cap:event><cap:category>Met</cap:category><cap:severity>Moderate</cap:severity><cap:area><cap:areaDesc>Baramulla</cap:areaDesc></cap:area></cap:info></cap:alert>"""
    parsed = _parse_cap_xml(cap)
    assert parsed["areas"] == ["Baramulla"]
    assert parsed["category"] == "Met"


def test_gtfs_csv_reader_from_zip():
    from app.data_sources import _zip_text_file
    buff = io.BytesIO()
    with zipfile.ZipFile(buff, "w") as archive:
        archive.writestr("feed/gtfs/routes.txt", "route_id,route_short_name,route_long_name\nR1,1,Howrah to Sealdah\n")
    buff.seek(0)
    with zipfile.ZipFile(buff) as archive:
        rows = _zip_text_file(archive, "routes.txt")
    assert rows[0]["route_id"] == "R1"
    assert rows[0]["route_long_name"] == "Howrah to Sealdah"


def test_dataset_status_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import store
    from app.main import app
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "api-datasets.db"))
    with TestClient(app) as client:
        status = client.get("/datasets/status")
        assert status.status_code == 200
        assert status.json()["location"] == "Kolkata, West Bengal, India"
        assert client.get("/datasets/records?limit=0").status_code == 400
        assert client.get("/datasets/kolkata/summary").status_code == 200
        impact = client.get("/datasets/kolkata/impact-context")
        assert impact.status_code == 200
        assert "interpretation" in impact.json()


def test_ndma_etag_cache_storage(tmp_path, monkeypatch):
    from app import store
    from app.external_store import set_http_cache, get_http_cache
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "cache.db"))
    set_http_cache("ndma-sachet-india-cap-rss", "<rss/>", '"abc"', "Sun, 20 Dec 2026 10:00:00 GMT")
    cached = get_http_cache("ndma-sachet-india-cap-rss")
    assert cached["body"] == "<rss/>"
    assert cached["etag"] == '"abc"'


def test_open_meteo_naive_local_timestamp_uses_kolkata_timezone():
    from app.data_sources import _parse_dt
    parsed = _parse_dt("2026-12-20T12:00")
    assert parsed.hour == 6 and parsed.minute == 30  # 12:00 IST converted to UTC


def test_cap_parser_keeps_area_geocodes_and_extended_fields():
    from app.data_sources import _parse_cap_xml
    xml = b'''<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
      <identifier>cap-42</identifier><sender>NDMA</sender><sent>2026-12-20T10:00:00+00:00</sent>
      <info><event>Flood</event><headline>Flood warning</headline><severity>Severe</severity>
        <urgency>Immediate</urgency><certainty>Likely</certainty><expires>2026-12-21T10:00:00+00:00</expires>
        <instruction>Move to safe areas</instruction><area><areaDesc>Howrah</areaDesc>
          <geocode><valueName>DistrictCode</valueName><value>WB-HWH</value></geocode>
          <polygon>22.5,88.2 22.6,88.3</polygon></area></info></alert>'''
    parsed = _parse_cap_xml(xml)
    assert parsed["event"] == "Flood"
    assert parsed["urgency"] == "Immediate"
    assert parsed["certainty"] == "Likely"
    assert parsed["expires"].startswith("2026-12-21")
    assert parsed["area_details"][0]["geocodes"] == [{"value_name": "DistrictCode", "value": "WB-HWH"}]


def test_cap_url_normalizes_relative_sachet_fetch_url():
    from app.data_sources import _normalize_cap_url
    assert _normalize_cap_url("FetchXMLFile?identifier=123").endswith("/FetchXMLFile?identifier=123")
    assert _normalize_cap_url("https://example.com/FetchXMLFile?identifier=123") == ""


def test_sachet_polygon_matching_uses_cap_lat_lon_order():
    from app.data_sources import _polygon_text_matches_kolkata, _point_in_ring, _sachet_polygon_url
    from app.data_sources import KOLKATA
    assert _polygon_text_matches_kolkata(["22.4,88.2 22.8,88.2 22.8,88.6 22.4,88.6 22.4,88.2"])
    assert not _polygon_text_matches_kolkata(["23.0,88.2 23.2,88.2 23.2,88.6 23.0,88.6"])
    assert _sachet_polygon_url({"parameter": [{"value_name": "Polygon URL",
        "value": "https://sachet.ndma.gov.in/cap_public_website/FetchPolygonXMLFile?identifier=1"}]})
    assert not _sachet_polygon_url({"parameter": [{"value_name": "Polygon URL",
        "value": "https://example.com/FetchPolygonXMLFile?identifier=1"}]})
