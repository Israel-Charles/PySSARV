# Automatic emergency braking

The car watches the way ahead. When it could not stop later, it brakes now, even if the driver does not.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/with_and_without.dark.svg">
  <img alt="Two cars drive at a wall with the throttle held. One hits it at 3 m/s. The one with the assist slows down and stops 18 cm before it." src="../figures/with_and_without.light.svg">
</picture>

*Both drivers hold the throttle the whole time. Shown at half speed.*

**Contents:** [The idea](#the-idea) · [In real cars](#in-real-cars) · [Step 1: how far the car needs](#step-1-how-far-the-car-needs-to-stop) · [Step 2: how soon it gets there](#step-2-how-soon-the-car-gets-there) · [Step 3: look along the curve](#step-3-look-where-the-car-is-going) · [Step 4: brake as much as needed](#step-4-brake-as-much-as-needed) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

There is always a wall somewhere ahead, so seeing one is no reason to brake. The question is a different one:

> **Is the wall still farther away than the distance the car needs to stop?**

```mermaid
flowchart LR
    S["How long does the car<br>need to stop?"] --> Q{"Is there<br>enough time?"}
    W["How soon is it<br>at the wall?"] --> Q
    Q -- yes --> D["Leave the driver alone"]
    Q -- no --> B["Brake"]
```

The car asks this 100 times per second. Steps 1 and 2 below answer the two questions, and steps 3 and 4 make the answer better.

## In real cars

- Real cars look ahead with radar, cameras, or both. Most warn the driver first, and brake when nothing happens.
- Every new car sold in the European Union must have it [since July 2024](https://single-market-economy.ec.europa.eu/news/mandatory-drivers-assistance-systems-expected-help-save-over-25000-lives-2038-2024-07-05_en).
- Cars that warn and brake by themselves have [half as many rear-end crashes](https://www.iihs.org/research-areas/advanced-driver-assistance).
- It does not make a car drive itself. It helps for a moment, and the driver drives before, during and after. [From manual to autonomous](../README.md#from-manual-to-autonomous) has more on that.

## Step 1: how far the car needs to stop

A stop has three parts. Here they are at 3 m/s:

| Part | What happens | Distance |
|---|---|---|
| **Reaction** | Noticing and starting to brake takes 0.15 s. The car keeps its speed until then | 3 × 0.15 = **0.45 m** |
| **Braking** | The car slows down by 6.4 m/s every second | 3² / (2 × 6.4) = **0.70 m** |
| **Margin** | Some room is left at the end | **0.15 m** |
| | **Together** | **1.30 m** |

As a formula, with speed $v$, reaction time $t$, braking $a$ and margin $m$:

$$d_{\text{stop}} = v \cdot t + \frac{v^2}{2a} + m$$

<details>
<summary>Where does v² / 2a come from?</summary>

Braking from speed $v$ to 0 takes $v / a$ seconds. During that time the speed falls evenly, so on average the car drives half as fast, $v / 2$. Distance is speed times time:

$$\frac{v}{2} \cdot \frac{v}{a} = \frac{v^2}{2a}$$

</details>

The speed is squared, and that changes everything. **Twice as fast means four times the braking distance.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/stopping_distance.dark.svg">
  <img alt="Bars with the distance needed to stop: 0.4 m at 1 m/s, 1.3 m at 3 m/s, 3.9 m at 6 m/s and 6.4 m at 8 m/s. The braking part grows the fastest." src="../figures/stopping_distance.light.svg">
</picture>

> [!NOTE]
> The simulated car can brake with 8 m/s². The assist counts on 80% of that, 6.4 m/s², to have something in reserve.

## Step 2: how soon the car gets there

The LiDAR measures 1081 distances around the car, 40 times per second. Each one is a beam with a length $r$ and an angle $\theta$, where 0° is straight ahead. The angle answers two questions: how fast the car comes closer to that point, and whether it hits the point at all.

### How fast the beam gets shorter

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/one_beam.dark.svg">
  <img alt="A car drives at 3 m/s along a wall. One beam points 40 degrees to the side and is 1.40 m long. It gets shorter by 2.3 m/s, so 0.51 s are left." src="../figures/one_beam.light.svg">
</picture>

Only the part of the car's speed that points along the beam makes it shorter. That part is the **cosine**: $c = v \cdot \cos\theta$. Straight ahead it is the full speed, at 60° it is half, and at 90° nothing is left.

The beam starts at the LiDAR, but the bumper touches first, so the piece over the car, $r_{\text{car}}$, has to go. Dividing the rest by the speed gives the **time to collision** of that beam:

$$\text{TTC} = \frac{r - r_{\text{car}}}{c}$$

### How long the car needs

Step 1 has the distance the car needs. Divided by the speed, it becomes a time. The beam gets its own speed $c$ here too:

$$t_{\text{needed}} = \frac{c \cdot t + \frac{c^2}{2a}}{c} = t + \frac{c}{2a}$$

The margin is not in there, because it counts as part of the car: as if the bumper were 15 cm longer.

### Whether the car hits it at all

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/in_the_way.dark.svg">
  <img alt="A car between two walls, with a wall ahead. Only the three beams that end within a strip a little wider than the car count. The others end on the walls beside it, which the car passes." src="../figures/in_the_way.light.svg">
</picture>

The **sine** tells how far beside the car's middle the point is: $r \cdot \sin\theta$. The car is 30 cm wide, so a point more than 15 cm to the side is passed. The assist adds a side margin of 10 cm, to be careful.

### Put together

Three beams at 3 m/s:

| Beam | Beside the middle | Gets shorter by | Time to collision | Time needed | |
|---|---|---|---|---|---|
| Ahead, 2&nbsp;m | 0 m | 3.0 m/s | 0.56 s | 0.38 s | Enough time |
| Ahead, 1.4&nbsp;m | 0 m | 3.0 m/s | 0.36 s | 0.38 s | **Brake!** |
| 60° to the side, 0.7&nbsp;m | 0.61 m | 1.5 m/s | 0.35 s | 0.27 s | Not in the way |

The last one shows why the angle matters. Compared with the 0.38 s of the full speed, its 0.35 s would be a reason to brake, for a wall *beside* the car. That is a **false alarm**.

Doing this for every beam and taking the most urgent one is called *instantaneous* time to collision, or ITTC. It assumes that the car goes on exactly as it does at this instant: at the same speed, and straight on.

## Step 3: look where the car is going

Straight on is a good guess on a straight track. In a bend, there is always a wall straight ahead. These are two methods in the same bend, at the same moment:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/same_moment.dark.svg">
  <img alt="A car in a left bend. The method ittc sees the outer wall straight ahead, 0.25 s away, and brakes. The method path sees that the car's curve is free, and does not brake." src="../figures/same_moment.light.svg">
</picture>

ITTC brakes for the outer wall. But the car is turning, and will not go there. So the better question is: **if the car keeps turning like this, how far can it go until any part of its body touches something?**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/along_a_curve.dark.svg">
  <img alt="The outline of the car moves along a curve to the left, until its front right corner touches the wall ahead." src="../figures/along_a_curve.light.svg">
</picture>

1. **Find the circle.** Steered wheels make a car drive in a circle. Its radius is $R = L / \tan\delta$, with the wheelbase $L$ and the angle of the front wheels $\delta$. With 0.33 m and 10°, it is 1.9 m.
2. **Turn it around.** Seen from the car, the walls move and the car stands still. Every LiDAR point travels on a circle, until it runs into the rectangle that is the car, or misses it.
3. **Take the shortest way.** The first point to touch decides how much room there is.
4. **Do not trust one circle.** Tires slide, and wheels take time to turn. So the car checks five curves, from the one it is on now to the one the driver steers for, and takes the one with the least room.

In the simulator this method is called `path`, and the one from step 2 `ittc`. `path` is used unless you choose the other one.

## Step 4: brake as much as needed

Slamming on the brakes and letting go again would be a rough ride. Instead, the formula from step 1 is turned around. It then says how fast the car may be with the room it has:

$$v_{\text{safe}} = \sqrt{2a \cdot (\text{room} - m - v \cdot t)}$$

The assist does not let the driver go faster than that.

| Room | Speed now | Safe speed | The driver asks for 3 m/s |
|---|---|---|---|
| 2.0 m | 3.0 m/s | 4.2 m/s | and gets it |
| 1.0 m | 2.7 m/s | 2.4 m/s | and gets 2.4 |
| 0.4 m | 1.3 m/s | 0.8 m/s | and gets 0.8 |
| 0.15 m | 0 m/s | 0 m/s | and gets nothing |

This makes the falling line in the first picture. The car also stays there while the throttle is held. When the driver steers to where there is room, the safe speed rises, and the car drives on.

> [!IMPORTANT]
> Reversing is never limited. A driver must always be able to get out.

## Try it

Start the simulator with `pyssarv sim`. The assists are at the top of the **Drive** tab.

| # | Do this | Look for |
|---|---|---|
| 1 | At *Braking*, press **Show**, then hold <kbd>W</kbd> until the car hits a wall | A blue lane in front of the car grows with the speed: this is the distance needed to stop. Near the wall it turns red, and the readings say *would be braking* |
| 2 | Press <kbd>R</kbd> to go back to the start, <kbd>B</kbd> to switch it on, and hold <kbd>W</kbd> again | The car stops about 17 cm before the wall, and waits there. Leave with <kbd>S</kbd> |
| 3 | Set the strength to 50 and do the same | The car hits the wall, but at about half the speed |
| 4 | Set it back to 100. Under **Tune**, `brake_assist`, set `reaction` to 0 | It brakes too late and touches the wall. The brakes do need time to work, even if the assist believes otherwise |
| 5 | Set `reaction` back to 0.15. Under **Tune**, `physics`, set `grip` to 0.3 | The floor is ice. The assist counts on brakes the tires cannot deliver, and the car slides into the wall |
| 6 | Now set `braking` of the `brake_assist` to 35 | It expects less, starts earlier, and stops in time |
| 7 | Set `grip` to 0.9 and `braking` to 80. Under **Map**, set the width to 1.2 and press **Generate**. Under **Tune**, choose the method `ittc`, and drive around | It slows down in bends, where a wall is straight ahead. Switch to `path`, and it does not |
| 8 | Back to `ittc`, set `side_margin` to 1 | The strip in front of the car now reaches the walls beside it, and the car is held back almost everywhere |

<details>
<summary>What do experiments 4 to 6 have in common?</summary>

The assist never measures its reaction time or the grip of the floor. It **assumes** them. If the assumption is too good, it brakes too late. If it is too careful, it brakes too early and gets in the way. Real cars have the same problem in rain and snow.

</details>

## Fine-tuning

Each setting answers a question that the assist cannot answer by itself. They are under **Tune**, `brake_assist`, where the page writes `side_margin` as *side margin*.

| Setting | The question | At first |
|---|---|---|
| [`braking`](#braking-how-strong-are-the-brakes) | How strong are the brakes? | 80% |
| [`reaction`](#reaction-how-long-until-they-work) | How long until they work? | 0.15 s |
| [`margin`](#margin-how-much-room-to-leave) | How much room to leave ahead? | 0.15 m |
| [`side_margin`](#side_margin-how-close-is-still-in-the-way) | How close beside the car is still in the way? | 0.10 m for `ittc`, 0.05 m for `path` |
| [`brake_below`](#brake_below-a-fixed-time) | Only `ittc`: a fixed time instead? | 0, which means no |
| `strength`, `priority` | How much may the assist change, and who has the last word? | [All assists have these](../README.md#an-assist-advises) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/settings.dark.svg">
  <img alt="Speed on the way to a wall for three values of braking, reaction and margin. A lower braking starts earlier and is gentler, but stops at the same place. Without reaction time the car hits the wall. The margin moves the place where it stops." src="../figures/settings.light.svg">
</picture>

*Straight at a wall at 3 m/s with the throttle held. Orange brakes later, green earlier. Blue is how it is set at first.*

### `braking`: how strong are the brakes?

At its best, this car loses 8 m/s of speed every second: 8 m/s². The percentage is the share of that the assist **counts on**. It does not make the brakes any stronger or weaker. It is what the assist believes about them, the $a$ in all the formulas. On a bike with worn brakes, you squeeze them earlier. This setting tells the assist how worn they are.

From 3 m/s:

| `braking` | Counts on | Braking distance, $v^2 / 2a$ | Time needed in `ittc`, $t + v / 2a$ | Slows down from, before the wall | Slows down by |
|---|---|---|---|---|---|
| 100% | 8.0 m/s² | 0.56 m | 0.34 s | 1.1 m | 6.6 m/s² |
| **80%** | 6.4 m/s² | 0.70 m | 0.38 s | 1.2 m | 5.5 m/s² |
| 50% | 4.0 m/s² | 1.13 m | 0.53 s | 1.6 m | 3.7 m/s² |
| 35% | 2.8 m/s² | 1.61 m | 0.69 s | 2.1 m | 2.7 m/s² |

- **Lower** means that it expects weak brakes. It starts earlier, and then brakes only as hard as it has to. **Higher** means that it trusts them, waits longer, and brakes harder.
- **It stops at the same place** each time, 17 cm before the wall. Only the way there changes.
- **In `ittc`** it decides which time to collision is too short. With weak brakes the car needs more time, so it already brakes at 0.69 s instead of 0.38 s.
- **The floor sets the limit.** Tires hold about `grip` × 9.81 m/s². With a grip of 0.9 that is 8.8, more than the brakes can do. With 0.3 it is only 2.9, which is 37% of 8. This is why experiment 6 stops with 35%, and experiment 5 crashes with 80%.
- **Why not 100%?** Then nothing is left if the floor is a little worse than expected, or if the tires also have to steer.

### `reaction`: how long until they work?

The LiDAR, the program and the motor all take a moment. Until then, the car goes on at full speed. At 3 m/s, 0.1 s is 30 cm.

- **Too low:** it brakes too late. At 0, the car still hits the wall at 0.6 m/s.
- **Too high:** it brakes earlier and more gently than it has to. At 0.3 s, it slows down from 1.7 m before the wall instead of 1.2 m.

### `margin`: how much room to leave?

This moves the place where the car stops: 7 cm before the wall with a margin of 0.05 m, 17 cm with 0.15 m, and 52 cm with 0.5 m. It also makes up for small mistakes, such as a LiDAR that is 1 cm off.

### `side_margin`: how close is still in the way?

The strip that counts is the car and this much on both sides. The page draws it in front of the car for `ittc`. A narrow strip misses walls the car turns into. A wide one brakes for walls the car passes. Here for `ittc` on tracks 1.2 m wide, at 3 m/s:

| `side_margin` | 0 | 0.05 m | **0.10 m** | 0.20 m | 0.50 m |
|---|---|---|---|---|---|
| Time spent braking for nothing | 17% | 22% | 29% | 40% | 93% |
| Crashes out of 40 | 16 | 10 | 5 | 1 | 0 |

`path` follows the curve of the car, so it needs less.

### `brake_below`: a fixed time

With 0, `ittc` works out the time the car needs. Any other value replaces that: at 0.5, it brakes when the time to collision is below half a second, whatever the speed. That is the simplest form of ITTC, and [the questions](#questions) show what is wrong with it.

### Which one to change

| What you see | What to do |
|---|---|
| It brakes hard at the last moment, or hits the wall | Lower `braking`, or raise `reaction` |
| It brakes much too early, but stops well | Raise `braking`, as far as the floor allows |
| It stops too close to the wall, or too far from it | Change `margin` |
| It brakes for walls it would pass | Lower `side_margin`, or use `path` |
| It scrapes along walls, or clips corners | Raise `side_margin` |
| It says *braking* and still hits hard | Check that `strength` is 100 |

> [!TIP]
> Change one setting at a time, and repeat the same drive: <kbd>R</kbd>, then hold <kbd>W</kbd>. Under **Tune**, *Save as preset* keeps a good set.

## Write your own

This is an emergency brake with ITTC, as in step 2. The car drives straight at the first bend of a track, once without brakes and once with them.

```python
import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation

car = CarSpecs()
bumper = car.corners()[0, 0] - car.lidar_forward  # from the LiDAR to the front, 0.17 m


def time_needed(speed, reaction=0.15, braking=6.4):
    return reaction + speed / (2 * braking)


def spare_time(scan, speed, margin=0.15, side_margin=0.10):
    """Seconds left before the car has to brake, for the most urgent beam."""
    cos, sin = np.cos(scan.angles), np.abs(np.sin(scan.angles))
    ahead, beside = scan.ranges * cos, scan.ranges * sin
    counts = (ahead > bumper) & (beside < car.width / 2 + side_margin)
    r, cos, sin = scan.ranges[counts], cos[counts], sin[counts]
    over_car = np.minimum((bumper + margin) / cos, car.width / 2 / np.maximum(sin, 1e-6))
    closing = speed * cos
    return np.min((r - over_car) / closing - time_needed(closing), initial=np.inf)


def drive(with_brakes):
    sim = Simulation(generate(TrackOptions(seed=7)))
    sim.runtime.advance(0.1)
    stopping = False
    for _ in range(240):  # 6 seconds, one step per scan
        scan, speed = sim.runtime.read("scan").value, max(sim.state.speed, 0.01)
        if with_brakes and spare_time(scan, speed) < 0:
            stopping = True  # and stay on the brakes
        sim.command(DriveCommand(speed=0.0 if stopping else 3.0, steering=0.0))
        sim.runtime.advance(0.025)
    return sim.state


print(drive(with_brakes=False).contacts > 0)  # True, it hit a wall
print(drive(with_brakes=True).contacts)  # 0
```

It stops 80 cm before the wall. Once it brakes, it stays on the brakes, and they are better than it expects. Let it change its mind, with `stopping = spare_time(scan, speed) < 0` in place of the `if`, and it stops at 15 cm.

The built-in assists work with your own program too:

```python
sim = Simulation(generate(TrackOptions(seed=7)))
sim.runtime.slots["brake_assist"].tune(mode="on")
for _ in range(240):
    sim.command(DriveCommand(speed=3.0, steering=0.0))
    sim.runtime.advance(0.025)
print(sim.state.contacts)  # 0
```

The real code is short as well: [ittc.py](../../src/pyssarv/assist/braking/ittc.py), [path.py](../../src/pyssarv/assist/braking/path.py), and [arcs.py](../../src/pyssarv/assist/arcs.py) for the curves. A new file in that folder adds a method of your own, and the page lists it.

## How well it works

Measured in the simulator, on ICRA 2025 and on 8 generated tracks for each of the others. A program drives well along the middle, so every braking is a false alarm. For the crashes, it stops steering at a random moment and keeps the throttle down, 40 times per row.

| Track | Method | Time spent braking for nothing | Mean speed | Crashes out of 40 |
|---|---|---|---|---|
| **ICRA 2025, 3 m/s** | none | | 2.8 m/s | 40 |
| | `ittc` | 19% | 2.6 m/s | 2 |
| | `path` | 2% | 2.7 m/s | 0 |
| **2 m wide, 3 m/s** | none | | 2.8 m/s | 40 |
| | `ittc` | 0% | 2.8 m/s | 1 |
| | `path` | 0% | 2.8 m/s | 0 |
| **1.2 m wide, 3 m/s** | none | | 2.8 m/s | 40 |
| | `ittc` | 29% | 2.7 m/s | 5 |
| | `path` | 0% | 2.8 m/s | 0 |
| **2 m wide, up to 6 m/s** | none | | 4.2 m/s | 40 |
| | `ittc` | 28% | 4.2 m/s | 0 |
| | `path` | 15% | 4.2 m/s | 2 |

- `ittc` slows down in bends, and misses walls the car turns into. Those crashes are soft: below 1 m/s on average.
- `path` leaves a good driver alone at 3 m/s, and still prevents every crash. At 6 m/s the tires slide, and it missed 2 of 40.
- **No method is best at everything.** Fewer false alarms and fewer crashes pull in opposite directions, and someone has to choose. The [side margin](#side_margin-how-close-is-still-in-the-way) shows it best.

The strength decides how hard a crash is. At 3 m/s, straight at a wall:

| Strength | 0% | 30% | 60% | 90% | 100% |
|---|---|---|---|---|---|
| Speed at the wall | 3.0 m/s | 2.2 m/s | 1.3 m/s | 0.3 m/s | stops before it |

## Where it fails

| Situation | Why |
|---|---|
| **Sliding tires** | The car does not follow the curve it was expected to follow |
| **Steering into a wall that is close** | No brake is quick enough. The car can already be closer than its stopping distance. [Help with steering](steering_assist.md) prevents that |
| **Leaving a wall with `ittc`** | It does not know where the car steers. When the car is within 1 cm of a wall, reverse first |
| **Less grip than assumed** | It brakes too late, as in experiment 5 |
| **Reversing** | The LiDAR sees 270°, not what is straight behind, so the assist does not try |
| **Things the LiDAR misses** | It sees one flat slice of the world. On a real car, glass and anything lower or higher than the beams stay unseen |
| **Strength below 100%** | The driver still gets a part of the speed, so a crash gets softer but still happens |

## Questions

<details>
<summary>The car needs 0.76 m to stop from 2 m/s. Does it need twice as much from 4 m/s?</summary>

More: 0.60 + 1.25 + 0.15 = 2.00 m, which is 2.6 times as much. The reaction part doubles, the braking part is four times as long, and the margin stays the same.

</details>

<details>
<summary>Why not simply brake when the time to collision is below half a second?</summary>

Because half a second is too much when slow and too little when fast. At 1 m/s the car needs 0.23 s, so it would brake too early. At 8 m/s it needs 0.78 s, so it would brake too late, and hits the wall at 2.4 m/s. To try it, set `brake_below` of the method `ittc` to 0.5.

</details>

<details>
<summary>What goes wrong if the part of the beam over the car is not taken away?</summary>

The wall seems 17 cm farther away than it is from the bumper. That is more than the whole margin of 15 cm, so the car touches the wall.

</details>

<details>
<summary>Harder: a track is 1.2 m wide, and the middle of a bend has a radius of 1.5 m. How fast can a car go there with <code>ittc</code>?</summary>

The outer wall is a circle with a radius of 1.5 + 0.6 = 2.1 m. The strip that counts reaches 0.25 m beside the middle of the car: half the car, and the side margin. Its outer edge is 1.75 m from the center of the bend. With Pythagoras, the wall is

$$\sqrt{2.1^2 - 1.75^2} = 1.16 \text{ m}$$

ahead of the rear axle. The bumper is 0.44 m ahead of it, so 0.72 m are left. The car may go as fast as it can stop within that: $0.15v + v^2 / 12.8 + 0.15 = 0.72$, which gives about **1.9 m/s**. The tires could go faster, and `path` lets them.

</details>

## Words

| Word | Meaning |
|---|---|
| **Assist** | Something that helps whoever drives, without driving itself |
| **Beam** | One of the LiDAR's distance measurements |
| **False alarm** | Braking when nothing would have happened |
| **Grip** | How well the tires hold on to the floor. 0.9 is a good floor, 0.3 is like ice |
| **ITTC** | Instantaneous time to collision: how long until a crash if speed and direction stay as they are |
| **LiDAR** | A sensor that measures distances with laser light |
| **Margin** | Room left on purpose |
| **Reaction time** | From the moment something happens until the car starts to respond |
| **Wheelbase** | The distance between the front and rear axles |

**More on ITTC:** the F1TENTH course teaches this method on real cars of this size. The [AiRacer workshop](https://airacer-ucf.github.io/workshops/Simulation-and-AEB-Systems/AEB-Systems) goes through it with ROS code.
