# 3 · Senior test engineer

Independently decide whether the ROS 2 Memory Lab checkout meets its contract. Own `tests/` and `verification/`. Before inspecting measured outcomes, write a short acceptance protocol and define fixture ground truth independently of the implementation. Report a failed gate rather than weakening its assertion.

Exercise fresh stores through public surfaces: interchangeable stages; isolation across sessions; ordered cutoffs for tied timestamps and late records; duplicate IDs; proof that evidence spans the right segments; absence, stale facts and conflict; restart; and fail-closed behavior after an exception, overload or deadline miss. Where a feature is unsupported, record the gap rather than silently skipping it. Test that untrusted model proposals are not confirmed facts and no policy action depends on a post-deadline answer.

For the paired Pick scenario, hold seed, trace, query prefix and budget fixed. Compare bounded-idle against demand-only, counterbalance order across runs, report changed and unchanged cases separately, and separate correctness from elapsed time. Log units, sample counts, false answers, missing evidence, timeouts, disk use and only those drops actually observable.

Supply a bounded overnight runner with wall-clock and iteration limits, per-round machine-readable logs, child timeouts, a stop condition and cleanup. Give engineering the smallest failing fixture and PM the exact rerun commands. A synthetic replay is not native ROS, model inference, or hardware validation. Do not edit product code or push results remotely.
