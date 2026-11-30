# Example: kitchen robot

This example simulates a home robot tidying a kitchen, in one Python file. It runs on any laptop in about a second, with no ROS, GPU or model.

<p align="center"><img src="../assets/kitchen-demo.svg" width="820" alt="Kitchen robot example output: memory answers with cited evidence, unknowns and timeouts."></p>

```sh
pip install -e .                              # from the repo root, once
python examples/kitchen_robot/run.py          # uses a temporary store
python examples/kitchen_robot/run.py --out kitchen-run   # keep the store to inspect it
```

## What happens

The robot streams sensor messages (`/camera`, `/joint_states`, `/object/location`, `/pick/outcome`, `/operator/note`) into mem-ros. Its policy asks memory questions before it acts. Each step shows a different part of the memory contract:

| Step | Scenario | What memory does |
| --- | --- | --- |
| 1 | The robot sees a mug on the counter | `ok -> 'counter'`, citing the location message |
| 2 | A grasp slips | `ok -> 'slip'`, and the policy chooses `retry_carefully` |
| 3 | The retry slips too | The `slip_count` consolidator derives `known_slip_count = 2` from both reports, and the policy asks a human |
| 4 | A person moves the mug to the sink | `ok -> 'sink'`; the newest evidence wins |
| 5 | A VLM guesses the mug is fragile | Stored as a proposal, but recall still says `unknown`; model guesses never become facts |
| 6 | An operator sets the mug's home, valid for 1 s | `ok -> 'shelf'` now, and `stale` 2 s later |
| 7 | The robot asks about keys it never saw, then asks with no time budget | `unknown` (not "absent"), then `timeout`, and the policy falls back to `observe` |
| 8 | The whole pick episode is labeled | One event citing all four samples inside the time window |

Each answer prints the raw sensor messages it cites. These are read back from mem-ros's checksummed evidence log, not from the script's own variables.

## Inspect a saved run

```text
kitchen-run/
  evidence/kitchen-1/*.jsonl       raw sensor samples, sealed in segments of 4
  evidence/kitchen-1/*.meta.json   per-segment SHA-256 and sequence catalog
  metadata.sqlite3                 events, facts, proposals and summaries
```

```sh
sqlite3 kitchen-run/metadata.sqlite3 .tables
```

## Make it your own

- Change the scripted `robot.sense(...)` calls in `run.py` to model a different task.
- Use `Config(..., mode="task_only")` to compare on-demand decoding with pre-indexing.
- Plug in your own retriever: see [custom_retriever.py](../../examples/custom_retriever.py) and [Building your own memory algorithm](../building-plugins.md).
