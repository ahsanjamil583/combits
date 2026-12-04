import hashlib
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationInfo, model_validator

Domain = Literal['reading', 'shelter', 'food', 'transport', 'medical', 'budget', 'shifts']
Operator = Literal[
    'min', 'max', 'eq', 'neq', 'allowed', 'forbidden', 'requires', 'window',
    'separate', 'sum_max', 'sum_min', 'dependency', 'prefer_max', 'prefer_min',
    'prefer_source', 'unresolved',
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Entity(StrictModel):
    kind: str
    name: str


class Claim(StrictModel):
    area: Domain
    property: str = Field(pattern=r'^[a-z][a-z0-9_]*$')
    entity: str = ''
    value: JsonValue
    unit: str = ''
    scope: dict[str, JsonValue] = Field(default_factory=dict)
    effective: str | None = None
    expires: str | None = None
    evidence: str = Field(min_length=1)


class Fact(Claim):
    kind: Literal['fact', 'estimate', 'unknown'] = 'fact'
    supersedes: bool = False


class Constraint(Claim):
    operator: Operator
    target: str = ''
    match: dict[str, JsonValue] = Field(default_factory=dict)
    when: dict[str, JsonValue] = Field(default_factory=dict)
    group_by: list[str] = Field(default_factory=list)
    hardness: Literal['hard', 'soft'] = 'hard'
    supersedes: bool = False


class Proposal(StrictModel):
    area: Domain
    action: str
    record: dict[str, JsonValue]
    evidence: str = Field(min_length=1)


class Message(StrictModel):
    anchor: str = Field(min_length=1)
    sender: str | None = None
    date: str | None = None
    channel: str | None = None
    authority: Literal['unknown', 'reporter', 'operator', 'authority', 'owner'] = 'unknown'
    entities: list[Entity] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    constraints: list[Constraint] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    irrelevant: str | None = None


def message_spans(messages: list[Message], raw: str) -> list[str]:
    offsets = []
    offset = 0
    for message in messages:
        start = raw.find(message.anchor, offset)
        if start < 0:
            raise ValueError('Message anchors must quote the file in chronological file order.')
        offsets.append(start)
        offset = start + len(message.anchor)
    offsets[0] = 0
    return [raw[start:end] for start, end in zip(offsets, offsets[1:] + [len(raw)])]


def fingerprint(raw: str) -> str:
    return hashlib.sha256(raw.replace('\r\n', '\n').strip().encode('utf-8')).hexdigest()


def compact_whitespace(value: str) -> str:
    return re.sub(r'\s+', ' ', value).strip()


class Extraction(StrictModel):
    language: Literal['english', 'roman_urdu', 'mixed', 'other', 'unclear']
    messages: list[Message] = Field(min_length=1)

    @model_validator(mode='after')
    def ground_claims(self, info: ValidationInfo):
        if info.context and 'raw' in info.context:
            for raw, message in zip(message_spans(self.messages, info.context['raw']), self.messages):
                for claim in (*message.facts, *message.constraints, *message.proposals):
                    if compact_whitespace(claim.evidence) not in compact_whitespace(raw):
                        raise ValueError('Claim evidence must quote its own source message.')
        return self
