#!/usr/bin/env python3
"""Audit paired replay files without importing the SDK or re-running the benchmark."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(obj):
    raw=json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def jsonl(p):
    return [json.loads(s) for s in p.read_text().splitlines()]


def check(folder):
    manifest=json.loads((folder/"manifest.json").read_text())
    seeds, deadlines = manifest["seeds"],manifest["deadlines_ms"]
    traces=jsonl(folder/"traces.jsonl"); rows=jsonl(folder/"rows.jsonl")
    trace_index={(t["seed"],t["scenario"]):t for t in traces}
    expect={(seed,s) for seed in seeds for s in ("changed","no_change")}
    require(set(trace_index)==expect and len(traces)==len(expect),"missing or duplicate trace")
    pairs=defaultdict(list); groups=defaultdict(list)
    for r in rows:
        seed,scenario,deadline,arm=r["seed"],r["scenario"],r["deadline_ms"],r["arm"]
        t=trace_index[seed,scenario]
        data=t["trace"]; h=sha(data)
        ids=[f'{x["session"]}:{x["seq"]}' for x in data]
        target=[(i,x["payload"]["location"]) for i,x in zip(ids,data) if x["payload"]["entity"]=="target"]
        observed=target[-1][1]
        require(t["digest"]==r["trace_sha256"]==r["readback_sha256"]==h,"input/readback hash mismatch")
        require(len(data)==r["input_delivered"]==r["fixture_readback_count"] and r["fixture_delivery_loss"]==0,"fixture input loss")
        require(len(ids)==len(set(ids)) and r["cutoff_ns"]==data[-1]["t_ns"] and r["cutoff_seq"]==data[-1]["seq"],"invalid prefix")
        require((target[0][1]!=observed)==(scenario=="changed") and observed==t["truth"]==r["expected"],"wrong fixture truth")
        require(r["expected_evidence_id"]==target[-1][0],"wrong target evidence")
        grounded=(r["status"]=="ok" and r["value"]==observed and
                  target[-1][0] in r["evidence"] and set(r["evidence"])<=set(ids))
        require(grounded==r["observed_answer_correct"],"scoring discrepancy")
        require((grounded and r["met_wall_deadline"])==r["correct_by_deadline"],"deadline score discrepancy")
        require((r["latency_ms"]<=deadline)==r["met_wall_deadline"],"deadline/time discrepancy")
        require(r["sensor_transport_drops"] is None,"synthetic code cannot report native transport drops")
        pairs[seed,scenario,deadline].append(r); groups[scenario,deadline,arm].append(r)
    expected_pairs={(seed,s,d) for seed,s in expect for d in deadlines}
    require(set(pairs)==expected_pairs,"missing pairs")
    for pair in pairs.values():
        require(len(pair)==2 and {r["arm"] for r in pair}=={"bounded_idle","task_only"} and
                {r["run_order"] for r in pair}=={1,2}, "missing/duplicated arm")
    summary=json.loads((folder/"summary.json").read_text())
    require(len(groups)==len(summary) and len(groups)==4*len(deadlines),"missing summary group")
    for s in summary:
        g=groups[s["scenario"],s["deadline_ms"],s["arm"]]
        require(len(g)==s["n"] and sum(r["correct_by_deadline"] for r in g)==s["correct_by_deadline"], "count mismatch")
        vals=sorted(r["latency_ms"] for r in g)
        for p,key in ((.5,"latency_p50_ms"),(.95,"latency_p95_ms")):
            require(vals[math.ceil(len(vals)*p)-1]==s[key],"latency quantile mismatch")
    return {"folder":folder.name,"queries":len(rows),"paired":len(pairs),
            "correct_by_deadline":sum(r["correct_by_deadline"] for r in rows),"audit":"pass"}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("folders",nargs="+",type=Path)
    for folder in p.parse_args().folders:
        print(json.dumps(check(folder),sort_keys=True))
