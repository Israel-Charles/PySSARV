# Steering assistance

The car watches where the driver's steering leads. When there would soon be no way out, it turns the wheels. Otherwise it leaves them alone.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/bend_with_and_without.dark.svg">
  <img alt="Two cars drive into the same bend. The one without the assist goes straight on into the wall. The one with the assist follows the bend, 15 cm from the outer wall." src="../figures/bend_with_and_without.light.svg">
</picture>

*Neither driver steers. Both ask for 2 m/s, straight on, the whole time.*

**Contents:** [The idea](#the-idea) · [In real cars](#in-real-cars) · [Step 1: where an angle leads](#step-1-where-a-steering-angle-leads) · [Step 2: try them all](#step-2-try-them-all) · [Step 3: think two moves ahead](#step-3-think-two-moves-ahead) · [Step 4: when nothing is good](#step-4-when-nothing-is-good) · [Step 5: follow a line](#step-5-follow-a-line-instead) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

Driving close to a wall is no mistake. Fast drivers do it all the time. It becomes one when nothing the driver does next can prevent a crash:

> **If the driver goes on like this for a moment longer, is there still a way out?**

```mermaid
flowchart LR
    A["Where does the<br>driver's steering lead?"] --> Q{"Is there a way<br>out from there?"}
    Q -- yes --> D["Leave the driver alone"]
    Q -- no --> S["Steer as little<br>as needed"]
```

There are two methods, and they know the way in different ways:

| Method | Needs | Keeps the car |
|---|---|---|
| `walls` | Only the LiDAR | Away from everything the LiDAR sees |
| `line` | A map with a line on it, and where the car is on that map | Near the line |

Steps 1 to 4 build `walls`, and step 5 builds `line`.

## In real cars

- Real cars look for the painted lines of their lane with a camera. A race track for small cars has walls instead.
- There are two kinds. **Lane departure warning** beeps or shakes the wheel. **Lane keeping** also steers.
- Every new car sold in the European Union must have lane keeping [since July 2024](https://single-market-economy.ec.europa.eu/news/mandatory-drivers-assistance-systems-expected-help-save-over-25000-lives-2038-2024-07-05_en).
- Even a warning helps. Crashes of the kind it is made for, such as leaving the road, [go down by 11%](https://iihs.org/media/290e24fd-a8ab-4f07-9d92-737b909a4b5e/HvQHjw/Topics/ADVANCED%20DRIVER%20ASSISTANCE/IIHS-HLDI-CA-benefits.pdf), and those with injuries by 21%.
- But only [about half of the cars](https://www.iihs.org/research-areas/advanced-driver-assistance) that have such a system were found with it switched on.

The last one is the reason for the most important rule of this page: **an assist that bothers good drivers gets switched off.** So it has to do as little as possible.

## Step 1: where a steering angle leads

A car whose front wheels are turned drives in a circle. The more they are turned, the smaller it is:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/circles.dark.svg">
  <img alt="On the left, circles by steering angle: a radius of 3.8 m at 5 degrees, 1.9 m at 10 degrees and 0.7 m at 24 degrees. On the right, the tightest circles the floor allows: 1.5 m at 3 m/s, 2.7 m at 4 m/s and 4.2 m at 5 m/s." src="../figures/circles.light.svg">
</picture>

$$R = \frac{L}{\tan\delta}$$

$R$ is the radius, $L$ the wheelbase of 0.33 m, and $\delta$ the angle of the front wheels. This car can turn them by 24°.

<details>
<summary>Where does R = L / tan δ come from?</summary>

A wheel rolls forward, not sideways. So the center of the circle is on the line through both rear wheels, and also on a line at a right angle to the front wheels. The rear axle, the front axle and that center make a triangle with a right angle at the rear axle. Its sides are $L$ and $R$, and the angle at the center is $\delta$. In such a triangle, $\tan\delta = L / R$.

</details>

**The floor has a say too.** Turning pushes the car outward, and the tires have to hold it. The push grows with the square of the speed:

$$a = \frac{v^2}{R}$$

The assist allows 6 m/s². So the faster the car is, the less it may steer:

| Speed | Tightest circle, $v^2 / 6$ | The wheels may turn up to |
|---|---|---|
| 1 m/s | 0.7 m, which is all the wheels can do | 24° |
| 2 m/s | 0.7 m | 24° |
| 3 m/s | 1.5 m | 12° |
| 5 m/s | 4.2 m | 5° |
| 8 m/s | 10.7 m | 2° |

> [!IMPORTANT]
> At high speed, steering can do very little. That is why this assist works best together with [emergency braking](emergency_braking.md).

## Step 2: try them all

Now the car can do something that a person cannot: try 21 steering angles in less than a thousandth of a second, without moving. For each one, it works out [how far its body gets](emergency_braking.md#step-3-look-where-the-car-is-going) before it touches a wall.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/fan.dark.svg">
  <img alt="A car in front of a bend to the right, with 21 curves that fan out from it. 15 of them end at the outer wall. 6 are free for 1.3 m. The one closest to straight on needs 12 degrees." src="../figures/fan.light.svg">
</picture>

*The red curves end 15 cm before the wall, since that much room is always kept.*

Which of the free ones is the best? The one with the most room would be a natural choice, but then the car would keep steering toward the middle of the track, and the driver would only watch. The assist takes **the one closest to what the driver asks for**.

## Step 3: think two moves ahead

A bend is not one circle. Before it, a good driver goes straight, although straight on ends at a wall. The method of step 2 would already grab the wheel there.

So the car plans two moves. The first one is what the driver does now, for 0.2 s. The second one is the best of 11 curves from there.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/two_moves.dark.svg">
  <img alt="Two moments before a bend, with the car drawn dashed where it will be 0.2 s later. In the first, three curves from the dashed place are free, so the driver is left alone. In the second, all of them end at the wall, so it is time to steer." src="../figures/two_moves.light.svg">
</picture>

Is any of them free? Then the driver can still make it, and the assist does nothing. If not, it tries the 21 angles as a first move, begins with the one closest to the driver's, and takes the first that has a way out.

This is how much of the time each version steers for a driver **who needs no help**:

| | One move | Two moves |
|---|---|---|
| ICRA 2025, 3 m/s | 25% | **3%** |
| ICRA 2025, up to 5 m/s | 54% | **9%** |
| 1.2 m wide, 3 m/s | 35% | **0%** |
| 1.2 m wide, up to 5 m/s | 68% | **11%** |

For a driver who never steers, the two are about equally good. The second move only takes away the bother.

## Step 4: when nothing is good

| Situation | What it does |
|---|---|
| **The track is too narrow** for 15 cm on both sides | It accepts 5 cm |
| **No angle has a way out** | It takes the one that goes on for longest. Braking has to do the rest |
| **The car is already too close** to a wall | It only considers angles that lead away. 5 cm too close is 3°, 10 cm is 6°, so it is gentle |
| **Between two close walls** | It aims for the middle |

## Step 5: follow a line instead

If the car knows a line to drive along, and where it is, it does not need to search. It picks a point on the line a little ahead, and steers so that its circle goes through that point. This is called **pure pursuit**, like a dog that runs after a rabbit.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/pure_pursuit.dark.svg">
  <img alt="A car below a line. It aims at a point on the line that is 1.0 m away and 0.40 m to the side. An arc leads from the rear axle to that point, and needs a steering angle of 14 degrees." src="../figures/pure_pursuit.light.svg">
</picture>

$$\delta = \arctan\frac{2 \cdot L \cdot y}{d^2}$$

$d$ is how far away the point is, and $y$ is how far to the side.

<details>
<summary>Where does the formula come from?</summary>

The circle starts at the car and has its center straight to the side, at a distance of $R$. The point $(x, y)$ is on it, so with Pythagoras:

$$x^2 + (R - y)^2 = R^2$$

Multiplied out, $R^2$ falls away on both sides, and $x^2 + y^2 = 2Ry$ is left. The left side is $d^2$, so $R = d^2 / 2y$. Step 1 turns that radius into a steering angle.

</details>

The driver may still choose where to be, up to 20 cm from the line on both sides. Only when the steering leads farther out, the assist aims at the edge of that corridor.

> [!IMPORTANT]
> Make the corridor 0 cm wide, and the car follows the line all by itself. The driver only decides how fast. This is the step from assisted to autonomous: the same method, with nothing left to the driver.

The generated tracks come with a line in the middle. That is a safe line, but not the fastest one.

## Try it

Start the simulator with `pyssarv sim`. On the **Map** tab, press **Generate** for a track 2 m wide. The assists are on the **Drive** tab.

| # | Do this | Look for |
|---|---|---|
| 1 | At *Steering*, press **Show**. Hold <kbd>W</kbd>, and do not steer | Before the first bend, a red line shows where your way ends, and a blue lane the way out. The readings say *would be steering right*. After 2 seconds, the car hits the wall |
| 2 | Press <kbd>R</kbd> to go back, <kbd>L</kbd> to switch it on, and hold <kbd>W</kbd> again | The car drives around the track by itself. In the tightest bends it brushes the wall, since they are too tight for 3 m/s |
| 3 | Press <kbd>B</kbd> to add braking, <kbd>R</kbd>, and hold <kbd>W</kbd> | It slows down before those bends, and touches nothing |
| 4 | Switch braking off with <kbd>B</kbd>. Hold <kbd>W</kbd> and <kbd>A</kbd> | You steer into the left wall all the time, and the car drives along it, less than 20 cm away |
| 5 | Under **Tune**, `steer_assist`, set `distance` to 0.3 and do the same | It stays about twice as far away |
| 6 | Set `distance` back to 0.15, and the strength to 50. Hold only <kbd>W</kbd> | It steers half as much as it wants to, and the car hits the wall |
| 7 | Strength back to 100. Under **Tune**, choose the method `line`. Hold <kbd>W</kbd>, and swing with <kbd>A</kbd> and <kbd>D</kbd> | The line appears on the floor. You can swing around it, but not get far from it |
| 8 | Set `distance` to 0 and hold only <kbd>W</kbd> | The car follows the line. One lap takes 20 seconds |
| 9 | Set `look_ahead` to 1 | It aims 3 m ahead, and cuts the corners by up to 60 cm |
| 10 | On the **Map** tab, load ICRA_2025 ([where to get it](../../README.md#install)) | The Drive tab says *Cannot help: this map has no line*. `walls` works there too, up to [the first hairpin](#where-it-fails) |

<details>
<summary>Why is it hard to hit a wall in experiment 7, although <code>line</code> knows no walls?</summary>

The line keeps 1 m from both walls. The car may be 20 cm beside the line, and is 15 cm wide on each side of its middle. That leaves 65 cm. The walls never enter into it: with a chair on the line, the car would drive into the chair.

</details>

## Fine-tuning

The settings are under **Tune**, `steer_assist`. Each method has its own.

| Method | Setting | The question | At first |
|---|---|---|---|
| `walls` | [`distance`](#distance-of-walls-how-much-room-to-keep) | How much room to keep from the walls? | 0.15 m |
| | [`look_ahead`](#look_ahead-of-walls-how-far-must-the-way-out-be-free) | How far must the way out be free? | 0.5 s |
| `line` | [`distance`](#distance-of-line-how-far-may-the-driver-go) | How far may the driver go from the line? | 0.2 m |
| | [`look_ahead`](#look_ahead-of-line-how-far-ahead-to-aim) | How far ahead to aim? | 0.35 s |
| Both | [`cornering`](#cornering-how-well-do-the-tires-hold) | How well do the tires hold? | 6 m/s² |
| | [`strength`, `priority`](../README.md#an-assist-advises) | How much may it change, and who has the last word? | 100%, 3 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/steering_settings.dark.svg">
  <img alt="The distance over 5 seconds for a driver who keeps steering to the left. With walls, the car settles about 8, 18 and 33 cm from the wall for a distance of 0.05, 0.15 and 0.3 m, and touches the wall with 0.05 m. With line, it settles at 0, 20 and 50 cm from the line." src="../figures/steering_settings.light.svg">
</picture>

*The driver steers 6° to the left all the time, at 2 m/s. Blue is how it is set at first.*

The tables below come from 20 drives of 8 s each. For `walls` they are on ICRA 2025 and on tracks 1.2 m wide, and for `line` on tracks 1.2 m and 2 m wide. **Contacts** adds up three careless drivers: one who never steers, and two who swing from side to side at 3 and 5 m/s. **Bothers** is how much of the time it steers for a good driver, at up to 5 m/s.

### `distance` of `walls`: how much room to keep?

| `distance` | 0.05 m | **0.15 m** | 0.30 m |
|---|---|---|---|
| Contacts | 99 | 32 | 20 |
| Bothers | 8% | 10% | 13% |

- **Too low:** nothing is left for mistakes. The LiDAR is up to 1 cm off, the wheels need time to turn, and the tires slide a little.
- **Too high:** it holds the driver back from the edges of the track, which the fastest way around needs. Where there is not enough room, it accepts 5 cm anyway.

### `look_ahead` of `walls`: how far must the way out be free?

It is a time, so the distance grows with the speed: 0.5 s is 1 m at 2 m/s, and 2.5 m at 5 m/s. It is never less than 0.6 m.

| `look_ahead` | 0.25 s | **0.5 s** | 1.0 s |
|---|---|---|---|
| Contacts | 32 | 32 | 19 |
| Bothers | 2% | 10% | 26% |

- **Low** waits until the last moment, and then steers hard.
- **High** steers early. But two moves cannot describe a long way with several bends, so it sees dead ends where there are none. With 1.0 s, it even steered the good driver into a wall 5 times.

### `distance` of `line`: how far may the driver go?

Half the width of the corridor. For one track width, the most that makes sense is

$$\frac{\text{track width}}{2} - 0.15 \text{ m} - \text{some reserve}$$

For 1.2 m that is 0.45 m less a reserve. With 0.4 m there, the careless drivers hit the walls 101 times. With 0.2 m it was 6 times, and with 0.1 m never.

### `look_ahead` of `line`: how far ahead to aim?

Here with a `distance` of 0, for all drivers together:

| `look_ahead` | 0.1 s | **0.35 s** | 1.0 s |
|---|---|---|---|
| Contacts | 5 | 0 | 159 |
| What it does | Chases a point right in front of it, and turns the wheels back and forth | | Goes straight for a point behind the bend, over whatever is in between |

On a bicycle it is the same: look at the front wheel and you wobble, look too far ahead and you cut the corner.

### `cornering`: how well do the tires hold?

The $a$ from step 1. With a `grip` of 0.9, this floor holds 0.9 × 9.81 = 8.8 m/s² at most, and braking needs a share of that too.

| `cornering` | 3 m/s² | **6 m/s²** | 9 m/s² |
|---|---|---|---|
| Contacts | 46 | 32 | 28 |
| Bothers | 15% | 10% | 4% |

- **Too low:** it believes that the car can hardly turn. It steers earlier, but not hard enough.
- **Too high:** it counts on circles that the car cannot drive. On a slippery floor that ends at the wall. Set it to about 7 times the `grip`.

### Which one to change

| What you see | What to do |
|---|---|
| It steers although all is well | Lower `look_ahead`, or `distance` |
| It steers late and hard | Raise `look_ahead` a little |
| It brushes walls | Raise `distance`, and switch braking on |
| The car slides when it steers | Lower `cornering` |
| `line` cuts corners | Lower `look_ahead` |
| `line` turns the wheels back and forth | Raise `look_ahead` |
| It says *steering* and still hits the wall | Check that `strength` is 100. Then the car is too fast: [step 1](#step-1-where-a-steering-angle-leads) |

> [!TIP]
> Test with a driver who makes the same mistake each time. Holding <kbd>W</kbd> without steering is a good one, and so is holding <kbd>W</kbd> and <kbd>A</kbd>.

## Write your own

This is step 2, with one move. The driver never steers.

```python
import numpy as np

from pyssarv.car_specs import CarSpecs
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation

car = CarSpecs()
bumper = car.corners()[0, 0]  # from the rear axle to the front, 0.44 m
angles = np.linspace(-car.max_steering, car.max_steering, 21)


def room(points, angle, distance=0.15):
    """How far the car can go with this angle and stay this far from every point."""
    x, y = points.T
    if abs(angle) < 0.01:
        driven, beside = x, y
    else:
        radius = car.wheelbase / np.tan(angle)  # negative to the right
        driven = abs(radius) * np.arctan2(x, (radius - y) * np.sign(radius))
        beside = np.hypot(x, radius - y) - abs(radius)
    in_the_way = (np.abs(beside) < car.width / 2 + distance) & (driven > bumper)
    return np.min(driven[in_the_way], initial=np.inf) - bumper


def help_steering(scan, asked, ahead=1.3):
    """The free angle closest to the one asked for, or the one that goes on for longest."""
    x = scan.ranges * np.cos(scan.angles) + car.lidar_forward
    y = scan.ranges * np.sin(scan.angles)
    points = np.stack([x, y], axis=1)
    if room(points, asked) > ahead:
        return asked
    return max(angles, key=lambda angle: min(room(points, angle), ahead) - 0.2 * abs(angle - asked))


def drive(with_help):
    sim = Simulation(generate(TrackOptions(seed=7)))
    sim.runtime.advance(0.1)
    for _ in range(800):  # 20 seconds, one step per scan
        steering = 0.0
        if with_help:
            steering = help_steering(sim.runtime.read("scan").value, steering)
        sim.command(DriveCommand(speed=2.0, steering=steering))
        sim.runtime.advance(0.025)
    return sim.state


print(drive(with_help=False).contacts > 0)  # True, it hit a wall
print(drive(with_help=True).contacts)  # 0
```

`room` measures along the circle: `driven` is how far away a point is on the way there, and `beside` how far it is from the middle of the way.

This is all it takes to get around a track. What it lacks is manners: it steers for good drivers as well. The second move is the first thing to add.

The built-in assist works with your own program too:

```python
sim = Simulation(generate(TrackOptions(seed=7)))
steering = sim.runtime.slots["steer_assist"]
steering.switch("line")
steering.tune(mode="on", distance=0.0)
for _ in range(800):
    sim.command(DriveCommand(speed=2.0, steering=0.0))
    sim.runtime.advance(0.025)
print(sim.state.contacts)  # 0
```

The real code: [walls.py](../../src/pyssarv/assist/steering/walls.py) and [line.py](../../src/pyssarv/assist/steering/line.py). A new file in that folder adds a method of your own, and the page lists it.

## How well it works

Contacts with a wall in 10 drives of 10 s each, without any braking. The last column is how much of the time it steers for a good driver, at up to 5 m/s.

| Track | Method | Never steers, 2 m/s | Swings, 3 m/s | Swings, 5 m/s | Bothers |
|---|---|---|---|---|---|
| **ICRA 2025** | none | 25 | 28 | 37 | |
| | `walls` | 11 | 5 | 11 | 9% |
| **2 m wide** | none | 30 | 0 | 2 | |
| | `walls` | 0 | 0 | 0 | 1% |
| | `line` | 0 | 0 | 0 | 0% |
| **1.2 m wide** | none | 28 | 59 | 61 | |
| | `walls` | 2 | 0 | 13 | 12% |
| | `line` | 0 | 0 | 8 | 0% |

- The good driver never touched a wall, with or without the assist.
- `line` does better, since it knows more: the whole track. `walls` only knows what the LiDAR sees right now, but works anywhere.
- With emergency braking switched on as well, `walls` had no contact in any of these. [All assists together](all_together.md) has those numbers.

## Where it fails

| Situation | Why |
|---|---|
| **Too fast for the bend** | The tires decide, not the wheels. It takes the best angle there is, and that is not enough |
| **A hairpin with a pocket beside it** | `walls` looks for a free way, not for the track. In the first hairpin of ICRA 2025, straight on leads into a wide corner that looks like a way out until it is too late |
| **Something on the line** | `line` knows the map, not what stands on the track |
| **Sliding tires** | The car does not follow the circle it was expected to follow |
| **A car that stands at a wall** | Steering needs a rolling car. Only backing up helps, and that is what [recovery](recovery.md) does |
| **Reversing** | The LiDAR does not see what is straight behind, so the assist does not try |

## Questions

<details>
<summary>What is the tightest circle at 6 m/s?</summary>

$6^2 / 6 = 6$ m. At 3 m/s it was 1.5 m. Twice the speed makes the circle four times as wide.

</details>

<details>
<summary>Why not take the angle with the most room? That would be the safest.</summary>

It would, but the car would then steer all the time, toward the middle of the track. The driver would have nothing left to decide. The fastest way around a track also uses its whole width, and touches the inside of the bends.

</details>

<details>
<summary>The point is 1.5 m away and 0.2 m to the left. How far do the wheels turn?</summary>

$\arctan(2 \cdot 0.33 \cdot 0.2 / 1.5^2) = \arctan(0.059) = 3.4°$ to the left.

</details>

<details>
<summary>The same point is 0.2 m to the left, but only 0.75 m away. Twice the angle?</summary>

More: 13°. The distance is squared, so half the distance needs about four times the steering. This is why a short `look_ahead` makes the wheels nervous.

</details>

<details>
<summary>Harder: a bend has a radius of 1.0 m in the middle, and the track is 1.2 m wide. How fast can the car get around it with 6 m/s²?</summary>

Along the middle, $v = \sqrt{a \cdot R} = \sqrt{6 \cdot 1.0} = 2.4$ m/s. A driver who comes in on the outside, touches the inside, and goes out on the outside again drives a wider circle, and may go faster. How to find the best such way is what race lines are about.

</details>

## Words

| Word | Meaning |
|---|---|
| **Corridor** | The room on both sides of a line in which the driver is left alone |
| **Cornering** | Here: how hard a turn pushes the car outward, in m/s² |
| **Hairpin** | A bend that turns the car around, by about 180° |
| **LiDAR** | A sensor that measures distances with laser light |
| **Look-ahead** | How far in front of the car it plans |
| **Pure pursuit** | Steering along the circle that leads to a point ahead |
| **Radius** | From the center of a circle to its edge. A tight bend has a small one |
| **Wheelbase** | The distance between the front and rear axles |

**More on pure pursuit:** the University of Washington teaches it with cars of this size, in [these slides](https://courses.cs.washington.edu/courses/cse478/26sp/lectures/Lecture11_PurePursuit.pdf).
