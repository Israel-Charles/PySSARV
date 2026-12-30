# Potential field

Everything the car sees pushes it away, and the way ahead pulls it on. The car adds up all the pushes and the pull, and goes where the sum points.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/push_and_pull.dark.svg">
  <img alt="A car twice. Close to the left wall of a hall, a gray arrow points straight ahead, a red one to the back right, and a blue one between them, to the front right. Before a bend to the right, the red arrow points backward and to the right, and the blue one into the bend." src="../figures/push_and_pull.light.svg">
</picture>

*The red dots are the hits that push.*

**Contents:** [The idea](#the-idea) · [In the real world](#in-the-real-world) · [Step 1: every hit pushes](#step-1-every-hit-pushes) · [Step 2: the way ahead pulls](#step-2-the-way-ahead-pulls) · [Step 3: add up and steer](#step-3-add-up-and-steer) · [Step 4: when nothing is left](#step-4-when-nothing-is-left) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

Put a marble on a tilted board, and it rolls down. Now build a small hill around everything that it must not touch. The marble rolls past the hills by itself, and nobody has to plan its way.

The car does the same with imaginary forces:

```mermaid
flowchart LR
    S["Scan"] --> P["Add up the push<br>of all near hits"]
    P --> A["Add the pull<br>of the way ahead"]
    A --> T["Turn the wheels<br>to where the sum points"]
    T -- "40 times per second" --> S
```

The board with its hills is the **potential field**. It is called *artificial* because no real force acts on the car. The forces exist only in its computer.

[Following gaps](following_gaps.md) picks *one* beam or gap and forgets the rest. Here, every near hit has a say.

## In the real world

- **Robot arms and mobile robots:** Oussama Khatib described the method [in 1986](https://doi.org/10.1177/027836498600500106), so that robots could get out of the way of things while they move.
- **Its limits:** Yoram Koren and Johann Borenstein listed [four problems](https://ykoren.engin.umich.edu/wp-content/uploads/sites/122/2014/05/4-Potential-Field-Methods-and-Their-Inherent-Limitations-for-Mobile-Robot-Navigation.19853.pdf) that belong to the method itself in 1991. [Where it fails](#where-it-fails) tries out all four.

## Step 1: every hit pushes

Each hit within 2 m pushes the car straight away from itself. The closer it is, the harder it pushes: at half the distance $r$, twice as hard.

$$\text{push of one hit} = \frac{\Delta\theta}{r}$$

$\Delta\theta$ is the angle from one beam to the next, here 0.25° or 0.0044 rad. With it, the sum does not depend on how many beams the LiDAR has: with twice as many, each one counts half.

One hit hardly pushes at all. But a wall gets hundreds of them:

| What is there | At 1 m | At 0.5 m |
|---|---|---|
| One hit | 0.004 | 0.009 |
| A box 40 cm wide, straight ahead | 0.4 | 1.5 |
| A long wall beside the car | 0.8 | 1.8 |

The unit is 1/m, since an angle in radians has none.

> [!NOTE]
> The box pushes nearly *four* times as hard at half the distance. Each hit pushes twice as hard, and nearly twice as many beams hit it.

## Step 2: the way ahead pulls

If there were only pushes, the car would stop where they cancel each other, such as in the middle of a hall. Something has to pull it on.

A robot with a goal is pulled toward the goal. A car on an unknown track has none, so it is simply pulled **straight ahead**, always with the same strength of 2.5.

## Step 3: add up and steer

Forces add up like arrows, one behind the other. In numbers, that is one sum for forward ($x$) and one for left ($y$):

$$F_x = \text{pull} - \sum \frac{\Delta\theta}{r}\cos\theta \qquad F_y = -\sum \frac{\Delta\theta}{r}\sin\theta$$

Say that a long wall is 0.5 m to the left, and nothing else is near:

| | Forward | Left |
|---|---|---|
| The way ahead pulls | 2.5 | 0 |
| The wall pushes | −0.94 | −1.56 |
| **Together** | **1.56** | **−1.56** |

The wall pushes to the right, but also backward, because the car sees only the part of it that lies ahead. The sum points 45° to the right:

$$\alpha = \operatorname{atan2}(F_y, F_x) \qquad \delta = 0.5 \cdot \alpha$$

The wheels turn by half of the angle, 22.5°, just as for [following gaps](following_gaps.md#step-3-aim-and-steer). If the sum points backward, the car steers to the side, since this driver only goes forward.

The forces only decide where to go. How fast comes from [the bend and the wall ahead](wall_following.md#step-6-how-fast), and each of these limits has a switch.

## Step 4: when nothing is left

The marble has one problem: it can come to rest where it should not. For the car, that happens right before a box:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/stuck_before_a_box.dark.svg">
  <img alt="Two halls with a box. On the left, the box is straight ahead. The gray arrow forward and the red arrow backward are equally long, and the path of the car ends before the box. On the right, the box is 25 cm to the side. The blue arrow points past it, and so does the path." src="../figures/stuck_before_a_box.light.svg">
</picture>

Straight before the box, the push points exactly against the pull. Nothing says left or right, so the car creeps on until it touches the box. The walls make it worse: from farther away, they push the car toward the middle of the hall, and so right at the box.

For the marble, this place is like a saddle. A small step to the side, and it rolls on past the box. If the box in this hall is 15 cm off the middle, that is enough for the car, too. With 10 cm, it notices too late to turn.

A dead end is worse than a saddle. There it goes up on all sides, as in a hollow, and small steps do not help. Such a place is called a **local minimum**.

## Try it

Start the simulator with `pyssarv sim`. On the **Map** tab, press **Generate** for a track 2 m wide. The driver is at the top of the **Drive** tab, and all settings are under **Tune**, `driver`.

| # | Do this | Look for |
|---|---|---|
| 1 | Choose the method `potential field`, and press **Show** | Dots mark the hits that push. Three lines show the pull, the push, and both together. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>D</kbd> toward a wall, and watch the push grow |
| 2 | Let go, and press <kbd>G</kbd> | The car drives. A lap takes about 30 seconds |
| 3 | Set `speed` to 4 | A lap takes about 16 seconds |
| 4 | Set `pull` to 1 | It swings from side to side, and gets slower |
| 5 | Set `pull` to 10 | The wheels are calm. But it turns late, gets close to the walls, and has to slow down |
| 6 | Set `pull` back to 2.5. Press **Place car**, and point the car straight at a wall | It drives up to the wall and stays there |
| 7 | Switch [braking](../safety/emergency_braking.md) and [recovery](../safety/recovery.md) on, and place the car the same way again | It backs out, turns, and drives on. It may go the other way around |

## Fine-tuning

| Setting | The question | At first |
|---|---|---|
| [`pull`](#pull-how-much-to-want-ahead) | How much to want ahead? | 2.5 |
| [`reach`](#reach-which-hits-push) | Which hits push? | 2 m |
| [`gain`](#gain-how-hard-to-steer) | How hard to steer? | 0.5 |
| [`view`](#view-how-far-to-the-sides) | How far to the sides? | 180° |
| `speed`, `cornering`, and the switches | How fast? | [As for wall following](wall_following.md#speed-how-fast-at-most) |

**Clean** counts the drives without a contact, 16 s each. **Average** is the speed it really drives. **Restless** is how far the wheels turn back and forth in one second. *Tracks* are 8 generated ones, half of them 1.2 m wide and half 2 m, and *boxes* are 12 tracks 2.4 m wide with a box every 7 m. The `speed` is 4 m/s for both.

### `pull`: how much to want ahead?

Only the pull has a setting, and not the push. What matters is how the two compare.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/pulls.dark.svg">
  <img alt="The path of the car around the same track with three pulls. With pull 1, it swings between the walls. With 2.5 and with 6, it is smooth." src="../figures/pulls.light.svg">
</picture>

| `pull` | 1 | 2 | **2.5** | 5 | 10 |
|---|---|---|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 | 7 of 8 |
| Average | 2.4 m/s | 3.4 m/s | 3.6 m/s | 3.3 m/s | 2.3 m/s |
| Restless | 104° | 53° | 10° | 8° | 5° |
| Clean, boxes | 12 of 12 | | 12 of 12 | 6 of 12 | |

- **Too low:** the walls push the car back and forth between them.
- **Too high:** the car heeds the walls only when they are very close. It turns late, and does not get out of the way of boxes.

### `reach`: which hits push?

| `reach` | 0.5 m | 1 m | **2 m** | 4 m | 10 m |
|---|---|---|---|---|---|
| Clean, tracks | 7 of 8 | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 |
| Average | 3.0 m/s | 3.6 m/s | 3.6 m/s | 3.6 m/s | 3.6 m/s |
| Restless | 34° | 17° | 10° | 11° | 11° |

- **Too low:** the car notices a wall only when it is almost there, and has to turn hard.
- **Too high** hardly matters. Far hits push so little that it makes no difference whether they count.

### `gain`: how hard to steer?

| `gain` | 0.25 | **0.5** | 1 |
|---|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 | 8 of 8 |
| Average | 3.5 m/s | 3.6 m/s | 3.2 m/s |
| Restless | 8° | 10° | 56° |

A narrow hall needs a lower one. There, both walls push hard, and a small step to the side changes a lot:

| Restless, in a straight hall 0.9 m wide | 1 m/s | 2 m/s | 3 m/s | 4 m/s |
|---|---|---|---|---|
| `gain` 0.5 | 7° | 101° | 96° | 96° |
| `gain` 0.25 | 3° | 3° | 4° | 114° |

The faster the car, the sooner it starts to swing. In a hall 1.1 m wide, it is calm at all of these speeds.

### `view`: how far to the sides?

| `view` | 120° | **180°** | 270° |
|---|---|---|---|
| Clean, tracks | 8 of 8 | 8 of 8 | 8 of 8 |
| Restless | 7° | 10° | 19° |

What lies behind the car pushes it forward and to the side, although it is already past.

### Which one to change

| What you see | What to do |
|---|---|
| It swings from side to side | Raise `pull`, or lower `gain` |
| It turns late, or hits boxes | Lower `pull` |
| It swings only in narrow places | Lower `gain`, or `speed` |
| It stops before something | Switch [recovery](../safety/recovery.md) on |

## Write your own

The whole method, without the speed limits:

```python
import numpy as np

from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation


def potential_field(scan, pull=2.5, reach=2.0):
    x, y = pull, 0.0  # the way ahead pulls
    for angle, distance in zip(scan.angles, scan.ranges):
        if abs(angle) < np.pi / 2 and distance < reach:
            push = scan.step / distance
            x -= push * np.cos(angle)
            y -= push * np.sin(angle)
    return 0.5 * np.arctan2(y, max(x, 0.0))


sim = Simulation(generate(TrackOptions(seed=3, length=30)))
sim.runtime.advance(0.1)
for _ in range(800):  # 20 s, one step per scan
    steering = potential_field(sim.runtime.read("scan").value)
    sim.command(DriveCommand(2.0, steering))
    sim.runtime.advance(0.025)

print(sim.state.contacts)  # 0
```

Things to try: let the push grow with the square of the distance, or pull toward the farthest beam instead of straight ahead.

The built-in driver works from Python too:

```python
sim = Simulation(generate(TrackOptions(seed=3, length=30)))
driver = sim.runtime.slots["driver"]
driver.switch("potential_field")
driver.tune(mode="on", speed=3.0)
sim.runtime.advance(20.0)
print(sim.state.contacts)  # 0
```

The real code: [potential_field.py](../../src/pyssarv/driver/potential_field.py). A new file in that folder adds a driver of your own, and [the page lists it](../../docs/simulator.md#add-a-driver).

## How well it works

| | `potential_field` | [`follow_gap`](following_gaps.md) | [`disparity_extender`](following_gaps.md#step-5-make-the-edges-wider) |
|---|---|---|---|
| Random tracks, 1.2 to 4 m wide, at 2 to 6 m/s | 120 of 120 without a contact | 120 of 120 | 120 of 120 |
| How much of the set speed it reaches there | 87% | 88% | 89% |
| Tracks with boxes, at 4 m/s | 12 of 12 | 12 of 12 | 12 of 12 |
| A lap of the track from *Try it*, at 6 m/s | 14.3 s | 13.3 s | **12.0 s** |

It drives smoothly and stays away from everything. That also makes it the slowest of the three: the walls push it toward the middle, while a fast line touches the inside of each bend.

**ICRA 2025** is too hard for it. With [recovery](../safety/recovery.md) and [emergency braking](../safety/emergency_braking.md) on, it did not finish a lap from any of 6 places, in either direction.

## Where it fails

The four problems from 1991, tried out with this driver:

| Problem | Here |
|---|---|
| **Traps:** push and pull cancel each other | Yes, before a box or a wall [straight ahead](#step-4-when-nothing-is-left), and in dead ends. With recovery on, it gets past the box |
| **No way between things that are close together** | Not with a single door: it fits through one 0.6 m wide, twice its own width |
| **Swinging beside obstacles** | Yes, if `pull` is [too low](#pull-how-much-to-want-ahead) |
| **Swinging in narrow places** | Yes, from 2 m/s on in a hall [0.9 m wide](#gain-how-hard-to-steer) |

## Questions

<details>
<summary>The car is in the middle of a hall 2 m wide. Where does the sum point?</summary>

Straight ahead. Both walls push equally hard to the side, so that cancels. Each also pushes backward with 0.37, which leaves $2.5 - 2 \cdot 0.37 = 1.76$ of the pull.

</details>

<details>
<summary>A LiDAR has only half as many beams. Does the car drive differently?</summary>

Hardly. Half as many hits push, but $\Delta\theta$ is twice as large, so each one pushes twice as hard. Only very thin things could slip between two beams.

</details>

<details>
<summary>Why does the car not hit the box when it is a little to the side?</summary>

Say that the box is a little to the left. Then the push points backward and a little to the right, and the car turns right. Now the box is farther to the left than before, and pushes more to the right. Each small step makes the next one easier.

</details>

<details>
<summary>Harder: would a stronger pull get the car out of the trap?</summary>

No. The push grows as the car gets closer, so there is still a place where both are equal. It is only closer to the box. And with a strong pull, the car gets out of the way of the *other* boxes too late.

</details>

<details>
<summary>Harder: how could a car notice that it is in a trap?</summary>

The sum of the forces is nearly zero, or points backward. Or simply: the car stands, although the driver wants to go on. [Recovery](../safety/recovery.md) looks for the second sign, because it works with every driver.

</details>

## Words

| Word | Meaning |
|---|---|
| **Force** | A push or a pull. It has a strength and a direction |
| **Potential field** | The landscape in which the marble rolls: high where things are, low where the car should go |
| **Local minimum** | A hollow in the landscape. Every direction leads up, although there are lower places elsewhere |
| **atan2** | Gives the angle of an arrow from its two parts, for all directions |
| **Gain** | A number that says how strongly to react |
| **Reactive** | Deciding only by what the sensors see right now |
