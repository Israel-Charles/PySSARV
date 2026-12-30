# Guides

How the parts of PySSARV work, one at a time: with pictures, experiments to do in the simulator, and code to change. They build on each other a little, so this is a good order to read them in.

## Safety

Assists step in when it gets dangerous, whoever drives.

| Guide | The question it answers |
|---|---|
| [Automatic emergency braking](safety/emergency_braking.md) | How does a car know that it has to brake now? |
| [Steering assistance](safety/steering_assist.md) | How does it keep off the walls without bothering a good driver? |
| [Recovery after a crash](safety/recovery.md) | How does it get out of a corner that it cannot see behind? |
| [All assists together](safety/all_together.md) | Can they take a driver who never steers around a track? |

## Reactive driving

These drivers decide only by what the LiDAR sees right now. They need no map.

| Guide | The question it answers |
|---|---|
| [Following a wall](reactive/wall_following.md) | How does a car drive by itself, without a map? |
| [Following gaps](reactive/following_gaps.md) | How does it find a way past things that stand in it? |
| [Potential field](reactive/potential_field.md) | What if everything it sees pushed it away? |

---

## From manual to autonomous

A car does not go from driven by hand to driving itself in one step. In between, it helps.

| | **Manual** | **Assisted** | **Autonomous** |
|---|---|---|---|
| **Looks around and decides** | You | You | A program |
| **Steers and sets the speed** | You | You | A program |
| **Steps in when it gets dangerous** | You | You, and the assists | The assists, and you with the Stop button |
| **In PySSARV** | Keyboard or gamepad | The same, with an assist switched on | [A driver](../docs/simulator.md#drivers), or [your own algorithm](../docs/simulator.md#drive-with-your-own-algorithm), with or without assists |

The assists do not care who drives. The same emergency brake that saves a person from a wall saves a program with a mistake in it.

> [!NOTE]
> For cars on the road, the standard SAE J3016 has levels from 0, no automation, to 5, full automation. [It leaves out](https://saemobilus.sae.org/content/j3016_202104) emergency braking and other help that only lasts for a moment, because the driver drives all the time. A car with nothing but an emergency brake is at level 0.

## An assist advises

An assist never moves the car itself. It says what it wants, and one part of the program, `control`, puts everything together:

```mermaid
flowchart LR
    P["You, or a program"] -- "what the driver asks" --> C["control"]
    S["LiDAR, speed"] --> A["Assist"]
    P -.-> A
    A -- advice --> C
    C -- "what the car does" --> V["Car"]
```

**Three positions.** *Off* does nothing. *Show* draws what the assist would do, but leaves the car alone, which is the best way to get to know it. *On* helps.

**Strength** is how far the assist may move the driver's command toward what it wants. Say the driver asks for 3 m/s and the assist allows 1 m/s:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/strength.dark.svg">
  <img alt="With a strength of 30% the car gets 2.4 m/s, with 60% it gets 1.8 m/s, and with 100% it gets 1.0 m/s." src="figures/strength.light.svg">
</picture>

$$\text{result} = \text{asked} + \text{strength} \cdot (\text{wanted} - \text{asked})$$

At 100% the assist takes over. Below that it is a compromise, and the car may still hit something.

**Priority** decides when more than one assist has something to say. The advice is applied one after the other, and the one with the highest priority comes last, so it has the last word. On the page, the arrows beside each assist change the order. [An example with numbers](safety/all_together.md#how-they-fit-together) shows how three of them fit together.

The [simulator page](../docs/simulator.md#assists) shows where the settings are.

**Some things no setting can change:**

- The Stop button always wins.
- The car can always reverse away from what is ahead. Reversing by hand also ends a recovery at once.
- Advice older than a quarter of a second does not count. If an assist fails, the car drives on without it, and the page says so.

---

The pictures are made by [figures/draw.py](figures/draw.py) from the code of PySSARV itself, so their numbers are real.
