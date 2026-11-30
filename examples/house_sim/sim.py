"""House simulation: does memory help a robot find things? No ROS, GPU or dependencies.

A robot patrols five rooms and only sees objects in the room it is in. A person moves
objects while the robot isn't looking. Every few ticks someone asks the robot to fetch
an object. The same sensor history is replayed through several memory algorithms, so
the only difference between them is the algorithm.

    python3 examples/house_sim/sim.py                     # compare algorithms
    python3 examples/house_sim/sim.py --svg house.svg     # also render an animation
"""

import argparse
import random
import tempfile
from collections import Counter
from pathlib import Path

from robot_memory import Answer, Config, Memory, Query, Registry, SensorSample

ROOMS = ["kitchen", "living_room", "bedroom", "office", "garage"]
OBJECTS = ["mug", "keys", "book", "phone", "remote"]
TOPICS = ("/camera", "/object/location")
SESSION = "house-1"
SEC = 1_000_000_000


class MostFrequent:
    """Custom retriever: guess the room where the object was seen most often."""

    def retrieve(self, query, snapshot):
        events = [r for r in snapshot.records if r.kind == "event"]
        if snapshot.truncated or not events:
            return Answer("unknown", origin="most_frequent")
        room = Counter(r.proposal.value for r in events).most_common(1)[0][0]
        evidence = [e for r in events if r.proposal.value == room for e in r.proposal.evidence]
        return Answer("ok", room, tuple(evidence[-64:]), "most_frequent")


ALGORITHMS = {
    "no memory": "off",
    "last seen (built-in)": "evidence",
    "most frequent (plugin)": "most_frequent",
}


def simulate(ticks, seed, move_prob=0.2, task_every=4):
    """Run the world once. Returns the sensor stream, fetch tasks and per-tick frames."""
    rng = random.Random(seed)
    where = {o: rng.choice(ROOMS) for o in OBJECTS}
    robot, seq, stream, tasks, frames = 2, 0, [], [], []
    for tick in range(1, ticks + 1):
        note = ""
        if rng.random() < move_prob:
            obj = rng.choice(OBJECTS)
            dest = rng.choice([r for r in ROOMS if r != where[obj]])
            where[obj] = dest
            note = f"person moved the {obj} to the {dest.replace('_', ' ')}"
        robot = max(0, min(len(ROOMS) - 1, robot + rng.choice((-1, 0, 1))))
        room = ROOMS[robot]
        visible = sorted(o for o in OBJECTS if where[o] == room)
        t = tick * SEC
        seq += 1
        stream.append(SensorSample(SESSION, seq, t, "/camera", {"room": room, "visible": visible}))
        for obj in visible:
            seq += 1
            stream.append(SensorSample(SESSION, seq, t, "/object/location",
                                       {"entity": obj, "location": room}))
        task = None
        if tick % task_every == 0:
            obj = rng.choice(OBJECTS)
            task = {"tick": tick, "t": t, "seq": seq, "object": obj,
                    "truth": where[obj], "robot": robot}
            tasks.append(task)
        frames.append({"tick": tick, "robot": robot, "where": dict(where), "note": note,
                       "task": task})
    return stream, tasks, frames


def rooms_searched(guess, truth, robot):
    """Check the remembered room first, then the rest nearest-first."""
    order = sorted(range(len(ROOMS)), key=lambda i: (abs(i - robot), i))
    order = [ROOMS[i] for i in order]
    if guess in ROOMS:
        order.remove(guess)
        order.insert(0, guess)
    return order.index(truth) + 1


def evaluate(stream, tasks, retriever):
    """Replay the stream into a fresh store and answer every fetch task."""
    registry = Registry().register("retriever", "most_frequent", MostFrequent)
    results = []
    with tempfile.TemporaryDirectory() as root:
        config = Config(root, retriever=retriever, topics=TOPICS, segment_size=16)
        with Memory(config, registry) as memory:
            pending = iter(stream)
            for task in tasks:
                for sample in pending:
                    memory.capture(sample)
                    if sample.seq == task["seq"]:
                        break
                memory.flush()
                memory.process(SESSION, task["seq"], task["t"])
                answer = memory.recall(Query(SESSION, task["object"], "last_location",
                                             task["t"], task["seq"], deadline_ms=200))
                guess = answer.value if answer.status == "ok" else None
                results.append({"guess": guess, "evidence": answer.evidence,
                                "searched": rooms_searched(guess, task["truth"], task["robot"])})
    return results


def report(tasks, scores):
    print(f"{len(tasks)} fetch requests, same sensor history for every algorithm\n")
    print(f"{'memory algorithm':<24} {'avg rooms searched':>19} {'found first try':>16}")
    print(f"{'(perfect knowledge)':<24} {1.0:>19.2f} {'100%':>16}")
    for name, results in scores.items():
        avg = sum(r["searched"] for r in results) / len(results)
        first = sum(r["searched"] == 1 for r in results) / len(results)
        print(f"{name:<24} {avg:>19.2f} {first:>15.0%}")


def render_svg(path, frames, scores, seconds=0.9):
    """Animated SVG (SMIL), one discrete frame per tick; loops in browsers and on GitHub."""
    W, H, n = 860, 330, len(frames)
    dur = n * seconds
    room_w = (W - 40) / len(ROOMS)
    names = list(scores)
    by_tick = {r["tick"]: i for i, r in enumerate(f["task"] for f in frames if f["task"])}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}" font-family="-apple-system,Segoe UI,Helvetica,sans-serif" '
           f'role="img" aria-label="House simulation: a robot uses mem-ros to find moved objects">',
           f'<rect width="{W}" height="{H}" rx="12" fill="#0d1117"/>',
           '<text x="20" y="30" fill="#e6edf3" font-size="16" font-weight="700">'
           'mem-ros house simulation</text>',
           '<text x="20" y="50" fill="#8b949e" font-size="12">The robot sees only its own room. '
           'A person moves things. When asked to fetch, it asks memory first.</text>']
    for i, room in enumerate(ROOMS):
        x = 20 + i * room_w
        out.append(f'<rect x="{x + 4}" y="66" width="{room_w - 8}" height="120" rx="8" '
                   f'fill="#161b22" stroke="#30363d"/>')
        out.append(f'<text x="{x + room_w / 2}" y="86" fill="#8b949e" font-size="12" '
                   f'text-anchor="middle">{room.replace("_", " ")}</text>')
    current = None
    for k, f in enumerate(frames):
        current = f["task"] or current
        a, b = k / n, (k + 1) / n
        keys = f"0;{a:.5f};{b:.5f};1" if k else f"0;{b:.5f};1"
        vals = "0;1;0;0" if k else "1;0;0"
        out.append('<g opacity="0">')
        out.append(f'<animate attributeName="opacity" values="{vals}" keyTimes="{keys}" '
                   f'dur="{dur:.1f}s" repeatCount="indefinite" calcMode="discrete"/>')
        rx = 20 + f["robot"] * room_w
        out.append(f'<rect x="{rx + 4}" y="66" width="{room_w - 8}" height="120" rx="8" '
                   f'fill="#1f6feb" fill-opacity="0.18" stroke="#388bfd"/>')
        out.append(f'<circle cx="{rx + room_w / 2}" cy="166" r="11" fill="#388bfd"/>'
                   f'<text x="{rx + room_w / 2}" y="170" fill="#fff" font-size="11" '
                   f'text-anchor="middle" font-weight="700">R</text>')
        per_room = Counter()
        for obj in OBJECTS:
            i = ROOMS.index(f["where"][obj])
            y = 106 + per_room[i] * 16
            per_room[i] += 1
            hot = current and current["object"] == obj
            out.append(f'<text x="{20 + i * room_w + 14}" y="{y}" font-size="12" '
                       f'fill="{"#f2cc60" if hot else "#c9d1d9"}">'
                       f'{"▶ " if hot else "• "}{obj}</text>')
        out.append(f'<text x="20" y="212" fill="#8b949e" font-size="12">t = {f["tick"]} s'
                   f'{"   ·   " + f["note"] if f["note"] else ""}</text>')
        if current:
            t = current
            out.append(f'<text x="20" y="240" fill="#e6edf3" font-size="14" font-weight="600">'
                       f'Request: fetch the {t["object"]}  (actually in the '
                       f'{t["truth"].replace("_", " ")})</text>')
            for j, name in enumerate(names):
                r = scores[name][by_tick[t["tick"]]]
                ok = r["searched"] == 1
                guess = r["guess"].replace("_", " ") if r["guess"] else "no answer"
                ev = f'   evidence {r["evidence"][-1]}' if r["evidence"] else ""
                out.append(f'<text x="20" y="{266 + j * 20}" font-size="13" '
                           f'fill="{"#7ee787" if ok else "#ff7b72"}">'
                           f'{"✓" if ok else "✗"} {name:<24}</text>'
                           f'<text x="230" y="{266 + j * 20}" font-size="13" fill="#c9d1d9">'
                           f'memory says: {guess} → searched {r["searched"]} '
                           f'room{"s" if r["searched"] > 1 else ""}</text>'
                           f'<text x="560" y="{266 + j * 20}" font-size="12" fill="#8b949e">'
                           f'{ev}</text>')
        out.append('</g>')
    out.append('</svg>')
    Path(path).write_text("\n".join(out) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ticks", type=int, default=800)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--svg", type=Path, help="write an animation of 32 ticks")
    parser.add_argument("--svg-start", type=int, default=748, help="first tick to animate")
    args = parser.parse_args()
    stream, tasks, frames = simulate(args.ticks, args.seed)
    scores = {name: evaluate(stream, tasks, r) for name, r in ALGORITHMS.items()}
    report(tasks, scores)
    if args.svg:
        lo, hi = args.svg_start, args.svg_start + 32
        shown = [i for i, t in enumerate(tasks) if lo < t["tick"] <= hi]
        render_svg(args.svg, frames[lo:hi],
                   {k: [v[i] for i in shown] for k, v in scores.items()})
        print(f"\nanimation written to {args.svg}")


if __name__ == "__main__":
    main()
