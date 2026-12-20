"""Optional DynamoDB persistence backend. Selected with GHOST_SIGNAL_STORAGE=dynamodb."""
import os
from datetime import datetime, timezone
from uuid import uuid4

import boto3
from app.models import Signal


def _resource():
    return boto3.resource("dynamodb", region_name=os.getenv("AWS_REGION", "us-east-1"))


def _signals():
    return _resource().Table(os.getenv("GHOST_SIGNAL_DYNAMODB_TABLE", "GhostSignalSignals"))


def _feedback():
    return _resource().Table(os.getenv("GHOST_SIGNAL_FEEDBACK_TABLE", "GhostSignalFeedback"))

def _reviews():
    return _resource().Table(os.getenv("GHOST_SIGNAL_REVIEWS_TABLE", "GhostSignalReviews"))


def initialize():
    # Tables are provisioned through infra/dynamodb.yaml; avoid implicit AWS mutations.
    return None


def add_signal(signal: Signal) -> Signal:
    _signals().put_item(Item={
        "id": signal.id,
        "entity_topic": f"{signal.entity.casefold()}|{signal.topic.casefold()}",
        "observed_at_id": f"{signal.observed_at.isoformat()}|{signal.id}",
        "payload": signal.model_dump_json(),
    })
    return signal


def list_signals(entity=None, topic=None):
    response = _signals().scan(ProjectionExpression="#p", ExpressionAttributeNames={"#p": "payload"})
    items = response.get("Items", [])
    while response.get("LastEvaluatedKey"):
        response = _signals().scan(ProjectionExpression="#p", ExpressionAttributeNames={"#p": "payload"}, ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    result = [Signal.model_validate_json(row["payload"]) for row in items]
    if entity:
        result = [s for s in result if s.entity.casefold() == entity.casefold()]
    if topic:
        result = [s for s in result if s.topic.casefold() == topic.casefold()]
    return sorted(result, key=lambda s: s.observed_at)


def add_feedback(name, kind, correct, weight=1.0):
    _feedback().put_item(Item={
        "source_key": f"{name.casefold()}|{kind}",
        "feedback_id": str(uuid4()),
        "source_name": name,
        "source_type": kind,
        "correct": bool(correct),
        "weight": float(weight),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })


def feedback_counts():
    response = _feedback().scan()
    items = response.get("Items", [])
    while response.get("LastEvaluatedKey"):
        response = _feedback().scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    totals = {}
    for item in items:
        key = (item["source_name"], item["source_type"])
        row = totals.setdefault(key, {"source_name": key[0], "source_type": key[1], "successes": 0.0, "failures": 0.0})
        row["successes" if item["correct"] else "failures"] += float(item["weight"])
    return list(totals.values())


def clear_signals():
    # Intended for isolated development/test tables only.
    for table, key in ((_signals(), "id"), (_feedback(), "feedback_id")):
        response = table.scan(ProjectionExpression="#k", ExpressionAttributeNames={"#k": key})
        items = response.get("Items", [])
        while response.get("LastEvaluatedKey"):
            response = table.scan(ProjectionExpression="#k", ExpressionAttributeNames={"#k": key}, ExclusiveStartKey=response["LastEvaluatedKey"])
            items.extend(response.get("Items", []))
        with table.batch_writer() as batch:
            for item in items:
                batch.delete_item(Key={key: item[key]})


def add_signal_review(signal_id, reviewer, verdict, notes=None):
    item = {"review_id": str(uuid4()), "signal_id": signal_id, "reviewer": reviewer,
            "verdict": verdict, "notes": notes or "", "created_at": datetime.now(timezone.utc).isoformat()}
    _reviews().put_item(Item=item)
    return list_signal_reviews(signal_id)


def list_signal_reviews(signal_id=None):
    response = _reviews().scan()
    items = response.get("Items", [])
    while response.get("LastEvaluatedKey"):
        response = _reviews().scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    if signal_id:
        items = [item for item in items if item.get("signal_id") == signal_id]
    return sorted(items, key=lambda item: item.get("created_at", ""))
