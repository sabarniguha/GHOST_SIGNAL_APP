from datetime import datetime, timezone
import pytest
from app.advanced import classify_severity, parse_rss_feed, validate_public_http_url


def test_severity_rules():
    assert classify_severity({"confidence": .8, "contradictions_detected": True, "status": "conflicting_evidence"})["severity"] == "critical"
    assert classify_severity({"confidence": .2, "contradictions_detected": False, "status": "insufficient_evidence"})["severity"] == "medium"
    assert classify_severity({"confidence": .8, "contradictions_detected": False, "status": "supported"})["severity"] == "low"


def test_reject_local_and_non_http_urls():
    with pytest.raises(ValueError):
        validate_public_http_url("http://127.0.0.1/admin")
    with pytest.raises(ValueError):
        validate_public_http_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        validate_public_http_url("http://localhost/feed")


def test_rss_parsing():
    xml = '''<?xml version="1.0"?><rss version="2.0"><channel><title>Demo</title><item><title>Fog warning</title><link>https://example.com/fog</link><description>Low visibility expected</description><pubDate>Sat, 20 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'''
    items = parse_rss_feed(xml, entity="Kolkata", topic="weather", source_name="Demo Feed", source_type="official")
    assert len(items) == 1
    assert items[0]["value"] == "Fog warning"
    assert items[0]["evidence_url"] == "https://example.com/fog"
    assert items[0]["source_type"] == "official"


def test_atom_feed_parsing():
    xml = '''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Bridge reopened</title><link href="https://example.org/bridge"/><updated>2026-12-20T09:00:00Z</updated><summary>Traffic restored</summary></entry></feed>'''
    items = parse_rss_feed(xml, entity="City", topic="traffic", source_name="City feed", source_type="official")
    assert items[0]["value"] == "Bridge reopened"
    assert items[0]["details"] == "Traffic restored"
    assert items[0]["evidence_url"] == "https://example.org/bridge"
