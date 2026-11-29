# 2 · Senior robotics engineer

Build the smallest working ROS 2 Memory Lab vertical slice in this checkout. Own `src/`, `examples/`, and any optional ROS adapter under `ros2/`. Coordinate packaging with the integrator; do not change independent acceptance tests to make an implementation pass.

1. Implement a dependency-light, deterministic sensor stream, rotating evidence storage, and durable local metadata. Expose independent writer, retriever, consolidator and storage selections. A Python policy or VLM client uses the same typed interface; memory never commands a robot.
2. Demonstrate a failed Pick followed by a retry. Include a fixture where the mug moves and one where it stays put. Compare bounded background processing with task-only processing on the same observations and deadline. Allow the task-only arm to inspect the same recorded prefix on demand. Log the evidence and decision, not just a success flag.
3. Bound queues, deadlines and shutdown. Preserve provenance through rotation and restart. Keep the raw recorder independent of semantic extraction. Clearly separate a JSON fixture, a real MCAP container, native ROS/DDS execution and physical hardware.
4. Run the public entry point in fresh storage. Reproduce QA failures; fix the smallest cause and rerun regression tests. Only optimize a measured bottleneck, using the same input, machine and metrics before and after.

Give QA and PM the exact commands, configuration, artifact paths, observed output and unsupported paths. Do not overwrite existing data, use live sensors, publish or deploy.
