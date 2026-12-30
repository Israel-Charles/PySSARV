# Recovery after a crash

The car stands at a wall and cannot go forward. It backs up a little, turns while it does, and gives the car back to the driver.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/crash_with_and_without.dark.svg">
  <img alt="Two cars come to a corner to the left, turn too late and hit the wall. The one without the assist stays there. The one with the assist backs up while turning, and drives on through the corner." src="../figures/crash_with_and_without.light.svg">
</picture>

*After the crash, both drivers do everything right, but neither reverses.*

**Contents:** [The idea](#the-idea) · [In the real world](#in-the-real-world) · [Step 1: is it stuck?](#step-1-is-the-car-stuck) · [Step 2: what is behind?](#step-2-what-is-behind-the-car) · [Step 3: turn while reversing](#step-3-turn-while-reversing) · [Step 4: which way to face](#step-4-which-way-to-face) · [Step 5: back up carefully](#step-5-back-up-carefully) · [Try it](#try-it) · [Fine-tuning](#fine-tuning) · [Write your own](#write-your-own) · [How well it works](#how-well-it-works) · [Where it fails](#where-it-fails) · [Questions](#questions) · [Words](#words)

---

## The idea

A person who hits a wall reverses a bit and tries again. A program that only knows how to drive forward keeps pushing, for ever. So does a person who holds the wrong key.

```mermaid
flowchart LR
    A["The driver<br>drives"] --> Q{"Stuck?"}
    Q -- no --> A
    Q -- yes --> P["Choose a direction<br>to face"]
    P --> B["Back up<br>and turn"]
    B --> A
```

The other assists [prevent a crash](../README.md). This one comes after it, and it is short: less than a second of backing up, and the driver is in charge again.

> [!IMPORTANT]
> It only works while the driver wants to go forward. Letting go of the throttle or reversing by hand ends it at once.

## In the real world

- Cars on the road do not back up by themselves after a crash. People have to look first.
- They do help with reversing. Cars with a camera, sensors, and brakes that act by themselves have [78% fewer crashes while backing up](https://iihs.org/media/290e24fd-a8ab-4f07-9d92-737b909a4b5e/HvQHjw/Topics/ADVANCED%20DRIVER%20ASSISTANCE/IIHS-HLDI-CA-benefits.pdf).
- Robots do recover by themselves. Nav2, a program that many robots use to get around, has [recovery behaviors](https://docs.nav2.org/behavior_trees/overview/detailed_behavior_tree_walkthrough.html) for when a robot is stuck: it turns on the spot, waits, or backs up.
- A car cannot turn on the spot. It can only turn while it rolls, and that is what makes this interesting.

## Step 1: is the car stuck?

Standing still is not enough. A car also stands at the start of a race. Three things must be true:

| Question | Answer when stuck |
|---|---|
| Does the driver want to go forward? | Yes |
| Does the car stand? | Yes, for 0.3 s already |
| Is there a way forward? | No. The car tries [21 steering angles](steering_assist.md#step-2-try-them-all), and none leads 40 cm ahead |

If the car stands for a whole second although the driver wants to go, the third question no longer counts. Then something is wrong that the LiDAR does not see.

## Step 2: what is behind the car?

Here is the hard part. The LiDAR sits at the front and sees 270°. The 90° behind the car are missing, and that is exactly where the car has to go.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/behind_the_car.dark.svg">
  <img alt="A car with its nose at a wall. The LiDAR sees the wall ahead and to the sides. A wedge of 90 degrees behind the car is not seen. The walls inside it are remembered from before." src="../figures/behind_the_car.light.svg">
</picture>

But the car was just there. So it **remembers**: it keeps one LiDAR scan for every 10 cm of the way, up to 25 of them. When it needs to know what is behind, it puts them together, and uses the parts that it cannot see right now.

For that, it has to know how it moved since each scan. It adds up its own speed and turning, 100 times per second. This is called **dead reckoning**, and it is how ships found their way before satellites.

<details>
<summary>Why does it not keep everything it ever saw?</summary>

Dead reckoning drifts. Each step adds a tiny mistake, and the mistakes add up. Over a few meters they are a few centimeters, which is fine. Over a whole lap, the remembered walls would be in the wrong place.

It also makes one correction: where the car has been, there is no wall. If the memory says otherwise, the memory is wrong.

</details>

## Step 3: turn while reversing

A car that backs up straight still faces the wall. To face somewhere else, it has to turn on the way. While reversing, this works the other way around:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/reversing.dark.svg">
  <img alt="Two cars with the front wheels turned to the left. The one that drives 0.6 m forward turns its nose by 47 degrees to the left. The one that drives 0.6 m backward turns its nose by 47 degrees to the right." src="../figures/reversing.light.svg">
</picture>

**Backward, wheels to the left turn the nose to the right.** The rear goes to the left, and so the nose swings to the right.

The angle depends on the distance $d$, the wheelbase $L$ and the angle of the wheels $\delta$:

$$\Delta\theta = \frac{d}{L} \cdot \tan\delta$$

With 0.6 m and wheels turned all the way, 24°, that is 0.6 / 0.33 × 0.445 = 0.81 radians, or 47°. The assist uses the formula the other way around: it knows how far it wants to turn, and works out the angle of the wheels.

## Step 4: which way to face

There is more than one good answer, so there is a setting for it, `turn`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/ways_back.dark.svg">
  <img alt="The same crash in a corner to the left, and where the car stands after backing up. With gap it faces the way out. With opposite it has turned on to the left, but less. With back it points at the wall again, as before the corner. With straight it still points as it did at the wall, a little to the left." src="../figures/ways_back.light.svg">
</picture>

*Dashed: at the wall. Blue: after backing up. 0° is along the hall that the car came from, and 90° along the one it should take.*

| `turn` | How it steers | Good | Not so good |
|---|---|---|---|
| `gap` | So that the car faces the biggest gap | Works after any crash | The biggest gap may be the wrong one |
| `opposite` | The opposite of before the crash. The nose keeps turning the way the driver wanted, like in a three-point turn | After a bend that was taken too wide | A driver who steered the wrong way gets more of it |
| `back` | The same as before the crash, so the car goes back the way it came | The surest way back, since the car was just there | The driver faces the same wall again |
| `straight` | Not at all. The car keeps the direction it had at the wall | A turn that the driver had begun is not lost, and nothing is guessed | After hitting a wall head-on, the car still faces it |

**`back` or `straight`?** Both leave the decision to the driver. The car above came in at 0° and had turned to 17° when it hit the wall. `straight` keeps those 17°, and the driver goes on from there. `back` undoes them, so the driver has to turn even more than before. If the driver did not steer at all, both do the same.

**What is the biggest gap?** The car looks in 72 directions, one every 5°, and measures how far something as wide as the car could go. The farthest wins, up to 3 m. One gap does not count: the one it came through. Otherwise it would turn around and drive the track backward.

If the driver went straight before the crash, `opposite` has no side to choose, and does the same as `gap`.

## Step 5: back up carefully

- **It checks the way.** Of 21 steering angles, it takes the closest to the one it wants that is clear all the way, with 10 cm to spare.
- **It slows down at the end,** instead of stopping at once.
- **It creeps where it does not know.** If the car never drove over the ground behind it, for example after it was put down by hand, it goes at 0.3 m/s instead of 0.8.
- **It gives up when it cannot.** If nothing is clear, or the car does not move, the readings say *there is no way back*, and it tries again after 2 seconds.

## Try it

Start the simulator with `pyssarv sim`. These steps need the map ICRA_2025, whose first bend is a hairpin. If the simulator does not open with it, load it on the **Map** tab. If it is not in the list there, [the README](../../README.md#install) says where to get it. The assists are on the **Drive** tab.

| # | Do this | Look for |
|---|---|---|
| 1 | Hold <kbd>W</kbd> and do not steer. Keep holding it after the crash | The car hits the wall after about 3 seconds, and stays there |
| 2 | At *Recovery*, press **Show**, and hold <kbd>W</kbd> again | A blue lane behind the car shows how it would back up, and a line which way it would face |
| 3 | Press <kbd>X</kbd> to switch it on, and hold <kbd>W</kbd> | It backs up, turns, and drives on. It does so again after each crash. In 20 seconds it gets about 40 m far, instead of 7 |
| 4 | Hold <kbd>W</kbd> until it backs up, and then let go | It stops helping at once |
| 5 | Under **Tune**, `recovery`, set `turn` to `back`. Press <kbd>R</kbd> and hold <kbd>W</kbd> | It goes back the way it came. You still do not steer, so you hit the same wall, again and again |
| 6 | Set `turn` to `straight`. Press <kbd>R</kbd>, hold <kbd>W</kbd>, and add <kbd>A</kbd> after about 2 seconds, just before the wall | It backs up without turning, and keeps the direction it had at the wall. Do the same with `back` to see the turn being undone |
| 7 | Set `turn` to `gap` again, and `distance` to 0.2. Press <kbd>R</kbd> and hold <kbd>W</kbd> | Each time it only turns by 16°, and that is not enough to get out of the hairpin |
| 8 | Set `distance` back to 0.6, and the strength to 50 | It says *backing up*, but the car keeps pushing against the wall. [Why?](#strength-all-or-nothing) |
| 9 | Strength back to 100. Press <kbd>B</kbd> to add braking, <kbd>R</kbd>, and hold <kbd>W</kbd> | The car stops before each wall, waits a moment, backs up and drives on. It never touches one |

<details>
<summary>In experiment 3, the car still hits many walls. Is that a mistake?</summary>

No. Recovery comes after a crash, and does nothing to prevent the next one. A driver who does not steer needs [help with steering](steering_assist.md) too.

</details>

## Fine-tuning

The settings are under **Tune**, `recovery`.

| Setting | The question | At first |
|---|---|---|
| [`turn`](#step-4-which-way-to-face) | Which way to face? | `gap` |
| [`distance`](#distance-how-far-back) | How far back, at most? | 0.6 m |
| [`speed`](#speed-how-fast) | How fast? | 0.8 m/s |
| [`wait`](#wait-how-long-to-stand-first) | How long to stand first? | 0.3 s |
| [`margin`](#margin-how-much-room-to-leave-behind) | How much room to leave behind the car? | 0.1 m |
| [`before`](#before-how-far-to-look-back) | Only `opposite`: how much of the way before the crash counts? | 0.5 m |
| [`strength`](#strength-all-or-nothing) | How much may it change? | 100% |
| `priority` | [Who has the last word?](../README.md#an-assist-advises) | 7, above the other assists |

All tables come from the same crashes: 23 cars that stand at a wall on ICRA 2025 or a generated track, 1.2 or 2 m wide. **Time** is until the car is 3 m farther along the track, in the middle of all results. **Tries** is how often it had to back up, and **touches** how often it hit a wall again, both on average.

### `distance`: how far back?

The farther it goes, the more it can turn. Wheels turned all the way give about 8° for every 10 cm.

| `distance` | Turns by up to | Time | Tries | Touches |
|---|---|---|---|---|
| 0.3 m | 23° | 2.3 s | 1.5 | 1.0 |
| **0.6 m** | 47° | 2.6 s | 1.1 | 0.0 |
| 1.0 m | 78° | 3.2 s | 1.0 | 0.0 |

A short one is quicker if it works, but often the car hits the same wall again. This is the setting to try first when a track has tight bends.

### `speed`: how fast?

| `speed` | 0.4 m/s | **0.8 m/s** | 1.5 m/s |
|---|---|---|---|
| Time | 3.3 s | 2.6 s | 2.4 s |

It matters less than it seems, since the way is short and the car has to start and stop. Slow is kinder to the car, and gives someone who stands behind it time to step away.

### `wait`: how long to stand first?

- **Too short:** it takes over from a driver who only stopped for a moment.
- **Too long:** time is lost. With 1 s, it took 3.3 s instead of 2.6 s to get going again.

### `margin`: how much room to leave behind?

The memory can be a few centimeters off, so 0 is asking for a bump. If the track is so narrow that the car says *there is no way back*, a smaller margin can help.

### `before`: how far to look back?

`opposite` takes the average of the steering on the last 0.5 m before the crash. Shorter, and it only sees the last moment, when the driver may have pulled the wheel in a panic. Longer, and the bend before counts as well.

### `strength`: all or nothing

The other assists help a bit when their strength is low. This one does not. The driver asks for 3 m/s forward, and the assist for 0.8 m/s backward:

| Strength | What the car gets | |
|---|---|---|
| 50% | 3 + 0.5 × (-0.8 - 3) = 1.1 m/s | Still forward, into the wall |
| 80% | 3 + 0.8 × (-0.8 - 3) = -0.04 m/s | Stands |
| **100%** | -0.8 m/s | Backs up |

With 50%, none of the 23 cars got away, and with 80% hardly any. Half forward and half backward is not a compromise, so leave it at 100, or switch it off.

### Which one to change

| What you see | What to do |
|---|---|
| It backs up, and the car hits the same wall again | Raise `distance`. If `turn` is `back`, choose `straight` or `gap` |
| It turns the wrong way | Try `opposite`, or `straight` to do the turning yourself |
| It says *there is no way back* | Lower `margin`, or `distance` |
| It takes over although you only stopped for a moment | Raise `wait` |
| It says *backing up*, but the car does not move | Set `strength` to 100, and `priority` above the others |

## Write your own

This recovery needs few lines, since it leaves out the memory. It turns toward the side with more room, and hopes that nothing is behind.

```python
from pyssarv.car_specs import CarSpecs
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation

car = CarSpecs()


def open_side(scan):
    """1 when there is more room on the left, -1 when there is more on the right."""
    ranges = scan.ranges.clip(max=5.0)
    return 1 if ranges[scan.angles > 0].mean() > ranges[scan.angles < 0].mean() else -1


def drive(with_recovery):
    """How far the car gets in 20 seconds with a driver who never steers."""
    sim = Simulation(generate(TrackOptions(seed=7)))
    sim.runtime.advance(0.1)
    stands = backing = distance = 0.0
    for _ in range(800):
        speed = sim.state.speed
        distance += max(speed, 0.0) * 0.025
        stands = stands + 0.025 if abs(speed) < 0.05 else 0.0
        if with_recovery and stands > 0.3:
            backing, stands = 0.9, 0.0  # seconds to go
            side = open_side(sim.runtime.read("scan").value)
        if backing > 0:
            backing -= 0.025
            # Backward, wheels to the right turn the nose to the left.
            sim.command(DriveCommand(speed=-0.8, steering=-side * car.max_steering))
        else:
            sim.command(DriveCommand(speed=2.0, steering=0.0))
        sim.runtime.advance(0.025)
    return distance


print(round(drive(with_recovery=False)))  # 9 m, then it is stuck
print(round(drive(with_recovery=True)))  # 28 m
```

Three things to add: look at what is behind, turn only as far as needed, and stop when the driver lets go.

The built-in assist works with your own program too:

```python
sim = Simulation(generate(TrackOptions(seed=7)))
sim.runtime.slots["recovery"].tune(mode="on", turn="gap")
steps = 0
for _ in range(800):
    sim.command(DriveCommand(speed=2.0, steering=0.0))
    sim.runtime.advance(0.025)
    steps += "recovery" in sim.runtime.read("control").value.helping
print(steps > 0)  # True, it had to help
```

> [!NOTE]
> A program that learns by trying may learn to lean on this: crash, and get a free turn. `helping` tells when it acts, so that a crash can still cost something.

The real code: [back_out.py](../../src/pyssarv/assist/recovery/back_out.py) for the plan, and [memory.py](../../src/pyssarv/assist/recovery/memory.py) for what is behind. A new file in that folder adds a method of your own, and the page lists it.

## How well it works

A program drives well, then steers into a wall at a random place, and goes on driving well. But it never reverses.

| `turn` | Cars that get going again | Time | Tries | Touches |
|---|---|---|---|---|
| no assist | 0 of 23 | | | |
| **`gap`** | 23 of 23 | 2.6 s | 1.1 | 0.0 |
| `opposite` | 23 of 23 | 4.5 s | 1.7 | 1.0 |
| `back` | 20 of 23 | 2.7 s | 1.1 | 0.8 |
| `straight` | 23 of 23 | 2.8 s | 1.4 | 0.7 |

- None of them drove off the wrong way around the track.
- `opposite` is slower here because these drivers steered *into* the wall. It keeps turning them the wrong way.
- `back` is as quick as `gap` when it works. The other 3 cars hit the same wall each time.
- `straight` got those 3 going too. It often needs a second try, since the car still faces the wall. With a `distance` of 1 m there is more room to steer: 1.1 tries, but 3.3 s.

## Where it fails

| Situation | Why |
|---|---|
| **Something new behind the car** | It remembers what was there when it drove past. A person or another car that came later is not in its memory |
| **Things the LiDAR misses** | It sees one flat slice of the world. Anything lower or higher stays unseen |
| **Put down by hand** | It forgets everything, since the memory belongs to another place. So it creeps |
| **Wheels that slip a lot** | Dead reckoning trusts the car's own speed. If that is wrong, the remembered walls move |
| **Boxed in** | If no angle leads back, only a hand can help |
| **A driver who repeats the mistake** | It gives the car back. What happens next is up to the driver |

> [!WARNING]
> On a real car, look behind it before you switch this on.

## Questions

<details>
<summary>The driver steered left and hit the wall. Where do the wheels point with <code>opposite</code>, and which way does the nose turn?</summary>

The wheels point right. Backward, that turns the nose to the left. So the car keeps turning the way the driver wanted.

</details>

<details>
<summary>How far must the car back up to turn by 90°, with wheels turned all the way?</summary>

90° is 1.57 radians. So $d = 1.57 \cdot 0.33 / 0.445 = 1.16$ m. In a narrow hall there is not that much room, and the car needs more than one try.

</details>

<details>
<summary>Why is <code>back</code> not the best choice, although the way is the surest?</summary>

Because it changes nothing. The car stands where it was before the mistake, faces the same way, and a program does the same thing again. A person may have learned from it, and then `back` is a good choice.

</details>

<details>
<summary>The car backs up into a place it has never seen. Why does creeping help?</summary>

The LiDAR sees everything but the 90° behind. While the car turns, some of it comes into view. Slow means more scans on the way: at 0.3 m/s it gets one every 7.5 mm. And if it does hit something, it hits it softly.

</details>

<details>
<summary>Harder: a car has to turn by 180° in a hall. It goes 0.6 m back and 0.6 m forward each time, with wheels turned all the way. How often?</summary>

Each way turns it by 47° if the wheels switch sides in between. Back and forward make 94°, so the second time around it has done it: four moves, or two of each. Drivers call the version with one less a three-point turn.

</details>

## Words

| Word | Meaning |
|---|---|
| **Dead reckoning** | Adding up speed and turning to know where you are |
| **Drift** | Small mistakes that add up |
| **Gap** | A direction in which the car has room |
| **Hairpin** | A bend that turns the car around, by about 180° |
| **LiDAR** | A sensor that measures distances with laser light |
| **Radian** | Another unit for angles. 1 radian is about 57° |
| **Three-point turn** | Turning around on a narrow road: forward, back, forward |
| **Wheelbase** | The distance between the front and rear axles |
