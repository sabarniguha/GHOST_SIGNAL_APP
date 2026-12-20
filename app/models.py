from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4
from pydantic import BaseModel, Field, field_validator

class SourceType(str, Enum):
    official="official"; sensor="sensor"; model="model"; community="community"; user="user"

class SignalCreate(BaseModel):
    entity: str = Field(min_length=2, max_length=120)
    topic: str = Field(min_length=2, max_length=80)
    value: str = Field(min_length=1, max_length=200)
    source_name: str = Field(min_length=1, max_length=120)
    source_type: SourceType
    observed_at: datetime
    location: str | None = None
    details: str | None = None
    evidence_url: str | None = None
    dependency_group: str | None = Field(default=None, max_length=120)
    @field_validator("observed_at")
    @classmethod
    def validate_timestamp(cls, v):
        if v.tzinfo is None or v.utcoffset() is None: raise ValueError("Timestamp must include a timezone")
        return v.astimezone(timezone.utc)

class Signal(SignalCreate):
    id: str = Field(default_factory=lambda: str(uuid4()))
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class AnalyzeRequest(BaseModel):
    entity: str = Field(min_length=2, max_length=120)
    topic: str = Field(min_length=2, max_length=80)
class InvestigateRequest(AnalyzeRequest):
    question: str = "What does the available evidence indicate?"
class ReliabilityFeedback(BaseModel):
    source_name: str = Field(min_length=1, max_length=120)
    source_type: SourceType
    correct: bool
    weight: float = Field(default=1.0, gt=0, le=10)

class RSSIngestRequest(BaseModel):
    feed_url: str
    entity: str = Field(min_length=2, max_length=120)
    topic: str = Field(min_length=2, max_length=80)
    source_name: str = Field(min_length=1, max_length=120)
    source_type: SourceType = SourceType.official
    max_items: int = Field(default=25, ge=1, le=100)

class SourceVerifyRequest(BaseModel):
    url: str

class SignalReviewCreate(BaseModel):
    reviewer: str = Field(min_length=1, max_length=120)
    verdict: str = Field(pattern="^(verified|incorrect|inconclusive)$")
    notes: str | None = Field(default=None, max_length=1000)


class AlertAcknowledgeCreate(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=1000)


class AnalystChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=3000)

class AnalystChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=3000)
    entity: str | None = Field(default=None, max_length=120)
    topic: str | None = Field(default=None, max_length=80)
    history: list[AnalystChatMessage] = Field(default_factory=list, max_length=10)
