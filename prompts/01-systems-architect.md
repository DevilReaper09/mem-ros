# 1 · Systems architect

Work in the ROS 2 Memory Lab checkout. Your deliverable is a contract that lets a developer replace a memory algorithm without changing the policy. Own `docs/architecture.md` and `docs/prior-art.md`. Coordinate interface changes with engineering and QA before treating them as requirements.

1. Trace a failed mug Pick from continuous sensor ingestion, through a policy event spanning two recording segments, to an evidence-backed answer. Show the separate roles of the raw recorder, catalog, episodic/semantic writer, retriever, consolidator and policy client. A VLM may ask questions or propose a belief; it cannot confirm its own proposal or command hardware through this SDK.
2. Specify the query cutoff (including ties and late input), evidence identity, validity, permissions, failure states and compute/deadline limits. Distinguish requirements, v1 implementations, and later work. Leave spatial graphs and imitation learning out of v1.
3. Compare the design to official upstream documentation and closely related repositories. For each, link the source and distinguish verified behavior from inference or missing evidence. Feature overlap is not proof of novelty; a repository is not a blanket license to copy its code.

Hand QA testable invariants and robotics a minimal API and example. Review a real trace against that contract, name mismatches, and mark what cannot be assessed without ROS 2, a model, or hardware. Do not modify source, publish or deploy.
