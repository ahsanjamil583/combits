import hashlib
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, ValidationInfo, field_validator, model_validator

Domain = Literal['reading', 'shelter', 'food', 'transport', 'medical', 'budget', 'shifts']
Operator = Literal[
    'min', 'max', 'eq', 'neq', 'allowed', 'forbidden', 'requires', 'window',
    'separate', 'sum_max', 'sum_min', 'dependency', 'prefer_max', 'prefer_min',
    'prefer_source', 'unresolved',
]
PUNCTUATION = str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"', '–': '-', '—': '-'})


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
    _grounded: bool = PrivateAttr(default=True)

    @field_validator('property', mode='before')
    @classmethod
    def normalize_property(cls, value):
        if isinstance(value, str):
            return re.sub(r'[^a-z0-9]+', '_', value.casefold()).strip('_')
        return value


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

    @field_validator('operator', mode='before')
    @classmethod
    def normalize_operator(cls, value):
        key = str(value).casefold().replace('-', '_').replace(' ', '_')
        if key in {'min', 'max', 'eq', 'neq', 'allowed', 'forbidden', 'requires', 'window', 'separate',
                   'sum_max', 'sum_min', 'dependency', 'prefer_max', 'prefer_min', 'prefer_source', 'unresolved'}:
            return key
        return {'minimum': 'min', 'maximum': 'max', 'not_equal': 'neq', 'equals': 'eq',
                'allow': 'allowed', 'forbid': 'forbidden', 'required': 'requires', 'separation': 'separate',
                'time_window': 'window', 'prefer_higher': 'prefer_max', 'prefer_lower': 'prefer_min'}.get(key, 'unresolved')

    @model_validator(mode='before')
    @classmethod
    def split_target_property(cls, value):
        if isinstance(value, dict) and isinstance(value.get('property'), str) and '/' in value['property']:
            target, field = value['property'].split('/', 1)
            if not value.get('target') or value['target'] == target:
                return value | {'target': target, 'property': field}
        return value


class Proposal(StrictModel):
    area: Domain
    action: str
    record: dict[str, JsonValue]
    evidence: str = Field(min_length=1)
    _grounded: bool = PrivateAttr(default=True)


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

    @field_validator('authority', mode='before')
    @classmethod
    def normalize_authority(cls, value):
        key = value.casefold() if isinstance(value, str) else ''
        if key in {'unknown', 'reporter', 'operator', 'authority', 'owner'}:
            return key
        return {'supplier': 'owner', 'donor': 'owner', 'coordinator': 'authority', 'official': 'authority'}.get(key, 'unknown')


def message_spans(messages: list[Message], raw: str) -> list[str]:
    offsets = []
    offset = 0
    for message in messages:
        located = locate_quote(message.anchor, raw, offset)
        sender = locate_quote(message.sender, raw, offset) if message.sender else None
        if sender and (located is None or 0 <= located[0] - sender[0] <= 350):
            beginning = raw.rfind('\n', offset, sender[0]) + 1
            if beginning >= offset and not raw[beginning:sender[0]].strip(' \r\t>-#0123456789.):'):
                previous_end = max(beginning - 1, offset)
                previous_start = raw.rfind('\n', offset, previous_end) + 1
                heading = raw[previous_start:previous_end].strip()
                if previous_start >= offset and heading.isdecimal():
                    beginning = previous_start
                located = (beginning, sender[1])
        if located is None:
            raise ValueError('Message anchors must quote the file in chronological file order.')
        start, offset = located
        offsets.append(start)
    offsets[0] = 0
    return [raw[start:end] for start, end in zip(offsets, offsets[1:] + [len(raw)])]


def fingerprint(raw: str) -> str:
    return hashlib.sha256(raw.replace('\r\n', '\n').strip().encode('utf-8')).hexdigest()


def locate_quote(quote: str, raw: str, offset: int = 0) -> tuple[int, int] | None:
    exact = raw.find(quote, offset)
    if exact >= 0:
        return exact, exact + len(quote)
    quote = quote.translate(PUNCTUATION).strip()
    if len(quote) > 2 and quote[0] == quote[-1] and quote[0] in {'"', "'"}:
        quote = quote[1:-1].strip()
    parts = quote.split()
    if not parts:
        return None
    pattern = re.compile(r'\s+'.join(map(re.escape, parts)), re.IGNORECASE)
    match = pattern.search(raw.translate(PUNCTUATION), offset)
    if not match and re.search(r'\.\.\.|…', quote):
        segments = [segment.split() for segment in re.split(r'\.\.\.|…', quote.translate(PUNCTUATION))]
        if len(segments) > 1 and all(segments):
            excerpt = r'[\s\S]{0,180}?'.join(r'\s+'.join(map(re.escape, segment)) for segment in segments)
            match = re.compile(excerpt, re.IGNORECASE).search(raw.translate(PUNCTUATION), offset)
    return match.span() if match else None


class Extraction(StrictModel):
    language: Literal['english', 'roman_urdu', 'mixed', 'other', 'unclear']
    messages: list[Message] = Field(min_length=1)

    @model_validator(mode='after')
    def ground_claims(self, info: ValidationInfo):
        if info.context and 'raw' in info.context:
            for raw, message in zip(message_spans(self.messages, info.context['raw']), self.messages):
                for claim in (*message.facts, *message.constraints, *message.proposals):
                    quote = locate_quote(claim.evidence, raw)
                    if quote is None:
                        claim._grounded = False
                    else:
                        claim.evidence = raw[quote[0]:quote[1]]
        return self
