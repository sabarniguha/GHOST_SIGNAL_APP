"""Decision-assurance utilities: robustness, concentration and evidence decay."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
import math
from app.intelligence import analyze_signals, normalize, freshness_score, HALF_LIFE_HOURS


def build_decision_brief(signals, now=None):
    """Explain how dependent a conclusion is on particular sources/clusters.

    The leave-one-cluster-out checks are sensitivity tests, not causal proofs.
    """
    now = now or datetime.now(timezone.utc)
    analysis = analyze_signals(signals, now=now)
    if not signals:
        return {"analysis": analysis, "robustness": {"level": "no_evidence", "single_cluster_dependency": False,
                "tests": []}, "source_concentration": {"hhi": 0.0, "level": "none", "clusters": 0},
                "verification_priorities": [], "freshness_forecast": []}

    clusters = defaultdict(list)
    for s in signals:
        key = normalize(s.dependency_group or s.evidence_url or s.source_name)
        clusters[key].append(s)
    weights = []
    for key, members in clusters.items():
        weights.append((key, max((freshness_score(s, now) * analysis_source_reliability(s)
                                  for s in members), default=0.0)))
    total = sum(w for _, w in weights)
    shares = [w / total for _, w in weights] if total else []
    hhi = sum(x*x for x in shares)
    concentration = "high" if hhi >= .5 else "moderate" if hhi >= .25 else "low"

    tests = []
    base_status = analysis["status"]
    base_claim = analysis["claims"][0]["claim"] if analysis["claims"] else None
    for cluster, members in sorted(clusters.items(), key=lambda x: x[0]):
        remaining = [s for s in signals if normalize(s.dependency_group or s.evidence_url or s.source_name) != cluster]
        after = analyze_signals(remaining, now=now)
        after_claim = after["claims"][0]["claim"] if after["claims"] else None
        changed = after["status"] != base_status or after_claim != base_claim
        tests.append({"removed_cluster": cluster, "reports_removed": len(members),
                      "status_after_removal": after["status"], "top_claim_after_removal": after_claim,
                      "conclusion_sensitive": changed})
    sensitive = any(x["conclusion_sensitive"] for x in tests)
    robustness_level = "fragile" if sensitive or hhi >= .5 else "moderate" if hhi >= .25 else "robust"

    priorities = []
    for claim in analysis["claims"]:
        claim_sources = claim["sources"]
        if len(claim_sources) < 2:
            priorities.append({"claim": claim["claim"], "priority": "high",
                              "reason": "Seek an independent source; current support is concentrated."})
        elif claim["independent_clusters"] < 2:
            priorities.append({"claim": claim["claim"], "priority": "high",
                              "reason": "Reports may share a common origin; verify provenance."})
        elif claim["reports"] < 3:
            priorities.append({"claim": claim["claim"], "priority": "medium",
                              "reason": "Additional independent corroboration would improve confidence."})
    priorities = priorities[:10]

    topic = normalize(signals[0].topic)
    half_life = HALF_LIFE_HOURS.get(topic, 6.0)
    forecast = []
    for hours in (1, 6, 24):
        forecast.append({"hours_from_now": hours,
                         "freshness_if_no_new_reports": round(analysis["evidence"][0]["freshness"] * (0.5 ** (hours / half_life)), 4)})
    return {"analysis": analysis,
            "robustness": {"level": robustness_level, "single_cluster_dependency": sensitive,
                           "tests": tests,
                           "explanation": "A sensitivity check removes one provenance cluster at a time and observes whether the top conclusion/status changes."},
            "source_concentration": {"hhi": round(hhi, 4), "level": concentration, "clusters": len(clusters)},
            "verification_priorities": priorities,
            "freshness_forecast": forecast,
            "limitations": ["Sensitivity checks are not causal proofs.",
                            "Confidence is an engineering score, not a calibrated probability.",
                            "Freshness forecasts assume no new reports and a constant topic half-life."]}


def analysis_source_reliability(signal):
    from app.intelligence import reliability_posterior
    return reliability_posterior(signal.source_name, signal.source_type.value)
