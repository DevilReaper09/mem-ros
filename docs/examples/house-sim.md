# Example: house simulation

Does memory help a robot find things, and which memory algorithm helps most? This example answers that with a small simulation that runs on any laptop in about 2 seconds, with no ROS, GPU or extra dependencies.

<p align="center"><img src="../assets/house-sim.svg" width="820" alt="Animated house simulation: the robot patrols rooms, a person moves objects, and three memory algorithms answer fetch requests."></p>

```sh
python examples/house_sim/sim.py                                   # compare algorithms
python examples/house_sim/sim.py --seed 3 --ticks 2000             # another world
python examples/house_sim/sim.py --svg house.svg                   # render the animation
```

## The world

- **Rooms and objects.** Five rooms in a row (kitchen, living room, bedroom, office, garage) and five objects (mug, keys, book, phone, remote).
- **Robot.** It wanders between neighbouring rooms and only sees objects in its current room. Each tick it publishes a `/camera` message, plus an `/object/location` message for every object it sees.
- **Person.** With 20% probability per tick, a person moves an object to another room, usually where the robot can't see.
- **Requests.** Every 4 ticks someone asks the robot to fetch a random object. The policy asks memory for `last_location`. It searches the remembered room first, then the other rooms nearest-first. The score is how many rooms it had to search.

The world is simulated once, and the identical sensor stream is replayed into a fresh mem-ros store for each algorithm. The only difference between the results is the memory algorithm.

## Results (seed 0, 800 ticks, 200 requests)

| Memory algorithm | Avg rooms searched | Found on first try |
| --- | ---: | ---: |
| Perfect knowledge (lower bound) | 1.00 | 100% |
| No memory (`retriever="off"`) | 2.89 | 22% |
| **Last seen** (built-in `evidence` retriever) | **2.00** | **68%** |
| Most frequent (custom plugin in `sim.py`) | 2.75 | 29% |

The result holds on other seeds: last-seen memory finds the object first try 67–76% of the time on seeds 1–3, against 16–24% without memory. "Most frequent" sounds reasonable but barely beats no memory, because the person keeps moving things. Testing that kind of hypothesis cheaply is what the plugin interface is for.

Last-seen memory still fails when the person moved the object after the robot last saw it. The animation shows one of these cases. Closing that gap is a job for a better algorithm, such as one that tracks how recently each room was checked.

## Try your own algorithm

`MostFrequent` in [sim.py](../../examples/house_sim/sim.py) is a complete retriever in a few lines. To try your own:

1. Write a class with a `retrieve(query, snapshot)` method.
2. Register it next to `most_frequent` in `evaluate()`.
3. Add it to `ALGORITHMS`.
4. Rerun the script, and your algorithm shows up in the table.
