# Following gaps

The car looks for the way that is most open and steers there. It gets around a track it has never seen, and past things that stand in the way.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/past_boxes.dark.svg">
  <img alt="A hall with four boxes, twice. The follow_gap driver and the disparity_extender both weave between the boxes. The disparity_extender keeps farther away from the second one." src="../figures/past_boxes.light.svg">
</picture>

*The same hall with both methods, at 3 m/s.*

**Contents:** [The idea](#the-idea) · [In the real world](#in-the-real-world) · [Step 1: hide the nearest hit](#step-1-hide-the-nearest-hit) · [Step 2: find the widest gap](#step-2-find-the-widest-gap) · [Step 3: aim and steer](#step-3-aim-and-steer) · [Step 4: the car is wider than a beam](#step-4-the-car-is-wider-than-a-beam) · [Step 5: make the edges wider](#step-5-make-the-edges-wider) · [A version from a real car](#a-version-from-a-real-car) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

You walk through a crowded room. You do not measure the distance to every person. You see an opening and head for it, and while you walk, you keep looking for the next one.

```mermaid
flowchart LR
    S["Scan"] --> H["Leave out what<br>is too close"]
    H --> G["Pick the way<br>that is most open"]
    G --> T["Turn the wheels<br>toward it"]
    T -- "40 times per second" --> S
```

[Wall following](wall_following.md) asks how far away the wall is. This asks the opposite: where is there *nothing*?

| Method | Picks | Good for |
|---|---|---|
| `follow_gap` | The middle of the widest gap | Learning, and calm driving |
| `disparity_extender` | The farthest place that the car can reach in a straight line | Racing, and tracks with things in the way |
| `follow_gap_blaze` | The deepest part of the widest gap | Comparing with [a real car](#a-version-from-a-real-car) that drove this way |

Steps 1 to 3 build the first one, steps 4 and 5 the second.

## In the real world

- **Robots:** the *Follow the Gap Method* was published [in 2012](https://research.itu.edu.tr/en/publications/a-novel-obstacle-avoidance-algorithm-follow-the-gap-method/), for robots that drive to a goal with obstacles in between.
- **Small race cars:** a [course for cars of this size](https://f1tenth-coursekit.readthedocs.io/en/latest/assignments/labs/lab4.html) teaches it right after wall following.
- **Racing:** a team from the University of North Carolina came up with the [disparity extender](https://www.nathanotterness.com/2019/04/the-disparity-extender-algorithm-and.html) for a race in 2019.

## Step 1: hide the nearest hit

The most dangerous thing is the closest one. So the car draws a **bubble** around the nearest hit, and leaves out every beam that passes through it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/bubble_and_gap.dark.svg">
  <img alt="Three pictures of a car before a box. In the first, beams go out in all directions. In the second, a red bubble covers the nearest hit, on the box. In the third, a narrow blue wedge to the left of the bubble marks the widest gap, and an orange line leads through its middle." src="../figures/bubble_and_gap.light.svg">
</picture>

A bubble of radius $r$ around a hit at the distance $d$ hides this angle on both sides of it:

$$\beta = \arcsin\frac{r}{d}$$

With $r$ = 0.3 m and $d$ = 1 m, that is 17°. At 0.5 m, it is 37°. The closer a thing is, the more it hides.

## Step 2: find the widest gap

What is a gap? Beams that reach far, next to each other. *Far* depends on the place: 3 m is far in a narrow bend, and nothing on a long straight. So a beam counts if it reaches at least 30% as far as the farthest one.

The longest run of such beams is the gap. Here, `1` stands for a beam that counts:

```text
0 0 1 1 1 0 0 0 1 1 1 1 1 1 0 0 1 0
                └── widest ─┘
```

Sometimes two gaps are equally wide, such as on both sides of a box in the middle. If the car took the widest one each time, it could change its mind with every scan, and hit the box. So of all gaps with at least 80% of the widest one's beams, it takes the one closest to straight ahead. As soon as it begins to turn toward one of them, that one *is* closer, and the car stays with its choice.

> [!NOTE]
> *Widest* means the most beams, so the largest angle. A door 1 m wide looks wide from close by, and narrow from far away.

## Step 3: aim and steer

The car aims at the **middle** of the gap, and turns its wheels by half of the angle to it:

$$\delta = 0.5 \cdot \alpha$$

If the middle is 20° to the left, the wheels turn 10° to the left. Half is enough, because the car asks again with the next scan. As it turns, the angle shrinks, and the wheels go back to straight.

<details>
<summary>Why not aim at the farthest beam?</summary>

It is the first idea most people have. But the farthest beam often passes right beside a corner, and with the next scan another beam may be the farthest. The aim jumps, and the car swings. The setting `aim` lets you see it: with `farthest`, the wheels turn five times as much.

</details>

Then it sets the speed. The limits are the same as for wall following: [the bend and the wall ahead](wall_following.md#step-6-how-fast), and each has a switch.

## Step 4: the car is wider than a beam

A beam is as thin as a hair. The car is 30 cm wide. Where a beam just passes an edge, the car does not:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/wider_than_a_beam.dark.svg">
  <img alt="On the left, a red line passes just beside the corner of a box, and a car on that line overlaps the corner. On the right, a blue line passes with more distance, and the car on it does not touch the box." src="../figures/wider_than_a_beam.light.svg">
</picture>

The bubble hides only *one* hit, the nearest. That is often the wall beside the car, and not the box ahead that it is about to hit.

## Step 5: make the edges wider

Where does it matter that the car is wide? Only at edges, where something near ends and something far begins. In a scan, that is easy to see: from one beam to the next, the distance jumps. Such a jump is called a **disparity**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/extended_edges.dark.svg">
  <img alt="On the left, a car before a box, with red dots at both of its edges. The blue area shows where the car can go, and it stays away from the box on both sides. On the right, the distance of each beam. The measured line jumps from 1.7 m at the box to 10 m on its left. The line with wide edges stays at 1.7 m for longer on both sides, and is highest at 6 m, where the car aims." src="../figures/extended_edges.light.svg">
</picture>

1. Find all places where two neighboring beams differ by more than 0.2 m.
2. At each one, take the nearer distance $d$, and work out how many beams the car needs beside it.
3. Let so many beams on the far side count as $d$ too, unless they are shorter already.
4. Aim at the beam that is now the longest.

For step 2, half the car's width $w$ and some margin $m$ must fit beside the edge:

$$\beta = \arcsin\frac{w/2 + m}{d} \qquad \text{beams} = \frac{\beta}{0.25°}$$

At the box of the picture, $d$ is 1.7 m. With $w/2$ = 0.15 m and $m$ = 0.2 m, that is 12°, or 48 beams on each side.

Afterward, a long beam means that *the car* gets that far, and not just the light. That is why this method can simply take the farthest one.

## A version from a real car

[blaze_racer](https://github.com/airacer-ucf/blaze_racer) is a car of this size from the University of Central Florida. `follow_gap_blaze` is its gap follower with the same settings and the same names, so values can go back and forth. It gives the same steering angles and speeds as the original.

| | `follow_gap` | `follow_gap_blaze` |
|---|---|---|
| **Bubble** | 0.3 m around the nearest hit | 60 beams on each side of it, so 15° at any distance |
| **A gap** | Beams that reach 30% of the farthest | All beams outside the bubble |
| **Aims at** | The middle | Where 200 neighboring beams reach farthest on average |
| **Speed** | From the bend and the room ahead | Three speeds, by the angle of the wheels |

- **Its speeds:** `fast_speed` with the wheels up to 4°, `straights_speed` up to 8°, and `corners_speed` beyond. `speed` limits all three. Set it to 4 to drive as fast as the original.
- **It has no switches** for bends and walls, since it does not look at the room ahead.
- **Settings in beams** fit a LiDAR with 0.25° from beam to beam. With another one, they need other values.

<details>
<summary>One setting of the original is missing</summary>

`safe_threshold` is the least width of a gap. If no gap is that wide, the original takes the widest one anyway. And if one is, the widest is among them. So the result is always the widest gap, whatever the value.

</details>

## Try it

Start the simulator with `pyssarv sim`. On the **Map** tab, press **Generate** for a track 2 m wide. The driver is at the top of the **Drive** tab, and all settings are under **Tune**, `driver`.

| # | Do this | Look for |
|---|---|---|
| 1 | Choose the method `follow gap`, and press **Show** | A blue area marks the gap, a red circle the bubble, and a ring the aim. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>D</kbd>, and watch the bubble jump from wall to wall |
| 2 | Let go, and press <kbd>G</kbd> | The car drives. A lap takes about 29 seconds |
| 3 | Set `aim` to `farthest` | The ring jumps, and the car swings from side to side |
| 4 | Set `aim` back to `middle`, and `speed` to 6 | It slows down for bends. A lap takes about 13 seconds |
| 5 | Choose the method `disparity extender` | It goes on at the same speed. Now the blue area is where the car fits, and red dots mark the edges. A lap takes about 12 seconds |
| 6 | Set `speed` to 4 and `margin` to 0 | It cuts the corners, and touches the inner walls |
| 7 | Set `margin` back to 0.2, and choose `follow gap blaze` | It has only three speeds. The wheels are calm, and a lap takes about 18 seconds |
| 8 | Choose `disparity extender` and set `view` to 90. Switch [braking](../safety/emergency_braking.md) and [recovery](../safety/recovery.md) on. On the **Map** tab, load ICRA_2025 ([where to get it](../../README.md#install)) | It gets stuck in tight places, backs out, and finishes the lap |

## Fine-tuning

| Setting | The question | At first |
|---|---|---|
| [`gain`](#gain-how-hard-to-steer) | How hard to steer? | 0.5 |
| [`margin`](#margin-how-far-from-edges) | How far from edges? Only `disparity_extender` | 0.2 m |
| [`jump`](#jump-what-is-an-edge) | What is an edge? Only `disparity_extender` | 0.2 m |
| [`aim`](#aim-which-part-of-the-gap) | Which part of the gap? Only `follow_gap` | middle |
| [`depth`](#depth-what-is-a-gap) | What is a gap? Only `follow_gap` | 30% |
| [`bubble`](#bubble-how-much-to-hide) | How much to hide? Only `follow_gap` | 0.3 m |
| [`view`](#view-how-far-to-the-sides) | How far to the sides? | 180° |
| `farthest` | From where on is everything equally far? | 10 m |
| `speed`, `cornering`, and the switches | How fast? | [As for wall following](wall_following.md#speed-how-fast-at-most) |

**Clean** counts the drives without a contact, 16 s each. **Average** is the speed it really drives. **Restless** is how far the wheels turn back and forth in one second. *Tracks* are 8 generated ones, half of them 1.2 m wide and half 2 m, at a `speed` of 4 m/s. *Boxes* are 12 tracks 2.4 m wide with a box every 7 m, at 6 m/s.

### `gain`: how hard to steer?

| `gain` | 0.25 | **0.5** | 1 |
|---|---|---|---|
| Clean, `follow_gap` | 8 of 8 | 8 of 8 | 7 of 8 |
| Restless | 9° | 11° | 26° |
| Clean, `disparity_extender` | 7 of 8 | 8 of 8 | 8 of 8 |
| Restless | 7° | 16° | 36° |

- **Too low:** it runs wide in tight bends.
- **Too high:** it turns farther than it has to, and then back again.

### `margin`: how far from edges?

| `margin` | 0 m | 0.1 m | **0.2 m** | 0.4 m | 0.8 m |
|---|---|---|---|---|---|
| Clean, boxes | 4 of 12 | 6 of 12 | 12 of 12 | 12 of 12 | 9 of 12 |

- **Too low:** the car does not drive in a straight line to its aim, but in a curve. It needs some room for that. With 0, it touches a wall on 7 of the 8 tracks without boxes, too.
- **Too high:** the gaps between a box and the wall close, and it no longer sees a way through.

### `jump`: what is an edge?

| `jump` | 0.1 m | **0.2 m** | 1 m |
|---|---|---|---|
| Clean, boxes | 12 of 12 | 12 of 12 | 9 of 12 |

Too high, and it overlooks edges. Too low, and the noise of the LiDAR looks like edges.

### `aim`: which part of the gap?

| `aim` | **middle** | farthest |
|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 |
| Restless | 11° | 54° |
| Clean, boxes at 4 m/s | 12 of 12 | 2 of 12 |

`farthest` is there to see [why the edges matter](#step-4-the-car-is-wider-than-a-beam).

### `depth`: what is a gap?

| `depth` | 0% | **30%** | 60% | 80% |
|---|---|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 | 3 of 8 | 0 of 8 |
| Average | 2.8 m/s | 3.7 m/s | 2.9 m/s | 1.3 m/s |
| Restless | 66° | 11° | 20° | 18° |

- **Too low:** nearly everything is a gap, also the walls beside the car.
- **Too high:** only the farthest beams are left, and they lead past corners too closely.

### `bubble`: how much to hide?

| `bubble` | 0 m | **0.3 m** | 0.6 m | 0.9 m |
|---|---|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 |
| Restless | 11° | 11° | 43° | 63° |

It hardly matters while `depth` is 30%, because near things are no gap anyway. With both at 0, nothing tells the car where the walls are, and it fails on 7 of 8 tracks. Too large, and the aim jumps whenever another wall becomes the nearest.

### `view`: how far to the sides?

180° works on every track here. On ICRA 2025, 90° is better for the `disparity_extender`. After [recovery](../safety/recovery.md) has backed it out of a dead end, the way back is often the longest one. If it cannot see that way, it does not turn around.

### Which one to change

| What you see | What to do |
|---|---|
| It touches corners and boxes | Raise `margin`. With `follow_gap`, change to `disparity_extender` |
| It swings from side to side | Lower `gain`. With `follow_gap`, set `aim` to `middle` and lower `bubble` |
| It runs wide in bends | Raise `gain`, or lower `speed` |
| It does not go through a gap that is wide enough | Lower `margin` |
| It turns around | Lower `view` |
| It stops at a wall | Switch [recovery](../safety/recovery.md) on |

## Write your own

Both methods, without the speed limits:

```python
import math

import numpy as np

from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation


def in_front(scan):
    """The angles and distances from 90° right to 90° left."""
    ahead = np.abs(scan.angles) <= math.pi / 2
    return scan.angles[ahead], scan.ranges[ahead].clip(max=10.0)


def widest_gap(scan):
    angles, ranges = in_front(scan)
    first = best = length = 0
    for i, far in enumerate(ranges > 0.3 * ranges.max()):
        if not far:
            first = i + 1  # the next gap begins here at the earliest
        elif i + 1 - first > length:
            best, length = first, i + 1 - first
    return 0.5 * angles[best + length // 2]


def farthest_with_wide_edges(scan, half=0.35, jump=0.2):
    angles, ranges = in_front(scan)
    reach = ranges.copy()
    for i in np.flatnonzero(np.abs(np.diff(ranges)) > jump):
        near = min(ranges[i], ranges[i + 1])
        beams = math.ceil(math.asin(min(1.0, half / near)) / scan.step)
        if ranges[i] < ranges[i + 1]:  # the far side is on the left
            beside = slice(i + 1, i + 1 + beams)
        else:
            beside = slice(max(i + 1 - beams, 0), i + 1)
        reach[beside] = np.minimum(reach[beside], near)
    return 0.5 * angles[reach.argmax()]


def drive(steer, speed=2.0, seconds=20):
    sim = Simulation(generate(TrackOptions(seed=3, length=30)))
    sim.runtime.advance(0.1)
    for _ in range(round(seconds / 0.025)):  # one step per scan
        steering = steer(sim.runtime.read("scan").value)
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.025)
    return sim.state


print(drive(widest_gap).contacts)  # 0
print(drive(farthest_with_wide_edges).contacts)  # 0
```

Things to try: aim at the farthest beam without making the edges wider, or let the speed depend on the distance straight ahead.

The built-in drivers work from Python too:

```python
sim = Simulation(generate(TrackOptions(seed=3, length=30)))
driver = sim.runtime.slots["driver"]
driver.switch("disparity_extender")
driver.tune(mode="on", speed=3.0)
sim.runtime.advance(20.0)
print(sim.state.contacts)  # 0
```

The real code: [follow_gap.py](../../src/pyssarv/driver/follow_gap.py), [disparity_extender.py](../../src/pyssarv/driver/disparity_extender.py) and [follow_gap_blaze.py](../../src/pyssarv/driver/follow_gap_blaze.py). A new file in that folder adds a driver of your own, and [the page lists it](../../docs/simulator.md#add-a-driver).

## How well it works

| | `follow_gap` | `disparity_extender` | `follow_gap_blaze` | [`follow_wall`](wall_following.md), middle |
|---|---|---|---|---|
| Random tracks, 1.2 to 4 m wide, at 2 to 6 m/s | 120 of 120 without a contact | 120 of 120 | 120 of 120 | 120 of 120 |
| How much of the set speed it reaches there | 88% | 89% | 76% | 93% |
| Tracks with boxes, at 4 m/s | 12 of 12 | 12 of 12 | 2 of 12 | 8 of 12 |
| A lap of the track from *Try it*, at 6 m/s | 13.3 s | **12.0 s** | 18.5 s | 13.3 s |

The `disparity_extender` is the fastest, because the farthest place is usually on the inside of the next bend. It cuts corners by itself, as far as the car fits.

**ICRA 2025** was made to be too hard for reactive drivers, and none of these finishes a lap alone. With [recovery](../safety/recovery.md) and [emergency braking](../safety/emergency_braking.md) on, the `disparity_extender` with a `view` of 90° finished 24 of 24, from 6 places in both directions at 3 and 4 m/s, in 45 to 75 s and without a contact. With 180°, or with the other two, the car often turns around or gets stuck on the way.

## Where it fails

| Situation | Why |
|---|---|
| **Boxes,** with `follow_gap_blaze` | Its bubble covers one hit, mostly on the wall beside the car. It aims past the box as if it had no width |
| **Dead ends** | They look open until the car is inside |
| **After it was turned around** | The way back is as open as the way ahead. [Following a wall](wall_following.md) is better at this: the wall leads on |
| **Being fast** | It heads for the farthest place, and does not know what comes after it. That takes a map and a plan |

## Questions

<details>
<summary>The nearest hit is 0.6 m away, and the bubble has a radius of 0.3 m. How many beams does it hide?</summary>

$\arcsin(0.3 / 0.6) = 30°$ on each side, so 60° in all. With 0.25° from beam to beam, that is 240 beams.

</details>

<details>
<summary>An edge is 4 m away, another one 1 m. Beside which one does the car need more beams?</summary>

The near one. With 0.35 m of room, it is $\arcsin(0.35 / 1) = 20°$ against $\arcsin(0.35 / 4) = 5°$. In meters, the room is the same.

</details>

<details>
<summary>Why must a beam never get longer when the edges are made wider?</summary>

Say that a second thing stands beside the edge, and is even closer. Its beams are shorter than the edge is far away. If they got the distance of the edge, the car would no longer see that thing.

</details>

<details>
<summary>In a round room with the car in its center, what does each method do?</summary>

All beams are equally long. For `follow_gap`, everything outside the bubble is a gap, and where the bubble is depends on the noise of the LiDAR. For the `disparity_extender`, there are no edges, and it aims at whichever beam happens to be the longest. Neither has a reason to go anywhere.

</details>

<details>
<summary>Harder: the car aims at a place that it can reach in a straight line. Why does it still need a margin?</summary>

It cannot turn on the spot. To face its aim, it first drives a curve, and that curve lies beside the straight line. The faster it is, the wider the curve.

</details>

## Words

| Word | Meaning |
|---|---|
| **Beam** | One measurement of the LiDAR, in one direction |
| **Bubble** | A circle around the nearest hit that the car stays out of |
| **Disparity** | A jump in the distance from one beam to the next |
| **Gap** | Neighboring beams that reach far |
| **Gain** | A number that says how strongly to react |
| **Reactive** | Deciding only by what the sensors see right now |

**More on this method:** [this workshop](https://airacer-ucf.github.io/workshops/Obstacle-Avoidance-with-Gap-Follow/Follow-the-Gap--Reactive-Obstacle-Avoidance--Workshop/) builds it step by step, for a car of this size with ROS 2.
