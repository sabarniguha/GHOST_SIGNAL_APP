from datetime import datetime,timedelta,timezone
from app.intelligence import analyze_signals,freshness_score,reliability_posterior
from app.models import Signal,SourceType
def make(value,source,kind="community",mins=5,details=None,dep=None,url=None):
    return Signal(entity="Test route",topic="train_status",value=value,source_name=source,source_type=SourceType(kind),observed_at=datetime.now(timezone.utc)-timedelta(minutes=mins),details=details or f"Report says {value}",dependency_group=dep,evidence_url=url)
def test_contradictions_and_graph():
    r=analyze_signals([make("delayed","A"),make("normal","B","official")])
    assert r["contradictions_detected"] and len(r["claims"])==2
    assert r["graph"]["nodes"] and r["graph"]["edges"]
def test_duplicate_exclusion():
    r=analyze_signals([make("delayed","A",details="same"),make("delayed","B",details="same")])
    assert r["duplicates_excluded"]==1 and r["unique_evidence"]==1
def test_freshness():
    assert freshness_score(make("x","A",mins=5))>freshness_score(make("x","B",mins=180))
def test_empty_abstains():
    assert analyze_signals([])["confidence"]==0
def test_dependency_collapse():
    r=analyze_signals([make("delayed","A",dep="wire"),make("delayed","B",dep="wire")])
    assert r["independent_sources"]==1
def test_bayesian_feedback_changes_posterior():
    prior=reliability_posterior("Test source","community",[])
    posterior=reliability_posterior("Test source","community",[{"source_name":"Test source","source_type":"community","successes":8,"failures":0}])
    assert posterior>prior

