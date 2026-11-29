"""Sealed local evidence. JSONL is a fixture format; optional MCAP contains JSON messages, not ROS CDR."""

from __future__ import annotations
import hashlib
import io
import json
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .model import (
    Config,
    MAX_I64,
    SensorSample,
    Window,
    canonical,
    integer,
    session_id,
    topic_name,
)


class EvidenceError(Exception):
    pass


class Limit(EvidenceError):
    pass


@dataclass(frozen=True)
class Segment:
    session: str
    path: Path
    size: int
    sha256: str
    # small catalog metadata only; numeric IDs and time/topic, never sensor values
    rows: tuple

    @property
    def first(self):
        return self.rows[0][0]

    @property
    def last(self):
        return self.rows[-1][0]


class EvidenceLog:
    def __init__(self, cfg: Config):
        self.root = cfg.root / "evidence"
        self.root.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self._segments = {}
        self._active = {}
        self._maxseq = {}
        self._lock = threading.RLock()
        self._closed = False
        if cfg.evidence_format == "mcap":
            try:
                import mcap.writer  # noqa
            except ImportError as e:
                raise RuntimeError(
                    "MCAP backend requires optional package: pip install mcap"
                ) from e
        # Refuse silent continuation after a partial seal. Preserve originals for inspection.
        for p in self.root.glob("*/*"):
            if p.suffix in (".open", ".partial"):
                raise EvidenceError(
                    "unfinished capture found; preserve it and use a new root or recover explicitly"
                )
            if (
                p.suffix in (".jsonl", ".mcap")
                and not p.with_suffix(".meta.json").is_file()
            ):
                raise EvidenceError(
                    "uncatalogued evidence segment found; explicit recovery required"
                )
        for p in sorted(self.root.glob("*/*.meta.json")):
            m = json.loads(p.read_text())
            s = session_id(m["session"])
            if (
                s != p.parent.name
                or m.get("format") not in ("jsonl", "mcap")
                or m.get("v") != 1
            ):
                raise EvidenceError("invalid segment manifest")
            rows = tuple(
                (integer("seq", n), integer("t_ns", t), topic_name(topic))
                for n, t, topic in m["rows"]
            )
            if not rows or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
                raise EvidenceError("invalid manifest prefix")
            expected = f"{rows[0][0]:020d}-{rows[-1][0]:020d}"
            if p.name != expected + ".meta.json" or rows[0][0] <= self._maxseq.get(
                s, -1
            ):
                raise EvidenceError("overlapping or inconsistent segment")
            seg = Segment(
                s,
                p.parent / (expected + "." + m["format"]),
                m["size"],
                m["sha256"],
                rows,
            )
            self._segments.setdefault(s, []).append(seg)
            self._maxseq[s] = seg.last

    def highwater(self, session):
        with self._lock:
            return self._maxseq.get(session, -1)

    def append(self, sample: SensorSample):
        with self._lock:
            if self._closed:
                raise EvidenceError("capture closed")
            if sample.topic not in self.cfg.topics:
                raise ValueError("topic not allowlisted")
            s = sample.session
            if sample.seq <= self._maxseq.get(s, -1):
                raise ValueError("seq must strictly increase within each session")
            p = self.root / s
            a = self._active.get(s)
            if a is None:
                p.mkdir(exist_ok=True)
                tmp = p / f"{sample.seq:020d}.{self.cfg.evidence_format}.open"
                stream = tmp.open("xb")
                a = {
                    "file": stream,
                    "path": tmp,
                    "rows": [],
                    "channels": {},
                    "writer": None,
                }
                self._active[s] = a
                if self.cfg.evidence_format == "mcap":
                    from mcap.writer import Writer, CompressionType

                    a["writer"] = Writer(stream, compression=CompressionType.NONE)
                    a["writer"].start(
                        profile="robot-memory-json", library="robot_memory"
                    )
            raw = canonical(asdict(sample))
            if self.cfg.evidence_format == "jsonl":
                a["file"].write(raw + b"\n")
            else:
                w = a["writer"]
                channels = a["channels"]
                if sample.topic not in channels:
                    channels[sample.topic] = w.register_channel(
                        topic=sample.topic, message_encoding="json", schema_id=0
                    )
                w.add_message(
                    channel_id=channels[sample.topic],
                    log_time=sample.t_ns,
                    publish_time=sample.header_ns
                    if sample.header_ns is not None
                    else sample.t_ns,
                    data=raw,
                    sequence=sample.seq % (1 << 32),
                )
            a["rows"].append((sample.seq, sample.t_ns, sample.topic))
            self._maxseq[s] = sample.seq
            if len(a["rows"]) >= self.cfg.segment_size:
                self._seal(s)
            return sample.id

    def _seal(self, s):
        a = self._active[s]
        rows = tuple(a["rows"])
        if a["writer"] is not None:
            a["writer"].finish()
        f = a["file"]
        f.flush()
        os.fsync(f.fileno())
        f.close()
        stem = f"{rows[0][0]:020d}-{rows[-1][0]:020d}"
        target = a["path"].parent / (stem + "." + self.cfg.evidence_format)
        os.replace(a["path"], target)
        with target.open("rb") as handle:
            h = hashlib.sha256()
            for block in iter(lambda: handle.read(262144), b""):
                h.update(block)
        seg = Segment(s, target, target.stat().st_size, h.hexdigest(), rows)
        m = dict(
            v=1,
            format=self.cfg.evidence_format,
            session=s,
            size=seg.size,
            sha256=seg.sha256,
            rows=rows,
        )
        meta = target.with_suffix(".meta.json")
        tmp = meta.with_suffix(".partial")
        with tmp.open("xb") as out:
            out.write(canonical(m))
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, meta)
        self._segments.setdefault(s, []).append(seg)
        del self._active[s]
        return seg

    def flush(self):
        with self._lock:
            for s in list(self._active):
                self._seal(s)

    def close(self):
        with self._lock:
            self.flush()
            self._closed = True

    def view(self, session, seal=None):
        with self._lock:
            segs = tuple(self._segments.get(session, ()))
            active = tuple(self._active.get(session, {}).get("rows", ()))
            if seal is None:
                return segs, active
            if seal > len(segs):
                raise ValueError("raw snapshot does not exist yet")
            return segs[:seal], tuple(
                row for s in segs[seal:] for row in s.rows
            ) + active

    @staticmethod
    def decode(seg, remaining):
        if seg.size > remaining:
            raise Limit("byte budget exhausted before full segment validation")
        try:
            with seg.path.open("rb") as f:
                blob = f.read(seg.size + 1)
        except OSError as e:
            raise EvidenceError(
                f"sealed evidence missing or unreadable ({e.__class__.__name__})"
            ) from e
        if len(blob) != seg.size or hashlib.sha256(blob).hexdigest() != seg.sha256:
            raise EvidenceError("segment digest mismatch")
        try:
            if seg.path.suffix == ".jsonl":
                payloads = blob.splitlines()
            else:
                from mcap.reader import make_reader

                payloads = (
                    msg.data
                    for _, _, msg in make_reader(io.BytesIO(blob)).iter_messages(
                        log_time_order=False
                    )
                )
            out = tuple(SensorSample(**json.loads(raw)) for raw in payloads)
        except Exception as e:
            raise EvidenceError(
                f"invalid/unreadable sealed segment: {type(e).__name__}"
            ) from e
        if tuple((r.seq, r.t_ns, r.topic) for r in out) != seg.rows or any(
            r.session != seg.session for r in out
        ):
            raise EvidenceError("manifest does not match sensor data")
        return out

    def window(
        self,
        session,
        start,
        end,
        through,
        *,
        topics=None,
        limit=None,
        after_seq=-1,
        as_of=MAX_I64,
        view=None,
        deadline=float("inf"),
        requested=None,
        budget=None,
        cache=None,
    ):
        session_id(session)
        integer("start_ns", start)
        integer("end_ns", end, hi=MAX_I64 + 1)
        if end < start:
            raise ValueError("end_ns precedes start_ns")
        integer("through_seq", through)
        integer("as_of_ns", as_of)
        if topics is not None:
            topics = frozenset(topic_name(t) for t in topics)
        maxcount = (
            min(self.cfg.read_limit, integer("limit", limit, 1, 65536))
            if limit is not None
            else self.cfg.read_limit
        )
        segs, active = self.view(session) if view is None else view
        if budget is None:
            budget = [self.cfg.max_read_bytes]
        if cache is None:
            cache = {}

        def eligible(row):
            seq, t, topic = row
            return (
                after_seq < seq <= through
                and start <= t < end
                and t <= as_of
                and (topics is None or topic in topics)
                and (requested is None or session + ":" + str(seq) in requested)
            )

        res = []
        consumed = 0
        if time.monotonic() >= deadline:
            return Window("unavailable", (), "deadline expired")
        for seg in segs:
            if time.monotonic() >= deadline:
                return Window("unavailable", (), "deadline expired", consumed)
            if seg.first > through:
                break
            if seg.last <= after_seq:
                continue
            selected = [seq for seq, t, topic in seg.rows if eligible((seq, t, topic))]
            if not selected:
                continue
            try:
                data = cache.get(seg.path)
                if data is None:
                    data = self.decode(seg, budget[0])
                    budget[0] -= seg.size
                    consumed += seg.size
                    cache[seg.path] = data
            except Limit as e:
                return Window("partial", tuple(res), str(e), consumed)
            except EvidenceError as e:
                return Window("unavailable", tuple(res), str(e), consumed)
            ids = set(selected)
            for row in data:
                if row.seq in ids:
                    if len(res) == maxcount:
                        return Window(
                            "partial", tuple(res), "sample count limit", consumed
                        )
                    res.append(row)
        status = "pending" if any(eligible(row) for row in active) else "complete"
        return Window(
            status,
            tuple(res),
            "unsealed capture" if status == "pending" else "",
            consumed,
        )
