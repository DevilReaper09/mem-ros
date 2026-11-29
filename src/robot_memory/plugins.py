"""Trusted in-process extension points. The retriever receives matching metadata and bounded, session-scoped read-only evidence."""

from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol
from .model import (
    Answer,
    Proposal,
    Query,
    Record,
    SensorSample,
    Window,
    WriteRequest,
    canonical,
    name,
)
from .storage import SQLiteStore

FIELDS = {
    "/pick/outcome": ("outcome", "last_outcome"),
    "/object/location": ("location", "last_location"),
}
TOPIC_FOR = {p: t for t, (_, p) in FIELDS.items()}


class Writer(Protocol):
    def write(self, sample: SensorSample) -> Iterable[Proposal | WriteRequest]: ...


class Retriever(Protocol):
    def retrieve(self, query: Query, snapshot: Snapshot) -> Answer: ...


class Consolidator(Protocol):
    def consolidate(
        self, query: Query, records: tuple[Record, ...]
    ) -> Iterable[Proposal]: ...


@dataclass(frozen=True)
class Snapshot:
    records: tuple[
        Record, ...
    ]  # only for requested entity/predicate and causal cutoffs
    version: int
    seal_version: int
    indexed: bool  # committed writer covered eligible ingress prefix
    truncated: bool  # metadata count cap: don't silently guess
    raw: Callable[[], Window]  # caller's causally visible raw prefix, bounded
    resolve: Callable[[tuple[str, ...]], Window]


class PickWriter:
    def write(self, sample):
        if sample.topic not in FIELDS:
            return ()
        field, predicate = FIELDS[sample.topic]
        entity = sample.payload.get("entity")
        value = sample.payload.get(field)
        if (
            not isinstance(entity, str)
            or not isinstance(value, str)
            or not value
            or len(value) > 256
        ):
            return ()
        try:
            name(entity)
        except ValueError:
            return ()
        return (
            Proposal(
                sample.session,
                entity,
                predicate,
                value,
                sample.t_ns,
                "sensor:" + sample.topic,
                (sample.id,),
            ),
        )


class NoWriter:
    def write(self, sample):
        return ()


def answer_records(q, records, origin):
    if not records:
        return Answer("unknown", origin=origin)
    facts = [r for r in records if r.kind in ("fact", "summary")]
    if facts:
        # A source supersedes itself. Independent, still-valid sources can disagree.
        newest = {}
        for r in sorted(
            facts, key=lambda r: (r.proposal.observed_ns, r.version, r.id), reverse=True
        ):
            newest.setdefault(r.proposal.source, r)
        live = [
            r
            for r in newest.values()
            if r.valid_until_ns is None or q.as_of_ns < r.valid_until_ns
        ]
        candidates = live or list(newest.values())
        ids = tuple(dict.fromkeys(k for r in candidates for k in r.proposal.evidence))
        if len(ids) > 256:
            return Answer("unavailable", origin=origin, detail="evidence result limit")
        if not live:
            return Answer("stale", evidence=ids, origin=origin)
        if len({canonical(r.proposal.value) for r in live}) > 1:
            return Answer("conflict", evidence=ids, origin=origin)
        return Answer("ok", live[0].proposal.value, ids, origin)
    # Episodic last_*: event time first, then deterministic ingress sequence for ties.
    p = max(
        (r.proposal for r in records),
        key=lambda p: (
            p.observed_ns,
            max(int(k.rsplit(":", 1)[1]) for k in p.evidence),
        ),
    )
    return Answer("ok", p.value, p.evidence, origin)


class EvidenceRetriever:
    def retrieve(self, q, snap):
        if snap.truncated:
            return Answer("unavailable", detail="metadata candidate limit")
        if q.predicate not in TOPIC_FOR or snap.indexed:
            return answer_records(q, snap.records, "index")
        # Task-only is NOT denied raw data. Both arms use this same decoder on demand.
        window = snap.raw()
        if window.status != "complete":
            return Answer(
                "unavailable", origin="raw", detail=window.detail or window.status
            )
        writer = PickWriter()
        data = []
        for s in window.samples:
            for p in writer.write(s):
                if p.entity == q.entity and p.predicate == q.predicate:
                    data.append(Record(s.id, "event", p, s.t_ns, s.seq, 0))
        return answer_records(q, (*snap.records, *data), "raw")


class IndexOnly:
    def retrieve(self, q, snap):
        if snap.truncated:
            return Answer("unavailable", detail="metadata candidate limit")
        return answer_records(q, snap.records, "index_only")


class NoRetriever:
    def retrieve(self, q, snap):
        return Answer("unknown", origin="disabled")


class NoConsolidator:
    def consolidate(self, q, records):
        return ()


class SlipCount:
    """Derived count within indexed evidence, not a permanent propensity estimate."""

    def consolidate(self, q, records):
        if q.predicate != "last_outcome":
            return ()
        evidence = tuple(
            dict.fromkeys(
                e
                for r in records
                if r.kind == "event" and r.proposal.value == "slip"
                for e in r.proposal.evidence
            )
        )
        if not evidence or len(evidence) > 256:
            return ()
        return (
            Proposal(
                q.session,
                q.entity,
                "known_slip_count",
                len(evidence),
                q.as_of_ns,
                "derived:indexed-slip-count",
                evidence,
            ),
        )


class Registry:
    def __init__(self):
        self._items = {
            "writer": {"pick_events": PickWriter, "off": NoWriter},
            "retriever": {
                "evidence": EvidenceRetriever,
                "index_only": IndexOnly,
                "off": NoRetriever,
            },
            "store": {
                "sqlite": SQLiteStore,
                "volatile": lambda root: SQLiteStore(root, volatile=True),
            },
            "consolidator": {"off": NoConsolidator, "slip_count": SlipCount},
        }

    def register(self, kind, name_, factory):
        if kind not in self._items:
            raise ValueError("unknown plugin kind")
        name(name_)
        if name_ in self._items[kind]:
            raise ValueError("duplicate plugin name")
        if not callable(factory):
            raise TypeError("plugin factory must be callable")
        self._items[kind][name_] = factory
        return self

    def build(self, kind, key, *args):
        if key not in self._items[kind]:
            raise ValueError(f"unregistered {kind}: {key!r}")
        return self._items[kind][key](*args)
