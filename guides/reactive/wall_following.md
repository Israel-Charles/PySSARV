# Following a wall

The car drives by itself. All it does is keep the right distance to a wall, and that is enough to get around a track it has never seen.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/four_sides.dark.svg">
  <img alt="The same track four times. The car follows the left wall, the right wall, the middle, and the inside of each bend." src="../figures/four_sides.light.svg">
</picture>

*One lap at 3 m/s with each of the four settings, 30 cm from the wall.*

**Contents:** [The idea](#the-idea) · [In the real world](#in-the-real-world) · [Step 1: measure with two beams](#step-1-measure-with-two-beams) · [Step 2: look ahead](#step-2-look-ahead) · [Step 3: from distance to steering](#step-3-from-distance-to-steering) · [Step 4: use the whole scan](#step-4-use-the-whole-scan) · [Step 5: choose a side](#step-5-choose-a-side) · [Step 6: how fast](#step-6-how-fast) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

Imagine a dark hallway. You put one hand on the wall and walk. When the wall gets farther away, you turn toward it, and when it gets closer, you turn away. You reach the other end without ever seeing the hallway.

```mermaid
flowchart LR
    M["Measure the<br>distance to the wall"] --> C["Compare it with<br>the wanted one"]
    C --> S["Turn the wheels<br>toward the right place"]
    S --> D["The car moves"]
    D -- "40 times per second" --> M
```

This is a **feedback loop**: measure, compare, correct, and again. A thermostat does the same with the temperature. The car needs no map, no plan and no memory. An algorithm that only reacts to what it sees right now is called **reactive**.

There are two methods to try:

| Method | Looks at | Good for |
|---|---|---|
| `follow_wall_pid` | Two beams of the LiDAR | Learning. It is short, and shows what each part does |
| `follow_wall` | The whole scan | Driving. It sees corners earlier, and steers more calmly |

Steps 1 to 3 build the first one, and steps 4 to 6 turn it into the second.

## In the real world

- **Mazes:** keep one hand on the wall, and you get out of [any maze whose walls are all connected](https://en.wikipedia.org/wiki/Maze-solving_algorithm#Hand-on-wall_rule). It may not be the shortest way.
- **Robots:** the Create 3, a robot for learning from the maker of the Roomba vacuum cleaners, has [wall following built in](https://iroboteducation.github.io/create3_docs/api/wall-follow/), for its left or its right side.
- **Small race cars:** a [course for cars of this size](https://f1tenth-coursekit.readthedocs.io/en/latest/assignments/labs/lab3.html) teaches it early on, with the two beams of step 1.

## Step 1: measure with two beams

One beam straight to the side is not enough. If the car is turned, that beam hits the wall at a slant and comes back too long. A second beam, 50° farther to the front, solves this:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/two_beams.dark.svg">
  <img alt="A car beside a wall, turned away from it by 15 degrees. The beam to the side is 1.04 m long, and the one 50 degrees ahead of it 2.37 m. The real distance is 1.00 m. At a place 0.7 m ahead, it will be 1.18 m." src="../figures/two_beams.light.svg">
</picture>

Together, the two lengths give the angle $\alpha$ between the car and the wall, and then the real distance $D$:

$$\alpha = \arctan\frac{a \cos\theta - b}{a \sin\theta} \qquad D = b \cos\alpha$$

$b$ is the beam to the side, $a$ the one ahead of it, and $\theta$ the 50° between them. With the numbers of the picture:

$$\alpha = \arctan\frac{2.37 \cdot 0.64 - 1.04}{2.37 \cdot 0.77} = 15° \qquad D = 1.04 \cdot 0.97 = 1.00 \text{ m}$$

A positive $\alpha$ means that the car is on its way away from the wall.

<details>
<summary>Where does the formula for α come from?</summary>

Put the car at 0, with $x$ to the front and $y$ to the side of the wall. The side beam ends at the point $(0, b)$. The other one ends at $(a \sin\theta, a \cos\theta)$. The wall is the line through both points.

From the first point to the second, it goes $a \sin\theta$ forward and $a \cos\theta - b$ to the side. Side divided by forward is the slope of the wall, and the slope is the tangent of its angle.

</details>

## Step 2: look ahead

At 4 m/s, the car moves 10 cm between two scans. Its wheels need time to turn, too. If it steers by where it is *now*, it is always late, and swings past the right place.

So it steers by where it *will be*. If it goes on straight for a distance $L$, the wall will be this far away:

$$D_{\text{ahead}} = D + L \sin\alpha$$

In the picture, that is $1.00 + 0.7 \cdot 0.26 = 1.18$ m.

How far should it look? The faster the car, the farther. That is why the setting is a time: 0.35 s is 0.7 m at 2 m/s, and 1.4 m at 4 m/s. It never looks less than 0.6 m ahead.

## Step 3: from distance to steering

The **error** $e$ is how far off the car will be: the distance ahead less the wanted one. The simplest rule is to steer in proportion to it. Twice as far off, twice as much steering:

$$\delta = k_p \cdot e$$

With $k_p = 1$, a car that will be 0.1 m too far away turns its wheels by 0.1 rad, about 6°, toward the wall.

This is the **P** of a **PID controller**, the most common controller there is. The other two letters stand for two more things to react to:

$$\delta = k_p \cdot e + k_i \cdot \int e \, dt + k_d \cdot \frac{de}{dt}$$

| Part | Asks | On a bicycle |
|---|---|---|
| **P**, proportional | How far off am I **now**? | You are left of your lane, so you steer right |
| **I**, integral | How far off have I been **so far**? | The wind has pushed you for a while, so you lean against it |
| **D**, derivative | How fast is it **changing**? | You are coming back quickly already, so you ease off |

Here is what the settings do to a car that starts 1.25 m from the wall and should be at 0.5 m, at 4 m/s:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/following_settings.dark.svg">
  <img alt="The distance to the wall over 5 seconds. With a look-ahead of 0.35 s and kp 1, the car reaches 0.5 m in one second and stays there. Without looking ahead, or with a kp of 0.3, it first swings past to 0.4 m. With a look-ahead of 1 s it takes 3 seconds. With a kp of 4 it swings back and forth for ever." src="../figures/following_settings.light.svg">
</picture>

*Blue is how it is set at first.*

> [!IMPORTANT]
> Here, $k_i$ and $k_d$ are 0 at first. Looking ahead already does the work of D: both react to how fast the wall comes closer. D works that out from two distances measured one after the other, and those are never exact. Looking ahead uses the angle, which is much calmer.

<details>
<summary>Why is D so nervous?</summary>

The LiDAR may be off by 1 cm. The next scan comes 0.025 s later. If only the error of the LiDAR changes, that looks like a wall that moves at $0.01 / 0.025 = 0.4$ m/s. With a $k_d$ of 0.1, the wheels jump by 0.04 rad, more than 2°, although nothing has happened. And that 40 times per second.

</details>

## Step 4: use the whole scan

Two beams see two points of the wall. What is in between, or ahead, they do not know:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/square_corner.dark.svg">
  <img alt="A car that follows its left wall, in a corner to the right. The two beams only hit the straight wall beside it. The whole scan shows that the left wall goes around the corner and is also ahead." src="../figures/square_corner.light.svg">
</picture>

*The ring is the place ahead. On the right, the red line leads from there to the nearest part of the left wall, and that is the one in front.*

So `follow_wall` replaces the two beams with a question: **how far is the place ahead from the nearest part of the wall?** It checks all 1081 beams, so a corner, a bulge and a box on the track all count.

But which beams hit the left wall, and which the right one? A track has a way through, and there the distance jumps:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/opening.dark.svg">
  <img alt="On the left, a car before a bend to the right, with the hits on the left wall in blue and those on the right wall in green. A dashed red line between them marks the opening. On the right, the distance of each beam. Along the left wall it rises to 4.4 m, then jumps down to 1.8 m, where the right wall begins." src="../figures/opening.light.svg">
</picture>

1. Begin at the nearest hit on the side to follow.
2. Go along the wall, beam by beam, toward the front.
3. Where the distance jumps, the wall ends, if the car fits between there and the other wall. It needs 0.6 m.

A box close to the wall leaves less than that beside it. So it counts as a part of the wall, and the car drives around it.

<details>
<summary>And if there is no such jump?</summary>

In a wide bend, the walls may hide nothing from each other. Then the way leads to where the LiDAR sees farthest.

</details>

<details>
<summary>What if the wall is far away?</summary>

A big error would mean a lot of steering, and the car would drive in circles in the middle of a hall. So it heads for a wall that is far away at an angle of 45° at most.

</details>

## Step 5: choose a side

| `side` | The error is | What it is like |
|---|---|---|
| `left` | the room on the left, less the wanted distance | A hand on the left wall |
| `right` | the wanted distance, less the room on the right | A hand on the right wall |
| `middle` | half the difference between left and right | The safest place, as far as possible from both |
| `inside` | as in the middle, but shifted to the inner wall of the next bend | The shortest way |

*Room* is measured from the side of the car. A positive error means steering to the left.

If the wanted distance does not fit, because the track is too narrow, the car stays in the middle. The switch `never_past_middle` turns that off. Then it keeps the distance, even if that leads across the middle and into the other wall.

`inside` needs to know where the next bend goes. The opening of step 4 tells it: if the way through is on the left, so is the bend. The farther to the side it is, the closer the car gets to that wall.

## Step 6: how fast

It drives at the speed you set, unless one of these is lower:

| Limit | Formula | Example | Its switch |
|---|---|---|---|
| **The bend.** [The tires must hold the car](../safety/steering_assist.md#step-1-where-a-steering-angle-leads) on a circle of radius $R$ | $v = \sqrt{6 \cdot R}$ | Wheels at 10°: $R$ = 1.9 m, 3.4 m/s | `slow_in_bends` |
| **The wall ahead.** It must be able to stop 0.4 m before it | $v = \sqrt{2 \cdot 4 \cdot (d - 0.4)}$ | 2 m of room: 3.6 m/s | `slow_at_walls` |

The second one never goes below 0.3 m/s. A driver who stands still has given up, but one who creeps shows that it still wants to go on. This is how [recovery](../safety/recovery.md) knows that it has to help.

Both limits are on at first. With both off, the car drives at the speed you set, whatever comes.

## Try it

Start the simulator with `pyssarv sim`. On the **Map** tab, press **Generate** for a track 2 m wide. The driver is at the top of the **Drive** tab.

| # | Do this | Look for |
|---|---|---|
| 1 | Press **Show** | The car stands still. A ring marks the place ahead, the left wall gets a blue edge, and a line leads to its nearest part. Drive with <kbd>W</kbd> <kbd>A</kbd> <kbd>D</kbd>, and they come along |
| 2 | Let go, and press <kbd>G</kbd> | The car drives. *Driven by* says *follow wall*. A lap takes about 31 seconds, and *Laps* counts them |
| 3 | Hold <kbd>D</kbd> for a moment, then let go | You take over at once, and the car slows down. When you let go, it returns to its wall |
| 4 | Set `side` to `right`, then `middle`, then `inside` | It changes sides without stopping. With `middle` and `inside`, both walls get a blue edge |
| 5 | Set `speed` to 6 | It is only that fast on straights, and goes down to about 3 m/s in bends |
| 6 | Set `speed` to 2, `side` to `left` and `distance` to 0.05 | It scrapes along the wall. The LiDAR and the wheels are not exact enough for 5 cm |
| 7 | Set `distance` back to 0.5, choose the method `follow wall pid`, and press <kbd>R</kbd> | Now there are only two beams. It still gets around, but the wheels are more restless |
| 8 | Under **Tune**, `driver`, set `kp` to 5 | The wheels swing from side to side, and so does the car |
| 9 | Set `kp` to 0.2 | It steers too little, and runs into the wall in the first tight bend |
| 10 | Set `kp` to 1. Choose `follow wall` and `middle`. On the **Map** tab, load ICRA_2025 ([where to get it](../../README.md#install)) | After about 25 seconds, it drives into a pocket beside a hairpin, and gets stuck. Press <kbd>X</kbd> for [recovery](../safety/recovery.md): it backs out, and goes on |

## Fine-tuning

The main settings and the switches are on the **Drive** tab, and all of them are under **Tune**, `driver`.

| Setting | The question | At first |
|---|---|---|
| [`side`](#side-which-way-around) | Which way around? | left |
| [`speed`](#speed-how-fast-at-most) | How fast at most? | 2 m/s |
| [`distance`](#distance-how-close-to-the-wall) | How close to the wall? | 0.5 m |
| [`never_past_middle`](#never_past_middle-may-it-cross-the-middle) | May it cross the middle? | On, so no |
| [`look_ahead`](#look_ahead-how-far-to-look) | How far to look? | 0.35 s |
| [`kp`](#kp-how-hard-to-steer) | How hard to steer? | 1 rad/m |
| [`cornering`](#cornering-how-well-do-the-tires-hold) | How well do the tires hold? | 6 m/s² |
| [`slow_in_bends`, `slow_at_walls`](#slow_in_bends-and-slow_at_walls-what-does-it-slow-down-for) | What does it slow down for? | Both on |
| [`beams`, `ki`, `kd`](#beams-ki-and-kd-only-in-follow_wall_pid) | Only in `follow_wall_pid` | 50°, 0, 0 |

The tables below come from 8 generated tracks, half of them 1.2 m wide and half 2 m, for 16 s each. Unless they say otherwise, the car follows the left wall, and `speed` is 4 m/s. **Clean** counts the tracks without a contact. **Average** is the speed it really drives. **Restless** is how far the wheels turn back and forth in one second.

### `side`: which way around?

| `side` | **left** | right | middle | inside |
|---|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 |
| Average | 3.8 m/s | 3.8 m/s | 3.8 m/s | 3.9 m/s |
| Restless | 28° | 27° | 17° | 22° |
| One lap of the track from *Try it*, at 6 m/s | 14.1 s | 13.1 s | 13.3 s | **12.6 s** |

- **`middle`** is the calmest, since it is the average of both walls.
- **`inside`** is the fastest, as it has the shortest way.
- **`left`** and **`right`** depend on the track. Around a loop to the left, the left wall is the shorter one.

### `speed`: how fast at most?

| `speed` | **2 m/s** | 4 m/s | 6 m/s |
|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 8 of 8 |
| Average | 2.0 m/s | 3.8 m/s | 4.3 m/s |

Above 6 m/s, little changes on these tracks. The next bend is always too close.

### `distance`: how close to the wall?

| `distance` | 0.2 m | **0.5 m** | 0.8 m |
|---|---|---|---|
| Clean | 4 of 8 | 8 of 8 | 8 of 8 |
| Average | 3.2 m/s | 3.8 m/s | 3.8 m/s |

- **Too low:** nothing is left for mistakes. The faster the car, the bigger they are.
- **Too high:** it does no harm, as long as `never_past_middle` is on.

### `never_past_middle`: may it cross the middle?

| At 6 m/s | 0.5 m | 0.8 m | 1.2 m |
|---|---|---|---|
| Clean, **on** | 8 of 8 | 8 of 8 | 8 of 8 |
| Clean, off | 8 of 8 | 4 of 8 | 4 of 8 |

The four that fail are the narrow tracks. They are 1.2 m wide, and the car 0.3 m. So 0.9 m of room is left, and at 0.8 m from one wall, it scrapes along the other.

Switch it off to drive on the far side of a wide track, such as 1.2 m from the left wall where there are 2 m.

### `look_ahead`: how far to look?

| `look_ahead` | 0.2 s | **0.35 s** | 0.7 s |
|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 3 of 8 |
| Average | 3.5 m/s | 3.8 m/s | 3.3 m/s |
| Restless | 22° | 28° | 76° |

- **Too low:** it notices bends late, and has to steer hard and slow down.
- **Too high:** the place ahead is behind the bend, or in the other wall. The car cuts corners. At 4 m/s, 0.7 s is 2.8 m.

### `kp`: how hard to steer?

| `kp` | 0.5 | **1** | 2 | 4 |
|---|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 8 of 8 | 8 of 8 |
| Average | 3.5 m/s | 3.8 m/s | 3.8 m/s | 3.4 m/s |
| Restless | 13° | 28° | 60° | 154° |

- **Too low:** calm, but it runs wide in bends.
- **Too high:** it corrects too much, then has to correct that, and never comes to rest.

### `cornering`: how well do the tires hold?

| `cornering` | 3 m/s² | **6 m/s²** | 9 m/s² |
|---|---|---|---|
| Average | 3.4 m/s | 3.8 m/s | 3.8 m/s |

With a `grip` of 0.9, this floor holds 8.8 m/s² at most. On a slippery one, set it to about 7 times the `grip`, or the car slides out of the bend.

### `slow_in_bends` and `slow_at_walls`: what does it slow down for?

| At 6 m/s | **Both on** | Only for walls | Only in bends | Both off |
|---|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 8 of 8 | 0 of 8 |
| Average | 4.3 m/s | 4.4 m/s | 4.6 m/s | 5.2 m/s |

- **One of them is enough here.** Before a bend there is a wall ahead, so either limit slows the car down.
- **With both off,** it is too fast for the bends and hits a wall on every track. At 4 m/s, it still gets around all 8.
- **They stand in for each other only in part.** At 4 m/s in a dead end, the car hits the wall at 0.7 m/s. With `slow_at_walls` off, it is 2.3 m/s.

The [braking assist](../safety/emergency_braking.md) can do their work: with both switches off and the assist on, the car got around all 8 tracks at 6 m/s without a contact.

### `beams`, `ki` and `kd`: only in `follow_wall_pid`

| `beams` | 30° | **50°** | 70° |
|---|---|---|---|
| Clean | 8 of 8 | 8 of 8 | 4 of 8 |
| Restless | 138° | 74° | 37° |

Close together, small errors of the LiDAR become big errors of the angle. Far apart, the front beam looks far down the track, and often hits something else than the wall beside the car.

| | **`ki` = 0, `kd` = 0** | `ki` = 0.5 | `ki` = 3 | `kd` = 0.05 | `kd` = 0.15 |
|---|---|---|---|---|---|
| Off by, on average | 8 cm | 7 cm | 8 cm | 8 cm | 8 cm |
| Average speed | 3.5 m/s | 3.5 m/s | 3.5 m/s | 3.4 m/s | 3.0 m/s |
| Restless | 74° | 72° | 80° | 257° | 520° |

- **`ki`** helps a little in long bends, where the car is off to the same side for a while. Too much of it is still pushing after the bend has ended.
- **`kd`** makes the wheels shake, [as step 3 explains](#step-3-from-distance-to-steering). On a real car, that also wears out the steering motor.

### Which one to change

| What you see | What to do |
|---|---|
| It swings from side to side | Lower `kp`. If that does not help, raise `look_ahead` a little |
| It runs wide in bends | Raise `kp`, or lower `speed` |
| It cuts corners and touches the inner wall | Lower `look_ahead`, or raise `distance` |
| It scrapes along the wall | Raise `distance` |
| It slides | Lower `cornering`, and check that `slow_in_bends` is on |
| It drives into walls ahead at full speed | Switch `slow_at_walls` on |
| It scrapes along the wall that it does not follow | Switch `never_past_middle` on, or lower `distance` |
| The wheels shake | Set `kd` to 0 |
| It turns into a side road | Follow the other side, or the middle |
| It stops at a wall | Switch [recovery](../safety/recovery.md) on |

> [!TIP]
> Tune at the speed you want to drive. Begin with `kp`: raise it until the car swings, then take half of that. Change one setting at a time.

## Write your own

This is steps 1 to 3 with P only, at a constant speed:

```python
import math

import numpy as np

from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation

theta = math.radians(50)


def beam(scan, angle):
    """How far it is in one direction. 0 is ahead, and positive is to the left."""
    middle = round((angle - scan.first_angle) / scan.step)
    return np.median(scan.ranges[middle - 5 : middle + 6])


def follow_left_wall(scan, wanted=0.65, look_ahead=0.7, kp=1.0):
    b = beam(scan, math.pi / 2)
    a = beam(scan, math.pi / 2 - theta)
    alpha = math.atan2(a * math.cos(theta) - b, a * math.sin(theta))
    distance = b * math.cos(alpha) + look_ahead * math.sin(alpha)
    return kp * (distance - wanted)


def drive(steer, speed=2.0, seconds=20):
    sim = Simulation(generate(TrackOptions(seed=3, length=30)))
    sim.runtime.advance(0.1)
    for _ in range(round(seconds / 0.025)):  # one step per scan
        steering = steer(sim.runtime.read("scan").value)
        sim.command(DriveCommand(speed, steering))
        sim.runtime.advance(0.025)
    return sim.state


print(drive(lambda scan: 0.0).contacts > 0)  # True, it hit a wall
print(drive(follow_left_wall).contacts)  # 0
```

`beam` takes the middle value of 11 neighbors, so that one bad beam does no harm. The wanted distance is measured from the LiDAR here, so 0.65 m leaves 0.5 m beside the car.

Things to try: make it follow the right wall, let `look_ahead` grow with the speed, or slow down in bends.

The built-in drivers work from Python too:

```python
sim = Simulation(generate(TrackOptions(seed=3, length=30)))
driver = sim.runtime.slots["driver"]
driver.tune(mode="on", side="middle", speed=3.0)
sim.runtime.advance(20.0)
print(sim.state.contacts)  # 0
```

The real code: [follow_wall_pid.py](../../src/pyssarv/driver/follow_wall_pid.py) and [follow_wall.py](../../src/pyssarv/driver/follow_wall.py). A new file in that folder adds a driver of your own, and [the page lists it](../../docs/simulator.md#add-a-driver).

## How well it works

| | `follow_wall` | `follow_wall_pid` |
|---|---|---|
| Random tracks, 1.2 to 4 m wide, at 2 to 6 m/s | 120 of 120 without a contact | 120 of 120 |
| How much of the set speed it reaches there | 93% | 88% |
| Square corners toward the followed wall | Gets around | Gets around |
| Square corners away from it | Gets around | Drives into the wall |
| Deep doorways in the followed wall, 0.9 to 1.2 m wide | Passes them | Turns into them |
| A box of 30 cm on the track, in many places | 59 of 60 passed | 38 of 45 passed |

**ICRA 2025** was made to be too hard for reactive drivers. On its own, `follow_wall` does not finish a lap: it gets stuck in a pocket beside a hairpin. With [recovery](../safety/recovery.md) and [emergency braking](../safety/emergency_braking.md) switched on, it gets around. These are laps from up to 6 places on the track, in both directions, with each of the four sides:

| `speed` | Laps finished | Contacts | Time for a lap |
|---|---|---|---|
| 2 m/s | 40 of 40 | 0 | 52 to 62 s |
| 3 m/s | 40 of 40 | 0 | 37 to 42 s |
| 4 m/s | 40 of 40 | 0 | 32 to 37 s |

> [!NOTE]
> The assists do not know who drives. They were made for a person who makes mistakes, and they work the same for a program.

## Where it fails

| Situation | Why |
|---|---|
| **A pocket beside a hairpin** | It looks like the way on until the car is inside. Only backing up helps |
| **A side road as wide as the track, in the followed wall** | The hand stays on the wall, so the car goes in. `middle`, `inside` and the other side pass by |
| **A box in the middle of a wide hall** | With as much room behind it as beside it, it looks like the inner corner of a bend. With `inside`, the car may drive around it, and back to where it came from |
| **Very little distance** | Below 0.2 m, it touches the wall now and then, and the more so the faster it is |
| **After it was turned around** | It drives the lap in the wrong direction. It has no idea that there is a right one |
| **Being fast** | It never uses the whole width of the track to make a bend wider, and does not know what comes after the next one. That takes a map and a plan |

## Questions

<details>
<summary>The side beam says 1.0 m, and the one 50° ahead of it 1.56 m. How is the car turned?</summary>

$a \cos\theta = 1.56 \cdot 0.64 = 1.0$ m, the same as $b$. So $\alpha = 0$: the car is parallel to the wall, 1.0 m away.

</details>

<details>
<summary>The car is exactly at the wanted distance, but turned toward the wall. What does P do without looking ahead, and what with it?</summary>

Without it, the error is 0, so it does nothing, and the car goes on toward the wall. It only steers once it is too close. With it, the place ahead is already too close, so it steers away at once.

</details>

<details>
<summary>Why does the car slow down for a bend, although it only knows how far the wheels are turned?</summary>

The angle of the wheels gives the radius of the circle, $R = L / \tan\delta$, and the radius gives the highest speed. So the more it has to steer, the slower it goes. Since it looks ahead, it begins to steer before the bend, and to slow down as well.

</details>

<details>
<summary>In a loop to the left, which side is the shortest way around?</summary>

The left one, since it is the inner wall. On a track 2 m wide, the inner wall is 1 m from the middle, and a lap along it is $2\pi \cdot 1 = 6.3$ m shorter. Bends to the other side make no difference to this: every loop turns around exactly once in total.

</details>

<details>
<summary>Harder: with <code>inside</code>, why does the car not get all the way to the inner wall in an S-shaped bend?</summary>

The next bend goes to the other side, and the opening moves there while the car is still in the first one. It takes about 0.3 s to change sides, so that the car does not jerk. Between two short bends, it stays near the middle.

</details>

## Words

| Word | Meaning |
|---|---|
| **Error** | How far something is from where it should be |
| **Feedback loop** | Measuring, comparing and correcting, over and over |
| **Gain** | A number that says how strongly to react, such as `kp` |
| **LiDAR** | A sensor that measures distances with laser light |
| **Look-ahead** | How far in front of the car it plans |
| **PID controller** | Reacts to the error now, so far, and to how fast it changes |
| **Reactive** | Deciding only by what the sensors see right now |
| **Scan** | One turn of the LiDAR: 1081 distances, 40 times per second |

**More on this method:** [this workshop](https://airacer-ucf.github.io/workshops/PID-and-Wall-Following/PID_Controller_%26_Wall_Following_Technique_-_Workshop/) builds it with two beams, step by step, for a car of this size with ROS 2.
