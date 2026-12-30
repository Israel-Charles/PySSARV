# All assists together

Each assist prevents one kind of trouble. Together, they take a driver who never steers around a whole race track.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/a_lap.dark.svg">
  <img alt="The map ICRA 2025 with the way of one lap in 77 seconds. Steering helps for 38 seconds, mostly in the bends. Braking helps for 39 seconds, in the tight bends. The car backs up for 8 seconds in total, in four hairpins one after the other, and in the last one, where it touches a wall twice." src="../figures/a_lap.light.svg">
</picture>

*The driver only holds the throttle, and asks for 3 m/s. The dots are the walls, as the LiDAR saw them.*

**Contents:** [Who does what](#who-does-what) · [How they fit together](#how-they-fit-together) · [Why it takes all three](#why-it-takes-all-three) · [Other drivers](#other-drivers) · [Try it](#try-it) · [Which ones to switch on](#which-ones-to-switch-on) · [With your own program](#with-your-own-program) · [From here to autonomous](#from-here-to-autonomous) · [Questions](#questions)

---

## Who does what

| | [Steering](steering_assist.md) | [Braking](emergency_braking.md) | [Recovery](recovery.md) |
|---|---|---|---|
| **It asks** | Is there still a way out? | Can the car still stop? | Is the car stuck? |
| **It changes** | The angle of the wheels | The speed, only downward | Both |
| **It helps** | Before it gets dangerous | At the last moment | Afterward |
| **It cannot** | Slow down | Steer | Prevent anything |

The last row is why they belong together. What one cannot do is what another one does.

```mermaid
flowchart LR
    D["Driving"] --> S["Steering keeps<br>a way open"]
    S -- "too fast for it" --> B["Braking makes<br>the car slower"]
    B -- "slow enough" --> S
    B -- "no way ahead" --> R["Recovery backs up<br>and turns"]
    R --> D
```

## How they fit together

No assist knows about the others. Each one looks at the same LiDAR and says what it wants, and `control` puts it together like layers in a drawing: the driver at the bottom, then one assist after the other, by priority.

An example before a tight bend, with every strength at 100%:

| Layer | Priority | Wants | Speed after it | Wheels after it |
|---|---|---|---|---|
| Driver | | 3 m/s, straight on | 3.0 m/s | 0° |
| Steering | 3 | 12° to the right | 3.0 m/s | 12° right |
| Braking | 5 | Not faster than 1.4 m/s | 1.4 m/s | 12° right |
| Recovery | 7 | Nothing, since the car is not stuck | **1.4 m/s** | **12° right** |

Steering changes the wheels, and braking the speed, so these two never argue. **Together they do more than one after the other:** a slower car can turn more tightly, so braking opens ways that steering could not use before.

<details>
<summary>Then what is the order good for?</summary>

It decides when two assists want to change the same thing. These three rarely do: recovery sets the speed and the wheels, but it only acts when the car stands. So the lap above also works with the order turned around. It took 77 s as well, and touched a wall as often.

It becomes important with an assist of your own, or with two that steer.

</details>

## Why it takes all three

The same lap with each combination. The driver holds the throttle at 3 m/s, never steers, and has 150 s for the 101 m around ICRA 2025.

| Switched on | How far around | Contacts | What happens |
|---|---|---|---|
| Nothing | 38 m | 9 | Slides along the walls of the wide bends, and stays at the end of a straight |
| Steering | 41 m | 4 | Gets through the wide bends, but is too fast for the first hairpin, and stays there |
| Braking | 7 m | **0** | Stops before the first wall, and stays there |
| Steering, braking | 40 m | **0** | Slow enough now, but steers into the pocket beside the hairpin, and stays there |
| Recovery | Whole lap, 78 s | 43 | Hits a wall, backs up, hits the next one |
| Steering, recovery | Whole lap, **56 s** | 17 | The fastest one, and rough |
| Braking, recovery | 50 to 90 m | **0** | Never touches a wall, but stops at each one |
| **All three** | Whole lap, 77 s | 2 | Both while it backs up in the last hairpin, at 0.7 m/s |

- **Recovery** is what gets the car out of the hairpin.
- **Braking** is what makes nearly all contacts go away.
- **Steering** is what makes it quick.

> [!NOTE]
> This was no lucky lap. From other places, at 2 to 5 m/s, and in both directions, the car also got around each time, and touched a wall 0 to 3 times. But once, it turned around while it backed up, and drove the whole lap the other way. The assists know walls. They do not know where the track goes.

## Other drivers

Few drivers never steer. These are three kinds of them on ICRA 2025 and four generated tracks, for 12 s each. The numbers are how fast they get along the track, and how often they touch a wall.

| Switched on | Never steers, 3 m/s | Swings, 5 m/s | Drives well, 3 m/s |
|---|---|---|---|
| Nothing | 1.9 m/s, 4.7 times | 3.5 m/s, 4.5 times | 2.8 m/s, 0 |
| Steering | 2.6 m/s, 2.7 times | 3.8 m/s, 0.6 times | 2.8 m/s, 0 |
| Braking | 0.2 m/s, 0 | 2.4 m/s, 0 | 2.8 m/s, 0 |
| Recovery | 2.1 m/s, 6.1 times | 3.6 m/s, 4.6 times | 2.8 m/s, 0 |
| Steering, braking | 1.9 m/s, 0 | 2.5 m/s, 0 | 2.8 m/s, 0 |
| Braking, recovery | 0.8 m/s, 0 | 2.4 m/s, 0 | 2.8 m/s, 0 |
| **All three** | 1.9 m/s, 0 | 2.5 m/s, 0 | 2.8 m/s, 0 |

- **A good driver does not notice them.** The last column is the same all the way down.
- **Safety has a price.** The driver who swings at 5 m/s is slower with braking than without. Hitting walls and sliding along them is quick in a simulator. On a real car, it would be the last lap.
- **No row is the best everywhere.** To decide, you have to know what matters to you.

## Try it

Start the simulator with `pyssarv sim`, with the map ICRA_2025. If the simulator does not open with it, load it on the **Map** tab. If it is not in the list there, [the README](../../README.md#install) says where to get it. The assists are on the **Drive** tab.

| # | Do this | Look for |
|---|---|---|
| 1 | Press <kbd>B</kbd>, <kbd>L</kbd> and <kbd>X</kbd> to switch all of them on. Hold <kbd>W</kbd> for a minute and a half | A whole lap without steering. *Assists* in the readings says who helps, and often it is two at once |
| 2 | Switch one off, press <kbd>R</kbd>, and try again. Then another one | Each time, the car fails in the way the [table](#why-it-takes-all-three) says |
| 3 | Set all to **Show**, and drive a lap yourself, as well as you can | The readings say what they *would* do. The less they say, the better you drive |
| 4 | Set all to **On** again, steering and braking at a strength of 50 | You feel a hand on the wheel, but it is still your lap. Without steering at all, the car now hits walls again |
| 5 | Put *Recovery* at the bottom of the list with its arrows, and hold <kbd>W</kbd> | It still gets around. These assists rarely want the same thing at the same time |
| 6 | On the **Map** tab, press **Generate**. Under **Tune**, `steer_assist`, choose `line` and set `distance` to 0. Hold <kbd>W</kbd> | A lap in 20 seconds, and the other assists have nothing to do. Knowing the way is worth more than reacting quickly |

## Which ones to switch on

| You want to | Do this |
|---|---|
| Learn to drive the car | All on. Then lower the strength of steering bit by bit |
| Practice for a race | Braking on, steering off. You learn the track, and the car survives it |
| Know how well you drive | All on **Show** |
| Test a program | Braking and recovery on, and count how often they help |
| Measure a program | All off, or count what they did for it |

## With your own program

```python
from pyssarv.maps import TrackOptions, generate
from pyssarv.messages import DriveCommand
from pyssarv.sim import Simulation


def drive(*assists):
    """30 seconds with the throttle held. Returns the way forward, contacts, and who helped."""
    sim = Simulation(generate(TrackOptions(seed=7)))
    for name in assists:
        sim.runtime.slots[name].tune(mode="on")
    distance, helped = 0.0, {}
    for _ in range(1200):
        sim.command(DriveCommand(speed=3.0, steering=0.0))
        sim.runtime.advance(0.025)
        distance += max(sim.state.speed, 0.0) * 0.025
        for name in sim.runtime.read("control").value.helping:
            helped[name] = helped.get(name, 0.0) + 0.025
    return round(distance), sim.state.contacts, sorted(helped)


print(drive())  # (9, 2, [])
print(drive("steer_assist", "brake_assist", "recovery"))
# about (60, 0, ['brake_assist', 'steer_assist'])
```

The 60 m may be 58 m on your computer. Processors differ in the last digit of a calculation, and beside a wall, that can decide whether an assist acts now or a moment later. Over 30 seconds this adds up.

Put your own algorithm in place of `DriveCommand(speed=3.0, steering=0.0)`. [The simulator page](../../docs/simulator.md#drive-with-your-own-algorithm) has one to start from.

> [!TIP]
> `helped` is a good score. An algorithm that needs less help is a better one, even if both finish the lap.

## From here to autonomous

With all assists on, a car with a brick on the throttle gets around the track. Is that autonomous driving?

Almost, and the difference is worth a look:

| | Assists | An autonomous driver |
|---|---|---|
| **Decides** | What *not* to do | What to do |
| **Looks ahead** | About one second | As far as needed |
| **Knows** | The walls around it | Where the track goes, or where it wants to be |
| **If it does nothing** | The driver drives on | The car stands |
| **One lap of ICRA 2025** | 77 s | Whatever you make of it |

The assists do not become useless when a program drives. They work the same way for it, and catch its mistakes, as they catch yours. The [first page](../README.md#from-manual-to-autonomous) shows who does what at each stage.

## Questions

<details>
<summary>Steering alone and braking alone both get stuck, for different reasons. Which ones?</summary>

With steering alone, the car is too fast: at 3 m/s the tightest circle is 1.5 m, and the hairpin is tighter. With braking alone, it is slow enough, but nobody turns the wheels. So it stands before the first wall.

</details>

<details>
<summary>Then why do steering and braking together fail in the hairpin too?</summary>

The hairpin has a pocket beside it. Straight on looks like a way out for a long time, so the driver is left alone, and when the car is in the pocket, no angle leads out of it anymore. The car stops, and has to back up.

</details>

<details>
<summary>Why does steering with recovery get around faster than all three?</summary>

It never slows down before a bend. It brushes along the walls instead, 17 times in one lap. Braking prevents most of that, and takes 21 seconds for it.

</details>

<details>
<summary>What would you add to these three?</summary>

There is no right answer. Some that real cars have: a warning before the assist acts, a speed limit, and keeping a distance to the car in front. A new method is [one file](../../docs/simulator.md#add-an-assist-method), so you can try your idea.

</details>
