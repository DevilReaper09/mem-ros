"""Local orchestration. No actuator, network client, learned perception, or external service."""

from __future__ import annotations
import fcntl
import threading
import time
from dataclasses import replace
from .evidence import EvidenceLog
from .model import (
    Answer,
    Config,
    MAX_I64,
    Proposal,
    Query,
    SensorSample,
    Window,
    WriteRequest,
    canonical,
    digest,
    integer,
    name,
    session_id,
)
from .plugins import Registry, Snapshot, TOPIC_FOR


class ProposalDeadline(TimeoutError):
    """No committed answer by deadline. A commit already in flight cannot be cancelled safely."""

    def __init__(self, item_id, may_have_committed=False):
        self.item_id = item_id
        self.may_have_committed = may_have_committed
        super().__init__(
            "proposal commit pending; retry idempotently"
            if may_have_committed
            else "proposal deadline expired; not committed"
        )


class Memory:
    def __init__(self, config: Config, registry: Registry | None = None):
        self.config = config
        self.registry = registry if registry is not None else Registry()
        config.root.mkdir(parents=True, exist_ok=True)
        self._owner = (config.root / ".owner.lock").open("a")
        try:
            fcntl.flock(self._owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            self._owner.close()
            raise RuntimeError("a memory orchestrator already owns this root") from e
        try:
            self._log = EvidenceLog(config)
            self._writer = self.registry.build("writer", config.writer)
            self._retriever = self.registry.build("retriever", config.retriever)
            self._consolidator = self.registry.build(
                "consolidator", config.consolidator
            )
            self._store = self.registry.build("store", config.store, config.root)
        except BaseException:
            self._owner.close()
            raise
        self._slots = threading.BoundedSemaphore(config.read_slots)
        self._proposal_slot = threading.BoundedSemaphore(1)
        self._commit_lock = threading.RLock()
        self._closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _open(self):
        if self._closed:
            raise RuntimeError("memory closed")

    def close(self):
        with self._commit_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._log.close()
            finally:
                try:
                    self._store.close()
                finally:
                    self._owner.close()

    @property
    def version(self):
        self._open()
        return self._store.version()

    def seal_version(self, session):
        self._open()
        return len(self._log.view(session_id(session))[0])

    def capture(self, sample: SensorSample):
        self._open()
        return self._log.append(sample)

    def flush(self):
        self._open()
        self._log.flush()

    def read_window(
        self,
        session,
        start_ns,
        end_ns,
        through_seq,
        topics=None,
        limit=None,
        *,
        as_of_ns=MAX_I64,
        as_of_seal=None,
    ):
        self._open()
        return self._log.window(
            session,
            start_ns,
            end_ns,
            through_seq,
            topics=topics,
            limit=limit,
            as_of=as_of_ns,
            view=self._log.view(session, as_of_seal),
        )

    def process(self, session, through_seq, as_of_ns, *, during_task=False):
        """Explicit, capped scheduler tick, not run by capture(). Returns number of input records handled."""
        self._open()
        session_id(session)
        integer("through_seq", through_seq)
        integer("as_of_ns", as_of_ns)
        if self.config.mode == "task_only" and not during_task:
            return 0
        with self._commit_lock:
            self._open()
            before = self._store.version()
            cursor = self._store.cursor(session, self.config.writer)
            if through_seq <= cursor:
                return 0
            w = self._log.window(
                session,
                0,
                MAX_I64 + 1,
                through_seq,
                limit=self.config.write_limit,
                after_seq=cursor,
            )
            if w.status == "unavailable":
                raise RuntimeError(w.detail)
            if w.status == "partial" and not w.samples:
                raise RuntimeError(w.detail)
            items = []
            last = cursor
            count = 0
            for s in w.samples:
                # Never skip an invisible future-timestamped row and permanently advance past it.
                if s.t_ns > as_of_ns:
                    break
                for i, candidate in enumerate(self._writer.write(s)):
                    req = (
                        candidate
                        if isinstance(candidate, WriteRequest)
                        else WriteRequest("event", candidate)
                    )
                    p = req.proposal
                    if req.kind == "fact" and p.predicate in TOPIC_FOR:
                        raise ValueError("reserved episodic predicate")
                    if i >= 32:
                        raise ValueError("writer proposal limit")
                    if (
                        not isinstance(p, Proposal)
                        or p.session != session
                        or p.evidence != (s.id,)
                        or p.observed_ns < s.t_ns
                        or p.observed_ns > as_of_ns
                    ):
                        raise ValueError(
                            "writer proposal must be grounded in this input within cutoff"
                        )
                    items.append((req.kind, p, req.valid_until_ns))
                last = s.seq
                count += 1
            if count:
                self._store.commit(
                    items,
                    expected=before,
                    committed_ns=as_of_ns,
                    committed_seq=through_seq,
                    progress=(session, self.config.writer, last),
                )
            return count

    def _validate_evidence(self, p, through, as_of):
        requested = frozenset(p.evidence)
        w = self._log.window(
            p.session, 0, MAX_I64 + 1, through, as_of=as_of, requested=requested
        )
        if w.status != "complete" or {s.id for s in w.samples} != requested:
            raise ValueError(
                "proposal evidence missing, unsealed, out of scope or over budget"
            )
        # Multi-sensor context may lack entity tags; when present they must agree for grounded assertions.
        if any(s.payload.get("entity", p.entity) != p.entity for s in w.samples):
            raise ValueError("evidence entity mismatch")

    def _commit_one(
        self,
        p,
        kind,
        committed_ns,
        through_seq,
        expiry,
        expected_version,
        before_commit=None,
    ):
        self._open()
        if not isinstance(p, Proposal):
            raise TypeError("expected Proposal")
        if kind == "fact" and p.predicate in TOPIC_FOR:
            raise ValueError("reserved episodic predicate")
        integer("committed_ns", committed_ns)
        if committed_ns < p.observed_ns:
            raise ValueError("commit predates observation")
        if expiry is not None:
            integer("valid_until_ns", expiry)
            if expiry <= p.observed_ns:
                raise ValueError("expiry must follow observation")
        with self._commit_lock:
            self._open()
            through = (
                self._log.highwater(p.session)
                if through_seq is None
                else integer("through_seq", through_seq)
            )
            if through < 0 or through > self._log.highwater(p.session):
                raise ValueError("invalid evidence prefix")
            self._validate_evidence(p, through, p.observed_ns)
            if before_commit is not None:
                before_commit()
            ids, _ = self._store.commit(
                [(kind, p, expiry)],
                expected=expected_version,
                committed_ns=committed_ns,
                committed_seq=through,
            )
            return ids[0]

    def propose_memory(
        self, proposal, *, committed_ns, through_seq=None, expected_version=None
    ):
        """Untrusted suggestion. Even an evidence-backed suggestion is never a readable fact."""
        return self._commit_one(
            proposal, "proposal", committed_ns, through_seq, None, expected_version
        )

    def _client_propose(self, p, committed_ns, through_seq, deadline_ms):
        # A bounded offer is not an accepted fact. Idempotent retry is safe if a store commit
        # was already in flight when the caller gave up; never call that situation a rollback.
        if not isinstance(p, Proposal):
            raise TypeError("expected Proposal")
        Query(p.session, p.entity, p.predicate, p.observed_ns, 0, deadline_ms)
        key = digest(
            [
                "proposal",
                p.session,
                p.entity,
                p.predicate,
                p.value,
                p.source,
                p.observed_ns,
                p.evidence,
                None,
            ]
        )
        if deadline_ms == 0:
            raise ProposalDeadline(key)
        deadline = time.monotonic() + deadline_ms / 1000
        if not self._proposal_slot.acquire(blocking=False):
            raise RuntimeError("proposal worker busy")
        done = threading.Event()
        guard = threading.Lock()
        state = {"cancelled": False, "committing": False}
        result = []

        def before_commit():
            with guard:
                if state["cancelled"] or time.monotonic() >= deadline:
                    raise ProposalDeadline(key)
                state["committing"] = True

        def worker():
            locked = False
            try:
                locked = self._commit_lock.acquire(
                    timeout=max(0, deadline - time.monotonic())
                )
                if not locked:
                    raise ProposalDeadline(key)
                result.append(
                    self._commit_one(
                        p,
                        "proposal",
                        committed_ns,
                        through_seq,
                        None,
                        None,
                        before_commit,
                    )
                )
            except Exception as e:
                result.append(e)
            finally:
                if locked:
                    self._commit_lock.release()
                self._proposal_slot.release()
                done.set()

        try:
            threading.Thread(target=worker, name="memory-proposal", daemon=True).start()
        except BaseException:
            self._proposal_slot.release()
            raise
        if (
            not done.wait(max(0, deadline - time.monotonic()))
            or time.monotonic() > deadline
        ):
            with guard:
                state["cancelled"] = True
                raise ProposalDeadline(key, state["committing"])
        if isinstance(result[0], Exception):
            raise result[0]
        return result[0]

    def assert_fact(
        self,
        proposal,
        *,
        committed_ns,
        through_seq=None,
        valid_until_ns=None,
        expected_version=None,
    ):
        """Trusted policy/operator method, deliberately absent from VLM-facing Client."""
        return self._commit_one(
            proposal,
            "fact",
            committed_ns,
            through_seq,
            valid_until_ns,
            expected_version,
        )

    def emit_event(
        self, proposal, *, committed_ns, through_seq=None, expected_version=None
    ):
        return self._commit_one(
            proposal, "event", committed_ns, through_seq, None, expected_version
        )

    def mark_interval(
        self,
        session,
        entity,
        event,
        start_ns,
        end_ns,
        through_seq,
        *,
        committed_ns,
        topics=None,
        outcome=None,
        source="policy",
    ):
        """Label [start,end) on sealed evidence, including overlaps and cross-segment windows."""
        name(event, "event")
        if end_ns <= start_ns:
            raise ValueError("event needs a nonempty window")
        w = self.read_window(
            session,
            start_ns,
            end_ns,
            through_seq,
            topics,
            limit=256,
            as_of_ns=committed_ns,
        )
        if w.status != "complete" or not w.samples:
            raise ValueError(
                "event needs an available, nonempty, bounded evidence window"
            )
        p = Proposal(
            session,
            entity,
            "episode:" + event,
            {"start_ns": start_ns, "end_ns": end_ns, "outcome": outcome},
            end_ns - 1,
            source,
            tuple(s.id for s in w.samples),
        )
        return self.emit_event(p, committed_ns=committed_ns, through_seq=through_seq)

    def consolidate(
        self, session, entity, as_of_ns, through_seq, *, predicate="last_outcome"
    ):
        """Explicit batch, no concurrent auto-promotion. Reference consolidator counts indexed slips."""
        self._open()
        q = Query(session, entity, predicate, as_of_ns, through_seq)
        with self._commit_lock:
            self._open()
            v, _, records, truncated = self._store.snapshot(
                q, self.config.writer, self.config.read_limit
            )
            if truncated:
                raise ValueError("cannot summarize truncated input")
            allowed = frozenset(k for r in records for k in r.proposal.evidence)
            items = []
            for i, p in enumerate(self._consolidator.consolidate(q, records)):
                if (
                    i >= 32
                    or p.predicate in TOPIC_FOR
                    or p.session != session
                    or p.entity != entity
                    or p.observed_ns > as_of_ns
                    or not set(p.evidence) <= allowed
                ):
                    raise ValueError("invalid consolidation proposal")
                self._validate_evidence(p, through_seq, p.observed_ns)
                items.append(("summary", p, None))
            ids, _ = self._store.commit(
                items, expected=v, committed_ns=as_of_ns, committed_seq=through_seq
            )
            return ids

    def _answer(self, q, deadline):
        view = self._log.view(q.session, q.as_of_seal)
        seal = len(view[0])
        v, cursor, records, truncated = self._store.snapshot(
            q, self.config.writer, self.config.read_limit
        )

        def error(status, detail):
            return Answer(status, detail=detail, version=v, seal_version=seal)

        if time.monotonic() >= deadline:
            return error("timeout", "deadline expired")
        budget = [self.config.max_read_bytes]
        cache = {}

        def window(ids=None):
            if time.monotonic() >= deadline:
                return Window("unavailable", (), "deadline expired")
            if ids is not None and len(ids) > 256:
                return Window("unavailable", (), "evidence ID limit")
            return self._log.window(
                q.session,
                0,
                MAX_I64 + 1,
                q.through_seq,
                as_of=q.as_of_ns,
                view=view,
                deadline=deadline,
                requested=None if ids is None else frozenset(ids),
                budget=budget,
                cache=cache,
            )

        high = max(
            view[1][-1][0] if view[1] else -1, view[0][-1].last if view[0] else -1
        )
        indexed = self.config.writer != "off" and cursor >= min(high, q.through_seq)
        ss = Snapshot(records, v, seal, indexed, truncated, lambda: window(), window)
        a = self._retriever.retrieve(q, ss)
        if time.monotonic() >= deadline:
            return error("timeout", "deadline expired")
        if not isinstance(a, Answer) or a.status not in (
            "ok",
            "unknown",
            "stale",
            "conflict",
            "timeout",
            "unavailable",
        ):
            return error("unavailable", "invalid plugin response")
        if a.status in ("ok", "stale", "conflict"):
            if (
                not a.evidence
                or len(a.evidence) > 256
                or len(canonical(a.value)) > 16384
            ):
                return error("unavailable", "ungrounded or oversized response")
            keys = tuple(dict.fromkeys(a.evidence))
            w = window(keys)
            if w.status != "complete" or {s.id for s in w.samples} != set(keys):
                return error(
                    "unavailable", w.detail or "evidence outside available prefix"
                )
            if any(s.payload.get("entity", q.entity) != q.entity for s in w.samples):
                return error("unavailable", "wrong-entity evidence")
            return replace(
                a,
                value=a.value if a.status == "ok" else None,
                evidence=keys,
                version=v,
                seal_version=seal,
            )
        return replace(a, value=None, evidence=(), version=v, seal_version=seal)

    def recall(self, q: Query):
        """Bounded caller wait; a read-only daemon worker may finish later. No unbounded queued work."""
        if not isinstance(q, Query):
            raise TypeError("expected Query")
        if self._closed:
            return Answer("unavailable", detail="memory closed")
        if q.deadline_ms == 0:
            return Answer("timeout", detail="zero duration")
        deadline = time.monotonic() + q.deadline_ms / 1000
        if not self._slots.acquire(blocking=False):
            return Answer("unavailable", detail="read slots busy")
        done = threading.Event()
        box = []

        def run():
            try:
                box.append(self._answer(q, deadline))
            except Exception as e:
                box.append(
                    Answer(
                        "unavailable", detail=f"retrieval failure: {type(e).__name__}"
                    )
                )
            finally:
                self._slots.release()
                done.set()

        try:
            threading.Thread(target=run, daemon=True, name="memory-read").start()
        except BaseException:
            self._slots.release()
            raise
        if (
            not done.wait(max(0, deadline - time.monotonic()))
            or time.monotonic() > deadline
        ):
            return Answer("timeout", detail="caller deadline expired")
        return box[0]

    def client(self):
        return Client(self)


class Client:
    """Narrow capability for trusted VLM wrappers; not a sandbox for arbitrary Python."""

    __slots__ = ("_memory",)

    def __init__(self, memory):
        self._memory = memory

    def recall(self, query):
        return self._memory.recall(query)

    def propose_memory(
        self, proposal, *, committed_ns, through_seq=None, deadline_ms=100
    ):
        return self._memory._client_propose(
            proposal, committed_ns, through_seq, deadline_ms
        )


def select_action(answer: Answer):
    """Toy policy, NOT an actuator. All missing/late/conflicting results fall back to observe."""
    return (
        "retry_carefully"
        if answer.status == "ok" and answer.value == "slip" and answer.evidence
        else "observe"
    )
