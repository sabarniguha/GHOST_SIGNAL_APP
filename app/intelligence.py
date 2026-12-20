import hashlib, math
from collections import defaultdict
from datetime import datetime,timezone
import networkx as nx
from app.store import feedback_counts
SOURCE_PRIORS={"official":.90,"sensor":.82,"model":.68,"community":.58,"user":.45}
HALF_LIFE_HOURS={"train_status":1.0,"visibility":.5,"weather":2.0,"general":6.0}
def normalize(v): return " ".join(v.casefold().strip().split())
def fingerprint(s):
    raw="|".join([normalize(s.entity),normalize(s.topic),normalize(s.value),normalize(s.location or ""),normalize(s.details or "")])
    return hashlib.sha256(raw.encode()).hexdigest()
def freshness_score(s,now=None):
    now=now or datetime.now(timezone.utc); age=max(0,(now-s.observed_at).total_seconds()/3600)
    topic=normalize(s.topic)
    half_life=HALF_LIFE_HOURS.get(topic, 2.0 if topic.startswith("weather_") else 6.0)
    return .5**(age/half_life)
def reliability_posterior(name,kind,feedback=None):
    prior=SOURCE_PRIORS[kind]; a,b=prior*4,(1-prior)*4
    for row in (feedback if feedback is not None else feedback_counts()):
        if row["source_name"].casefold()==name.casefold() and row["source_type"]==kind:
            a+=float(row["successes"] or 0); b+=float(row["failures"] or 0)
    return a/(a+b)
def build_evidence_graph(signals):
    g=nx.MultiDiGraph()
    for s in signals:
        sid=f"signal:{s.id}"; src=f"source:{normalize(s.source_name)}"; claim=f"claim:{normalize(s.value)}"
        g.add_node(sid,kind="signal"); g.add_node(src,kind="source",name=s.source_name); g.add_node(claim,kind="claim",value=s.value)
        g.add_edge(src,sid,relation="reported"); g.add_edge(sid,claim,relation="supports")
        if s.dependency_group:
            dep=f"dependency:{normalize(s.dependency_group)}"; g.add_node(dep,kind="dependency",name=s.dependency_group); g.add_edge(src,dep,relation="depends_on")
        if s.evidence_url:
            url=f"url:{normalize(s.evidence_url)}"; g.add_node(url,kind="url",value=s.evidence_url); g.add_edge(src,url,relation="references")
    return g
def analyze_signals(signals,now=None):
    now=now or datetime.now(timezone.utc)
    if not signals:
        return {"status":"insufficient_evidence","confidence":0.0,"recommendation":"Abstain: no evidence is available.","total_reports":0,"unique_evidence":0,"duplicates_excluded":0,"claims":[],"contradictions_detected":False,"evidence":[],"graph":{"nodes":[],"edges":[]}}
    unique=[]; seen=set()
    for s in signals:
        k=fingerprint(s)
        if k not in seen: seen.add(k); unique.append(s)
    g=build_evidence_graph(unique); groups=defaultdict(list)
    for s in unique: groups[normalize(s.value)].append(s)
    cluster=lambda s: normalize(s.dependency_group or s.evidence_url or s.source_name)
    rows=[]; total=0.0
    for members in groups.values():
        weights={}
        for s in members:
            c=cluster(s); w=reliability_posterior(s.source_name,s.source_type.value)*freshness_score(s,now)
            weights[c]=max(weights.get(c,0),w)
        w=sum(weights.values()); total+=w
        rows.append({"claim":members[0].value,"reports":len(members),"independent_clusters":len(weights),"weight":round(w,4),"sources":sorted({s.source_name for s in members})})
    rows.sort(key=lambda r:r["weight"],reverse=True)
    conflict=len(groups)>1; consensus=rows[0]["weight"]/total if total else 0
    confidence=max(0,min(1,consensus*(1-math.exp(-total))))
    independent=len({cluster(s) for s in unique})
    if len(unique)<2 or independent<2 or total<.45 or confidence<.55:
        status="insufficient_evidence"; rec="Abstain: the available evidence is not strong enough for a reliable conclusion."
    elif conflict:
        status="conflicting_evidence"; rec=f"Conflicting claims detected. The strongest supported claim is '{rows[0]['claim']}', but verification is recommended."
    else: status="supported"; rec=f"Evidence currently supports: '{rows[0]['claim']}'."
    evidence=[{"id":s.id,"value":s.value,"source_name":s.source_name,"source_type":s.source_type.value,"freshness":round(freshness_score(s,now),4),"reliability":round(reliability_posterior(s.source_name,s.source_type.value),4),"dependency_cluster":cluster(s),"observed_at":s.observed_at.isoformat()} for s in unique]
    return {"status":status,"confidence":round(confidence,4),"recommendation":rec,"total_reports":len(signals),"unique_evidence":len(unique),"duplicates_excluded":len(signals)-len(unique),"independent_sources":independent,"claims":rows,"contradictions_detected":conflict,"evidence":evidence,"graph":{"nodes":[{"id":n,"kind":d.get("kind")} for n,d in g.nodes(data=True)],"edges":[{"source":u,"target":v,"relation":d.get("relation")} for u,v,d in g.edges(data=True)]},"scoring_note":"Confidence is an explainable engineering score, not a calibrated probability. Reliability uses a Beta-posterior mean updated by explicit feedback."}
