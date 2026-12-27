# Automatic emergency braking

The car watches the way ahead. When it could not stop later, it brakes now, even if the driver does not.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/with_and_without.dark.svg">
  <img alt="Two cars drive at a wall with the throttle held. One hits it at 3 m/s. The one with the assist slows down and stops 18 cm before it." src="figures/with_and_without.light.svg">
</picture>

*Both drivers hold the throttle the whole time. Shown at half speed.*

**Contents:** [The idea](#the-idea) · [In real cars](#in-real-cars) · [Step 1: how far the car needs](#step-1-how-far-the-car-needs-to-stop) · [Step 2: how far the wall is](#step-2-how-far-away-the-wall-is) · [Step 3: look along the curve](#step-3-look-where-the-car-is-going) · [Step 4: brake as much as needed](#step-4-brake-as-much-as-needed) · [Try it](#try-it) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

There is always a wall somewhere ahead, so seeing one is no reason to brake. The question is a different one:

> **Is the wall still farther away than the distance the car needs to stop?**

```mermaid
flowchart LR
    S["How far does the car<br>need to stop?"] --> Q{"Is there<br>enough room?"}
    W["How much room<br>is ahead?"] --> Q
    Q -- yes --> D["Leave the driver alone"]
    Q -- no --> B["Brake"]
```

The car asks this 100 times per second. Steps 1 and 2 below answer the two questions, and steps 3 and 4 make the answer better.

## In real cars

- Real cars look ahead with radar, cameras, or both. Most warn the driver first, and brake when nothing happens.
- Every new car sold in the European Union must have it [since July 2024](https://single-market-economy.ec.europa.eu/news/mandatory-drivers-assistance-systems-expected-help-save-over-25000-lives-2038-2024-07-05_en).
- Cars that warn and brake by themselves have [half as many rear-end crashes](https://www.iihs.org/research-areas/advanced-driver-assistance).
- It does not make a car drive itself. It helps for a moment, and the driver drives before, during and after. [From manual to autonomous](README.md#from-manual-to-autonomous) has more on that.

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
  <source media="(prefers-color-scheme: dark)" srcset="figures/stopping_distance.dark.svg">
  <img alt="Bars with the distance needed to stop: 0.4 m at 1 m/s, 1.3 m at 3 m/s, 3.9 m at 6 m/s and 6.4 m at 8 m/s. The braking part grows the fastest." src="figures/stopping_distance.light.svg">
</picture>

> [!NOTE]
> The simulated car can brake with 8 m/s². The assist counts on 80% of that, 6.4 m/s², to have something in reserve.

## Step 2: how far away the wall is

The LiDAR measures 1081 distances around the car, 40 times per second. Each one is a beam. As the car drives, the beams ahead get shorter, and a crash is when one of them has no length left.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/one_beam.dark.svg">
  <img alt="A car drives at 3 m/s along a wall. One beam points 40 degrees to the side and is 1.40 m long. It gets shorter by 2.3 m/s, so 0.51 s are left." src="figures/one_beam.light.svg">
</picture>

Two details matter:

- **Only a part of the speed counts.** A beam straight ahead gets shorter as fast as the car drives. A beam to the side hardly changes. In between, it is the speed times the cosine of the angle.
- **The car is not a point.** The beam starts at the LiDAR, but the bumper touches first. The piece over the car itself has to go.

Dividing what is left of the beam by how fast it shrinks gives the **time to collision** of that beam:

$$\text{TTC} = \frac{r - r_{\text{car}}}{v \cdot \cos\theta}$$

Do this for every beam that points ahead, and take the smallest. This is called *instantaneous* time to collision, or ITTC, because it assumes that the car goes on exactly as it does at this instant: at the same speed, and straight on.

Now compare it with the time the car needs, which is the distance from step 1 divided by the speed. At 3 m/s that is 1.30 / 3 = 0.43 s.

| Beam | Length left | Gets shorter by | Time to collision | More than 0.43 s? |
|---|---|---|---|---|
| Straight ahead, to a wall 2 m away | 1.83 m | 3.0 m/s | 0.61 s | Yes, all good |
| 60° to the side, to a wall 0.7 m away | 0.53 m | 1.5 m/s | 0.35 s | **No, brake!** |

The second wall is *beside* the car, which would have passed it. Braking for it is a **false alarm**.

## Step 3: look where the car is going

False alarms are worst in bends and narrow places. These are the two methods in the same bend, at the same moment:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/same_moment.dark.svg">
  <img alt="A car in a left bend. The method ittc sees the outer wall in 0.18 s and brakes. The method path sees that the car's curve is free, and does not brake." src="figures/same_moment.light.svg">
</picture>

ITTC acts as if the car went straight on into the outer wall. But the car is turning. So the better question is: **if the car keeps turning like this, how far can it go until any part of its body touches something?**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/along_a_curve.dark.svg">
  <img alt="The outline of the car moves along a curve to the left, until its front right corner touches the wall ahead." src="figures/along_a_curve.light.svg">
</picture>

1. **Find the circle.** Steered wheels make a car drive in a circle. Its radius is $R = L / \tan\delta$, with the wheelbase $L$ and the angle of the front wheels $\delta$. With 0.33 m and 10°, it is 1.9 m.
2. **Turn it around.** Seen from the car, the walls move and the car stands still. Every LiDAR point travels on a circle, until it runs into the rectangle that is the car, or misses it.
3. **Take the shortest way.** The first point to touch decides how much room there is.
4. **Do not trust one circle.** Tires slide, and wheels take time to turn. So the car checks five curves, from the one it is on now to the one the driver steers for, and takes the one with the least room.

In the simulator this method is called `path`, and the one from step 2 `ittc`.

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
| 1 | Press **Show**, then hold <kbd>W</kbd> until the car hits a wall | A blue lane in front of the car grows with the speed: this is the distance needed to stop. Near the wall it turns red, and the readings say *would brake* |
| 2 | Press <kbd>R</kbd> to go back to the start, <kbd>B</kbd> to switch it on, and hold <kbd>W</kbd> again | The car stops about 17 cm before the wall, and waits there. Leave with <kbd>S</kbd> |
| 3 | Set the strength to 50 and do the same | The car hits the wall, but at about half the speed |
| 4 | Set it back to 100. Under **Tune**, `brake_assist`, set `reaction` to 0 | It brakes too late and touches the wall. The brakes do need time to work, even if the assist believes otherwise |
| 5 | Set `reaction` back to 0.15. Under **Tune**, `physics`, set `grip` to 0.3 | The floor is ice. The assist counts on brakes the tires cannot deliver, and the car slides into the wall |
| 6 | Now set `braking` of the `brake_assist` to 35 | It expects less, starts earlier, and stops in time |
| 7 | Set `grip` to 0.9 and `braking` to 80. Under **Map**, set the width to 1.2 and press **Generate**. Under **Tune**, choose the method `ittc` | The car brakes all the time and stays near 2 m/s, though the way is free. Switch to `path`, and it drives 3 m/s |

<details>
<summary>What do experiments 4 to 6 have in common?</summary>

The assist never measures its reaction time or the grip of the floor. It **assumes** them. If the assumption is too good, it brakes too late. If it is too careful, it brakes too early and gets in the way. Real cars have the same problem in rain and snow.

</details>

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


def time_to_collision(scan, speed):
    toward = np.cos(scan.angles)  # 1 straight ahead, 0 to the side
    ahead = toward > 0.01
    toward, across = toward[ahead], np.abs(np.sin(scan.angles[ahead]))
    over_car = np.minimum(bumper / toward, car.width / 2 / np.maximum(across, 1e-6))
    return np.min((scan.ranges[ahead] - over_car) / (speed * toward))


def time_needed(speed, reaction=0.15, braking=6.4, margin=0.15):
    return (speed * reaction + speed**2 / (2 * braking) + margin) / speed


def drive(with_brakes):
    sim = Simulation(generate(TrackOptions(seed=7)))
    sim.runtime.advance(0.1)
    stopping = False
    for _ in range(240):  # 6 seconds, one step per scan
        scan, speed = sim.runtime.read("scan").value, max(sim.state.speed, 0.01)
        if with_brakes and time_to_collision(scan, speed) < time_needed(speed):
            stopping = True  # and stay on the brakes
        sim.command(DriveCommand(speed=0.0 if stopping else 3.0, steering=0.0))
        sim.runtime.advance(0.025)
    return sim.state


print(drive(with_brakes=False).contacts > 0)  # True, it hit a wall
print(drive(with_brakes=True).contacts)  # 0
```

It stops 2 m before the wall ahead, much too early, because of a wall beside it. That is the false alarm from step 2. The built-in assist does better, and works with your own program too:

```python
sim = Simulation(generate(TrackOptions(seed=7)))
sim.runtime.slots["brake_assist"].tune(mode="on")
for _ in range(240):
    sim.command(DriveCommand(speed=3.0, steering=0.0))
    sim.runtime.advance(0.025)
print(sim.state.contacts)  # 0
```

The real code is short as well: [ittc.py](../src/pyssarv/assist/braking/ittc.py), [path.py](../src/pyssarv/assist/braking/path.py), and [arcs.py](../src/pyssarv/assist/arcs.py) for the curves. A new file in that folder adds a method of your own, and the page lists it.

## How well it works

Measured in the simulator on 8 generated tracks. A program drives well along the middle, so every braking is a false alarm. For the crashes, it stops steering at a random moment and keeps the throttle down, 40 times per row.

| Track | Method | Time spent braking for nothing | Mean speed | Crashes out of 40 |
|---|---|---|---|---|
| **2 m wide, 3 m/s** | none | | 2.8 m/s | 40 |
| | `ittc` | 15% | 2.8 m/s | 0 |
| | `path` | 0% | 2.8 m/s | 0 |
| **1.2 m wide, 3 m/s** | none | | 2.8 m/s | 40 |
| | `ittc` | 100% | 1.9 m/s | 0 |
| | `path` | 0% | 2.8 m/s | 0 |
| **2 m wide, up to 6 m/s** | none | | 4.2 m/s | 40 |
| | `ittc` | 99% | 3.0 m/s | 0 |
| | `path` | 15% | 4.2 m/s | 2 |

- `ittc` never crashed, but it is a speed limit more than an emergency brake.
- `path` leaves a good driver alone at 3 m/s and still prevents every crash. At 6 m/s the tires slide, and it missed 2 of 40.
- **No method is best at everything.** Fewer false alarms and fewer crashes pull in opposite directions, and someone has to choose.

The strength decides how hard a crash is. At 3 m/s, straight at a wall:

| Strength | 0% | 30% | 60% | 90% | 100% |
|---|---|---|---|---|---|
| Speed at the wall | 3.0 m/s | 2.2 m/s | 1.3 m/s | 0.3 m/s | stops before it |

## Where it fails

| Situation | Why |
|---|---|
| **Sliding tires** | The car does not follow the curve it was expected to follow |
| **Steering into a wall that is close** | No brake is quick enough. The car can already be closer than its stopping distance |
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

Because half a second is too much when slow and too little when fast. At 1 m/s the car needs 0.38 s, so it would brake too early. At 8 m/s it needs 0.79 s, so it would brake too late. The setting `brake_below` of the method `ittc` does exactly this, to try it.

</details>

<details>
<summary>What goes wrong if the part of the beam over the car is not taken away?</summary>

The wall seems 17 cm farther away than it is from the bumper. That is more than the whole margin of 15 cm, so the car touches the wall.

</details>

<details>
<summary>Harder: on a straight track 1.2 m wide, how fast can a car in the middle go with <code>ittc</code>?</summary>

The beam at 45° is the one to look at. The wall is 0.6 m to the side, and the side of the car 0.15 m, so 0.45 m are left sideways. Along the beam that is 0.45 / sin 45° = 0.64 m, and it gets shorter by $v \cdot \cos 45°$. The time to collision is 0.64 / (0.71 $v$) = 0.90 / $v$, as if a wall were 0.90 m straight ahead.

The car may go as fast as it can stop within 0.90 m: $0.15v + v^2 / 12.8 + 0.15 = 0.90$, which gives about **2.3 m/s**. In bends the walls come closer to straight ahead, so the mean speed in the table is lower.

</details>

## Words

| Word | Meaning |
|---|---|
| **Assist** | Something that helps whoever drives, without driving itself |
| **Beam** | One of the LiDAR's distance measurements |
| **False alarm** | Braking when nothing would have happened |
| **ITTC** | Instantaneous time to collision: how long until a crash if speed and direction stay as they are |
| **LiDAR** | A sensor that measures distances with laser light |
| **Margin** | Room left on purpose |
| **Reaction time** | From the moment something happens until the car starts to respond |
| **Wheelbase** | The distance between the front and rear axles |

**More on ITTC:** the F1TENTH course teaches this method on real cars of this size. The [AiRacer workshop](https://airacer-ucf.github.io/workshops/Simulation-and-AEB-Systems/AEB-Systems) goes through it with ROS code.
