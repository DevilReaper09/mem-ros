"""Kitchen robot: a laptop-sized mem-ros walkthrough. No ROS, GPU or model required.

A simulated home robot tidies a kitchen. Its sensors stream into mem-ros, and a small
policy asks memory questions before acting. Every answer cites the observations it used.

    python3 examples/kitchen_robot/run.py            # temporary store, deleted on exit
    python3 examples/kitchen_robot/run.py --out run  # keep the store and evidence files
"""

import argparse
import tempfile
from pathlib import Path

from robot_memory import Config, Memory, Proposal, Query, SensorSample, select_action

SESSION = "kitchen-1"
MS = 1_000_000  # session clock is integer nanoseconds


class Robot:
    """Feeds scripted sensor messages into memory and asks it questions."""

    def __init__(self, memory):
        self.memory = memory
        self.seq = 0
        self.t = 0

    def sense(self, topic, **payload):
        self.seq += 1
        self.t += 100 * MS
        self.memory.capture(SensorSample(SESSION, self.seq, self.t, topic, payload))

    def sync(self):
        """Seal open evidence and let the writer index everything received so far."""
        self.memory.flush()
        self.memory.process(SESSION, self.seq, self.t)

    def ask(self, entity, predicate, *, at=None, deadline_ms=50):
        q = Query(SESSION, entity, predicate, at or self.t, self.seq, deadline_ms)
        return self.memory.client().recall(q)

    def show_evidence(self, ids):
        window = self.memory.read_window(SESSION, 0, self.t + 1, self.seq)
        by_id = {s.id: s for s in window.samples}
        for i in ids:
            s = by_id[i]
            print(f"        {i:<12} t={s.t_ns // MS:>5} ms  {s.topic:<17} {s.payload}")


def step(title):
    print(f"\n== {title}")


def report(question, answer, robot, action=None):
    value = "" if answer.value is None else f" -> {answer.value!r}"
    print(f"   Q: {question}")
    print(f"   A: {answer.status}{value}  (origin={answer.origin})")
    if answer.evidence:
        robot.show_evidence(answer.evidence)
    if action:
        print(f"   policy: {action}")


def main(root):
    topics = ("/camera", "/joint_states", "/object/location", "/pick/outcome", "/operator/note")
    config = Config(root, consolidator="slip_count", mode="always_on", topics=topics)
    with Memory(config) as memory:
        robot = Robot(memory)

        step("1. The robot looks around the kitchen")
        robot.sense("/camera", frame=1, visible=["mug", "plate"])
        robot.sense("/object/location", entity="mug", location="counter")
        robot.sense("/object/location", entity="plate", location="table")
        robot.sync()
        report("Where is the mug?", robot.ask("mug", "last_location"), robot)

        step("2. First grasp attempt slips")
        robot.sense("/joint_states", gripper="closing")
        robot.sense("/pick/outcome", entity="mug", outcome="slip")
        robot.sync()
        a = robot.ask("mug", "last_outcome")
        report("How did the last pick go?", a, robot, select_action(a))

        step("3. Careful retry slips again; memory consolidates the pattern")
        robot.sense("/joint_states", gripper="closing_slowly")
        robot.sense("/pick/outcome", entity="mug", outcome="slip")
        robot.sync()
        memory.consolidate(SESSION, "mug", robot.t, robot.seq)
        a = robot.ask("mug", "known_slip_count")
        action = "ask a human for help" if a.status == "ok" and a.value >= 2 else "retry"
        report("How many grounded slips so far?", a, robot, action)

        step("4. A person moves the mug while the robot is busy")
        robot.sense("/camera", frame=2, visible=["plate"])
        robot.sense("/object/location", entity="mug", location="sink")
        robot.sync()
        report("Where is the mug now?", robot.ask("mug", "last_location"), robot)

        step("5. A vision-language model guesses the mug is fragile")
        guess = Proposal(SESSION, "mug", "fragile", True, robot.t, "vlm",
                         (f"{SESSION}:5",))
        memory.client().propose_memory(guess, committed_ns=robot.t, through_seq=robot.seq)
        report("Is the mug fragile?", robot.ask("mug", "fragile"), robot,
               "proposals are stored for review, never returned as facts")

        step("6. An operator says the mug lives on the shelf, for the next 1 s")
        robot.sense("/operator/note", entity="mug", home="shelf")
        robot.sync()
        home = Proposal(SESSION, "mug", "home", "shelf", robot.t, "operator",
                        (f"{SESSION}:{robot.seq}",))
        memory.assert_fact(home, committed_ns=robot.t, through_seq=robot.seq,
                           valid_until_ns=robot.t + 1000 * MS)
        report("Where does the mug belong?", robot.ask("mug", "home"), robot)
        later = robot.ask("mug", "home", at=robot.t + 2000 * MS)
        report("...asked again 2 s later", later, robot, "fact expired; re-observe")

        step("7. Questions memory cannot answer")
        report("Where are the keys?", robot.ask("keys", "last_location"), robot,
               "unknown is not absence; go look")
        a = robot.ask("mug", "last_location", deadline_ms=0)
        report("Where is the mug? (no time budget)", a, robot, select_action(a))

        step("8. Label the whole pick episode for later learning")
        memory.mark_interval(SESSION, "mug", "pick", 400 * MS, 800 * MS, robot.seq,
                             committed_ns=robot.t, outcome="failed")
        report("What happened during the pick?", robot.ask("mug", "episode:pick"), robot)



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="new directory to keep the run in")
    args = parser.parse_args()
    if args.out:
        if args.out.exists() and any(args.out.iterdir()):
            parser.error(f"{args.out} is not empty")
        main(args.out)
        print(f"\nEvidence segments and the SQLite index are in {args.out}")
    else:
        with tempfile.TemporaryDirectory(prefix="mem-ros-") as tmp:
            main(Path(tmp))
