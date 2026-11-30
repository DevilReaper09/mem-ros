"""Register a different retrieval algorithm; do not modify the policy or the recorder.

Standalone:  python examples/custom_retriever.py
In ROS 2:    python ros2/shadow_node.py --root RUN --config examples/custom_retriever.json \
                 --plugins custom_retriever:registry      (with examples/ on PYTHONPATH)
"""

import json
from dataclasses import asdict
from tempfile import TemporaryDirectory
from robot_memory import (
    Answer,
    Config,
    Memory,
    Query,
    Registry,
    SensorSample,
    select_action,
)


class MostRecentSlip:
    """Answer only whether the most recent indexed outcome was a slip. Abstain otherwise."""

    def retrieve(self, query, snapshot):
        if query.predicate != "last_outcome" or snapshot.truncated:
            return Answer("unknown", origin="last_slip")
        events = [r for r in snapshot.records if r.kind == "event"]
        if not events:
            return Answer("unknown", origin="last_slip")
        latest = max(
            events,
            key=lambda r: (
                r.proposal.observed_ns,
                max(int(e.rsplit(":", 1)[1]) for e in r.proposal.evidence),
            ),
        )
        p = latest.proposal
        if p.value != "slip":
            return Answer("unknown", origin="last_slip")
        return Answer("ok", p.value, p.evidence, "last_slip")


def registry():
    return Registry().register("retriever", "last_slip", MostRecentSlip)


def main():
    with (
        TemporaryDirectory() as root,
        Memory(Config(root, retriever="last_slip"), registry()) as m,
    ):
        m.capture(
            SensorSample(
                "demo", 1, 100, "/pick/outcome", {"entity": "cup", "outcome": "slip"}
            )
        )
        m.flush()
        m.process("demo", 1, 100)
        answer = m.client().recall(Query("demo", "cup", "last_outcome", 101, 1))
        print(
            json.dumps(
                {"answer": asdict(answer), "policy_action": select_action(answer)}
            )
        )
        if not (
            answer.status == "ok"
            and answer.origin == "last_slip"
            and answer.evidence == ("demo:1",)
        ):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
