"""Pure data contracts. Times are integer nanoseconds in one named recording session."""

from __future__ import annotations
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TOPICS = ("/pick/outcome", "/object/location", "/camera", "/joint_states")
MAX_SAMPLE_BYTES = 256 * 1024
MAX_I64 = 2**63 - 1


def integer(name, n, lo=0, hi=MAX_I64):
    if type(n) is not int or not lo <= n <= hi:
        raise ValueError(f"{name} must be an integer in [{lo}, {hi}]")
    return n


def name(value, what="name"):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 256
        or "\x00" in value
    ):
        raise ValueError(f"invalid {what}")
    return value


def session_id(s):
    if not isinstance(s, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", s
    ):
        raise ValueError("session must be a safe identifier, not a path")
    return s


def topic_name(s):
    if not isinstance(s, str) or not re.fullmatch(r"(?:/[A-Za-z_][A-Za-z0-9_]*)+", s):
        raise ValueError("expected a fully qualified ROS-style topic")
    return s


def canonical(value):
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True)
class Config:
    root: Path
    writer: str = "pick_events"
    retriever: str = "evidence"
    consolidator: str = "off"
    store: str = "sqlite"
    mode: str = "always_on"
    segment_size: int = 4
    read_limit: int = 4096  # raw/metadata candidate count per request, not a byte limit
    write_limit: int = 128  # input samples per explicit writer tick
    read_slots: int = 2
    topics: tuple[str, ...] = DEFAULT_TOPICS
    evidence_format: str = "jsonl"
    max_read_bytes: int = 16 * 1024 * 1024

    def __post_init__(self):
        object.__setattr__(self, "root", Path(self.root))
        if self.mode not in ("always_on", "task_only"):
            raise ValueError("unknown mode")
        if self.evidence_format not in ("jsonl", "mcap"):
            raise ValueError("unknown evidence_format")
        for k in ("writer", "retriever", "consolidator", "store"):
            name(getattr(self, k), k)
        if isinstance(self.topics, str) or not self.topics:
            raise ValueError("topics must be a nonempty sequence")
        object.__setattr__(
            self, "topics", tuple(dict.fromkeys(topic_name(t) for t in self.topics))
        )
        for k, maximum in (
            ("segment_size", 4096),
            ("read_limit", 65536),
            ("write_limit", 65536),
            ("read_slots", 32),
            ("max_read_bytes", 256 * 1024 * 1024),
        ):
            integer(k, getattr(self, k), 1, maximum)

    @classmethod
    def from_file(cls, path, *, root=None):
        d = json.loads(Path(path).read_text())
        if not isinstance(d, dict) or d.pop("schema", None) != "robot-memory.config.v1":
            raise ValueError(
                "expected runnable config robot-memory.config.v1; design-page exports are not executable"
            )
        if root is not None:
            d["root"] = root
        return cls(**d)


@dataclass(frozen=True)
class SensorSample:
    session: str
    seq: int
    t_ns: int  # observation/log time in the session clock, NOT a wall deadline
    topic: str
    payload: dict
    header_ns: int | None = None

    def __post_init__(self):
        session_id(self.session)
        integer("seq", self.seq)
        integer("t_ns", self.t_ns)
        if self.header_ns is not None:
            integer("header_ns", self.header_ns)
        topic_name(self.topic)
        if (
            not isinstance(self.payload, dict)
            or len(canonical(self.payload)) > MAX_SAMPLE_BYTES
        ):
            raise ValueError("expected bounded JSON object payload")

    @property
    def id(self):
        return f"{self.session}:{self.seq}"


@dataclass(frozen=True)
class Query:
    session: str
    entity: str
    predicate: str
    as_of_ns: int
    through_seq: int
    deadline_ms: float = 100
    task: str | None = None
    as_of_version: int | None = (
        None  # pins the metadata snapshot when replaying tied commits
    )

    as_of_seal: int | None = None  # session-scoped sealed-segment generation

    def __post_init__(self):
        session_id(self.session)
        name(self.entity, "entity")
        name(self.predicate, "predicate")
        integer("as_of_ns", self.as_of_ns)
        integer("through_seq", self.through_seq)
        if self.as_of_version is not None:
            integer("as_of_version", self.as_of_version)
        if self.as_of_seal is not None:
            integer("as_of_seal", self.as_of_seal)
        if (
            isinstance(self.deadline_ms, bool)
            or not isinstance(self.deadline_ms, (int, float))
            or not math.isfinite(self.deadline_ms)
            or not 0 <= self.deadline_ms <= 60_000
        ):
            raise ValueError(
                "deadline_ms must be a finite duration between 0 and 60000"
            )
        if self.task is not None:
            name(self.task, "task")


@dataclass(frozen=True)
class Proposal:
    session: str
    entity: str
    predicate: str
    value: object
    observed_ns: int
    source: str
    evidence: tuple[str, ...]

    def __post_init__(self):
        session_id(self.session)
        name(self.entity, "entity")
        name(self.predicate, "predicate")
        name(self.source, "source")
        integer("observed_ns", self.observed_ns)
        if len(canonical(self.value)) > 16 * 1024:
            raise ValueError("value too large")
        if isinstance(self.evidence, str) or not 1 <= len(self.evidence) <= 256:
            raise ValueError("1..256 evidence IDs required")
        ids = tuple(dict.fromkeys(self.evidence))
        for key in ids:
            if (
                not isinstance(key, str)
                or not key.startswith(self.session + ":")
                or not re.fullmatch(r"0|[1-9][0-9]{0,18}", key.split(":")[-1])
            ):
                raise ValueError("evidence must be scoped to this session")
            integer("evidence seq", int(key.split(":")[-1]))
        object.__setattr__(self, "evidence", ids)


@dataclass(frozen=True)
class WriteRequest:
    """Explicit kind from a registered, operator-trusted writer; bare Proposal means event."""

    kind: str
    proposal: Proposal
    valid_until_ns: int | None = None

    def __post_init__(self):
        if self.kind not in ("event", "fact", "proposal"):
            raise ValueError("invalid writer record kind")
        if not isinstance(self.proposal, Proposal):
            raise TypeError("expected a Proposal")
        if self.valid_until_ns is not None:
            integer("valid_until_ns", self.valid_until_ns)
            if self.kind != "fact" or self.valid_until_ns <= self.proposal.observed_ns:
                raise ValueError("invalid fact expiry")


@dataclass(frozen=True)
class Record:
    id: str
    kind: str  # event | fact | proposal | summary
    proposal: Proposal
    committed_ns: int
    committed_seq: int
    version: int
    valid_until_ns: int | None = None


@dataclass(frozen=True)
class Answer:
    status: str
    value: object = None
    evidence: tuple[str, ...] = ()
    origin: str = "none"
    detail: str = ""
    version: int | None = None
    seal_version: int | None = None


@dataclass(frozen=True)
class Window:
    status: str  # complete | partial | pending | unavailable
    samples: tuple[SensorSample, ...] = ()
    detail: str = ""
    bytes_read: int = 0
