# Plan of action

PySSARV is a standalone Python racing stack for small-scale autonomous cars, used from the browser. It is also a platform for learning how these algorithms work and for benchmarking them. It is built one feature at a time, in simulation first, and then on the real car.

**Contents:** [Principles](#principles) · [From manual to autonomous](#from-manual-to-autonomous) · [Pluggable families](#pluggable-families) · [Live tuning and switching](#live-tuning-and-switching) · [Recording and analysis](#recording-and-analysis) · [Benchmarks](#benchmarks) · [Options per part](#options-per-part) · [Choices that may change](#choices-that-may-change-with-performance) · [Map format](#map-format) · [Real car](#real-car) · [Odometry with a VESC](#odometry-with-a-vesc) · [Rates](#rates) · [Access from other devices](#access-from-other-devices) · [Safety rules](#safety-rules) · [Known issues](#known-issues) · [Build order](#build-order) · [Releases](#releases)

---

## Principles

- **Easy to run.** One `pip install`, one command, one browser page. No ROS, Docker or Node.
- **Portable.** Runs on current macOS, Windows and Linux, and tests run on all three. Code for one system only, such as reading a gamepad, stays in its own module. Where a choice has to be made for the car's computer, Ubuntu 22.04, 20.04 and 24.04 come first.
- **Maintained dependencies.** Few packages, each with recent releases and wheels for all three systems. Heavier ones are optional extras.
- **One command for a whole setup.** The car, its driver, its assists and their values start together. In a competition there is no time for more.
- **Standalone features.** Each feature is a module with plain inputs and outputs. It can be used and tested alone, then plugged into the whole.
- **Take what you need.** A feature runs only when chosen, heavy dependencies are optional, and every release stays available.
- **No hidden clock.** A module exposes `step(inputs, now) -> outputs` and owns no thread or timer. The same code runs live, faster than real time in tests, and on the car.
- **Made to learn from.** Each algorithm comes with a [guide](../guides/README.md), a reference to the original method, and drawings on the map that show what it is doing.
- **Made to compare.** Runs are repeatable from a seed, so two algorithms can be measured under the same conditions.
- **One set of conventions.** SI units, x forward, y left, counter-clockwise positive, as in ROS.

```mermaid
flowchart LR
    subgraph source["Simulator or car"]
        V["Motors, steering"]
        L["LiDAR"]
        O["Speed, IMU"]
    end
    L --> LOC["Localization"]
    O --> ODO["Odometry"] --> LOC
    M["Map"] --> LOC
    M --> R["Race line"]
    L --> D["Driver"]
    LOC --> D
    R --> D
    D --> P["Command priority"]
    H["Keyboard, gamepad"] --> P
    L --> A["Assists"]
    ODO --> A
    A -- advice --> P
    P --> V
    W["Browser page"] <--> T["All topics and parameters"]
```

## From manual to autonomous

The stack grows from driving by hand to driving by itself. Assists come in between, and stay useful afterwards.

| Stage | Who drives | Who steps in | Phases |
|---|---|---|---|
| **Manual** | You | You | 1 |
| **Assisted** | You | The assists | 2 |
| **Autonomous** | A driver from one of the families below | The same assists, and you | 3 and later |

The assists of phase 2:

| Assist | What it does | State |
|---|---|---|
| **Braking** | Keeps the car slow enough to stop before a wall | Built, with a [guide](../guides/safety/emergency_braking.md) |
| **Steering** | Keeps the car off the walls, or near a line that comes with the map | Built, with a [guide](../guides/safety/steering_assist.md) |
| **Recovery** | Backs out after a crash, or just before one: toward the biggest gap, steering opposite to before the crash, the way it came, or straight | Built, with a [guide](../guides/safety/recovery.md) |

[All of them together](../guides/safety/all_together.md) got a driver who never steers around ICRA 2025, from every place and at every speed that was tried, with 0 to 3 contacts on the way.

- **An assist advises, and `control` decides.** Every command still passes through one place, and an assist that fails takes nothing down with it.
- **Each one has the same three settings:** a mode (off, show, on), a strength from a light touch to taking over, and a priority that decides which one has the last word.
- **They work for any driver,** a person or an algorithm, and can be tuned and switched like everything else.
- **They use only what a real car can know:** the LiDAR, its speed and how fast it turns. Staying near a line also needs the car's position, which comes from the simulator until localization exists.

The first driver of phase 3 [follows a wall](../guides/reactive/wall_following.md): the left one, the right one, the middle, or the inside of each bend. On ICRA 2025 it gets stuck in a pocket beside a hairpin. With recovery and braking on, it finished 120 of 120 laps there without a contact, in both directions, at 2 to 4 m/s.

The next ones [follow gaps](../guides/reactive/following_gaps.md): follow-the-gap, the disparity extender, and the gap follower of blaze_racer. The last one is a [potential field](../guides/reactive/potential_field.md). All of them drove 120 of 120 random tracks without a contact. The disparity extender has the quickest lap, 12.0 s against 13.3 s for follow-the-gap, and is the only one of them that gets around ICRA 2025 reliably, with recovery and braking on.

## Pluggable families

Each family has one interface and a registry. An entry is picked by name in the config, on the command line, or on the page. Adding one means adding one file. Separate packages can register through Python entry points.

| Family | First entries | Room for |
|---|---|---|
| Simulator | Built-in | An external simulator as an optional add-on. It writes the same topics in place of the physics and LiDAR modules |
| Physics model | Kinematic bicycle, dynamic single-track | Two-track, others |
| Assist: braking | Room along the car's curve, time to collision | Others |
| Assist: steering | Off the walls, along a line | Others |
| Assist: recovery | Back out, with four ways to steer | Others |
| Driver: reactive | Wall following with the whole scan or with two beams, follow-the-gap, the same as in blaze_racer, disparity extender, potential field | Others |
| Driver: map-based | Pure pursuit, Stanley | LQR, Frenet overtaking, MPC, MPPI |
| Driver: learning-based | Runner for a trained policy | Imitation, reinforcement learning |
| Driver: hybrid | Race line plus reactive avoidance, several race lines | Learned corrections on a classical driver |
| Odometry | Sensored and sensorless presets | EKF |
| Localization | Particle filter, scan matching | Others |
| Mapping | Scan matching with a pose graph | Others |

The driver with several race lines follows a main one. When something blocks it, the driver moves to the best clear alternative, and returns once the main line is free.

A driver declares what it needs: LiDAR, map, race line, pose, or model file. The page only offers drivers whose needs are met.

## Live tuning and switching

Everything here works from the page while the simulation or car keeps running.

### Tuning

- The page builds its controls from each module's declared parameters: sliders, switches or lists, with units, limits and a short description.
- A change applies on the module's next step. The module checks it, and the page shows the value actually in use.
- **Save** writes the values to the config file. **Reload** returns to the saved ones. Named presets can be kept per track or car.

### Switching

| Switch | What carries over |
|---|---|
| Driver | The car keeps its pose and speed, and the driver the settings that both have. The new one takes over at its first valid command. If none arrives within the stale-command limit, the car stops |
| Assist method | Mode, strength and priority |
| Physics model | Pose, speed and steering angle |
| Localization | The last estimated pose becomes the new starting point |
| Odometry preset | The current pose |
| Race line | The driver moves to the nearest point on the new line |
| Map or simulator | Resets the car to the start line. The app and page stay up |

- Start, pause and driver selection are separate controls, so a driver can be picked and tuned while the car is held still.
- Only the selected driver runs, to save CPU. Others can run in the background to compare what they would have done.
- A driver that crashes stops the car and shows its error on the page. The rest keeps running.

## Recording and analysis

A run is kept in one file, to be watched, repeated exactly, compared with others, and tried again from any moment. [Recording](recording.md) explains what is built. It is made in three rounds:

| Round | What | State |
|---|---|---|
| 1 | Record in the simulator and on the car, with everything on at first and a switch for each kind of data. A page to watch the runs. Repeat one and compare every value | Built |
| 2 | Compare up to 6 runs: a table, charts along the lap or over time, all cars on one map, and an export as CSV | Next |
| 3 | From any moment of a run, try another driver or other values. In the simulator the car takes its new path. For a real car it shows what would have been asked for, and where that leads in the next second | [Built](recording.md#try-again-from-here) |

- **Why only the next second** for a real car: on another path, its LiDAR would have seen something else, and that was not recorded.
- **Everything is recorded unless switched off,** so that a question that comes up later can still be answered.

## Benchmarks

A benchmark runs a set of drivers over a set of tracks, physics models and seeds, without the page and faster than real time when the machine allows.

| Measured | Examples |
|---|---|
| Speed | Lap time, best and average |
| Safety | Wall contacts, laps completed, closest distance to a wall |
| Assists | Share of the time one steps in, false alarms, speed at the wall |
| Tracking | Distance and speed error from the race line |
| Position | Localization error against the true pose |
| Cost | Compute time per step, and the delay from a scan to the command based on it |

Drivers can run with and without assists. An assist can hide a driver's mistakes, so a result names the ones that were on.

### Live comparison

The same comparison can be watched on the page while it runs.

- Each entry is a car on the same map, with its own color, driver, physics model and settings. The cars pass through each other, so none disturbs another.
- A table shows what is being compared: the settings that differ, then lap time, gap, speed, wall contacts and compute time for each car, updated live.
- Time can be paused, slowed down or sped up, as for a single car.
- A finished run can be watched again in the same view, with every car starting at the same moment.

### Results

Results are saved with the settings, seed, package version and machine used, so a run can be repeated. The page compares runs side by side. Lap results are comparable across machines; compute times are not.

## Options per part

### Core

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| Runtime | One process, one thread per module, latest-value topics with a single writer. Heavy jobs in worker processes | Simple to write and debug. Python threads share one interpreter lock, so heavy work must stay out of the main process | **All processes with shared memory:** steadier timing, more complex. **One asyncio loop:** a slow step blocks everything. **ZeroMQ:** splits across machines, adds copying and a dependency |
| Python | 3.11+ | Built-in TOML reader, and precise sleep timers on Windows | **3.12+:** tracks the newest NumPy and SciPy, drops older setups |
| Speed | NumPy and SciPy, with numba through a `fast` extra | Installs anywhere, and the slow loops can still be compiled | **Cython or Rust:** fastest, but needs a compiler or prebuilt wheels per platform |
| Config | TOML files with pydantic parameter models, saved with `tomlkit` | Limits and descriptions become page controls, and comments survive saving | **YAML:** familiar from ROS, looser typing. **Plain dataclasses:** no dependency, but validation is written by hand |
| Recording | [MCAP files](recording.md#the-file), with a writer and reader of our own | Other tools can read the numbers in them. The official package needs `lz4`, which has nothing ready to install for Python 3.15 | **NPZ:** simple, but poor for mixed-rate streams. **Custom format:** more code, no outside tools |
| Releases | One package on GitHub. A tag builds and tests it and prepares a draft, which a person publishes | No account or secret needed, and nothing goes public unseen | **PyPI:** a shorter install command, needs an account, and an uploaded file can never be replaced. **A maintained branch per release:** old versions keep getting fixes, each copied and tested by hand. **Separate packages:** install single features, but their versions must be kept working together |

### Browser

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| Server | Starlette with one WebSocket: binary scans, JSON state | Pushes data as it arrives. One connection means one place to check who may do what | **FastAPI:** adds a documented HTTP API and more dependencies. **HTTP polling:** simpler, more requests and delay |
| Page | Plain JavaScript modules and a canvas map | No build step, and it ships inside the Python package | **WebGL renderer:** faster with many points, more code |
| Map drawing | Modules publish shapes in named layers | A new module appears on the map without changing the page | **Drawing code per module:** more control, page changes every time |

### Simulation

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| Physics model | Kinematic bicycle, then dynamic single-track with tire saturation | The first is enough for low speed, and the second shows sliding at race pace | **Two-track:** models each wheel, needs more measured values |
| LiDAR | Distance-field ray marching: 1081 beams, 270°, 40 Hz, with noise | Fast in both NumPy and numba, and matches a Hokuyo UTM-30LX-EW | **Exact grid traversal:** precise at grazing angles, slow in NumPy. **Lookup table:** fastest, uses more memory and setup time |
| Track generator | Random closed loop from a smoothed spline | Short, and repeatable from a seed | **Voronoi-based loop:** more varied shapes, more code |
| Opponents | Extra simulated cars, each running any driver | Reuses the driver family | **Replayed trajectories:** repeatable, but they do not react |

### Assists

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| How they join in | Each writes advice, and `control` lays it over the command by strength and priority | They run side by side, and one that fails is left out | **One after the other:** each changes the command and passes it on. Simple, but each adds delay, and one that fails breaks the chain. **One takes over at a time:** no mixing, so the car cannot brake and steer at once |
| When to brake | Room along the car's curve | Hardly any false alarms at 3 m/s, also on narrow tracks: 2% of a lap on ICRA 2025 | **Time to collision:** simpler, but it takes the way straight ahead: it brakes in bends, 19% of a lap on ICRA 2025, and misses some walls the car turns into. **A fixed time to collision:** simplest, but too early when slow and too late when fast |
| How to brake | A speed limit that falls with the room | Brakes smoothly, holds the car, and lets go when the way is free | **Full brakes to a standstill:** shortest stop, but rough, and needs a rule for letting go |
| Staying off the walls | Two moves ahead: is there a way out if the driver goes on for a moment? If not, the closest angle that has one | Leaves a good driver alone: it steers 3% of a lap on ICRA 2025 at 3 m/s. Reuses the curves of the brakes | **One move:** half the code, but it steers 25% of that lap, since a bend is not one curve. **Pushing away from near walls:** short, but it always pushes a little, and swings in narrow places |
| Staying near a line | Pure pursuit, when the driver leaves a corridor around the line | Short, and at a width of 0 it follows the line by itself | **Stanley:** closer to the line, but nervous when slow |
| Recovery | Back up a little, then give the car back | Needs only the LiDAR, and a memory of the last meters for what is behind | **Planning a way out:** gets out of tighter places, needs a map of the surroundings and more time |

The guides have all measurements: [braking](../guides/safety/emergency_braking.md#how-well-it-works), [steering](../guides/safety/steering_assist.md#how-well-it-works), [recovery](../guides/safety/recovery.md#how-well-it-works), and [all together](../guides/safety/all_together.md#why-it-takes-all-three). At 6 m/s, braking by the room along the curve missed 2 of 40 crashes: the tires slide, and the odometry measures speed and turning but not the slide.

### Driving

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| Reactive | Wall following, follow-the-gap, then disparity extender | They need only LiDAR, so they can drive before maps or localization exist. The disparity extender is the fastest, and gets past boxes | **Potential field:** as smooth as follow-the-gap, but it stops before a box straight ahead. Built as well |
| Following a wall | The nearest part of the wall to a place ahead, from the whole scan | Sees corners, bulges and boxes: 120 of 120 random tracks without a contact, and every square corner | **Two beams and PID:** short, and the way it is usually taught, but blind to corners that turn away from its wall. Built as a second method |
| Race line | Minimum curvature with SciPy bounded least squares, plus a friction-limited speed profile | No extra dependency | **OSQP or Clarabel:** faster solvers with hard limits. **Minimum time with CasADi:** quicker laps, heavier and slower to plan |
| Line following | Pure pursuit, then Stanley | Few parameters, well understood | **LQR:** smoother at speed, needs a model. **PD with feedforward:** simple, more tuning |
| Overtaking | Frenet path sampling | Works with any race line and is easy to inspect | **Switching between planned race lines:** each line is already optimized, but there are only a few. **Shifting the race line with a spline:** cheaper, fewer choices |
| MPC | Linear time-varying MPC with OSQP | Quick, predictable solves | **CasADi nonlinear MPC:** more accurate, slower. **MPPI:** no solver and easy to extend, needs many rollouts |
| Learned policies | Run with ONNX Runtime, train elsewhere through a Gymnasium wrapper around the simulator | Keeps training libraries out of the install | **PyTorch in the stack:** trains and runs in one place, large and not available everywhere |

### Position and mapping

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| Odometry | Separate speed and turning sources, see [below](#odometry-with-a-vesc) | Works with sensored and sensorless motors | **EKF:** blends sources, more to tune |
| Localization | Particle filter, then scan matching | Recovers from a wrong start, and its cost is set by the particle count | **EKF on top:** smoother pose between scans |
| Mapping | Offline from a recording first, then live | No real-time limit, and one drive can be mapped again with other settings | **ICP matching:** simpler, drifts in plain corridors. **Import only:** needs another tool |
| Opponent detection | Compare the scan with the map, then track with a Kalman filter | Separates cars from walls | **Clustering without a map:** works anywhere, more false detections |

### Hardware

| Part | Recommended | Why | Alternatives |
|---|---|---|---|
| VESC | Own driver on `serialx`, over USB | Few commands are needed, and packet code can be tested without hardware. `serialx` is actively maintained on all three systems | **`pyserial`:** long proven, but its last release is from 2020. **Third-party VESC package:** less code, depends on its upkeep |
| Hokuyo LiDAR | Own SCIP 2.0 driver over TCP | Same reasons | **Third-party package:** same trade-off |
| Gamepad | Browser Gamepad API in simulation, `/dev/input/event*` on the car | No install on a laptop, and no Wi-Fi between pad and car. The older `/dev/input/js0` is missing on JetPack 6 | **pygame-ce:** one path for both, larger dependency |
| Python on the car | [uv](https://docs.astral.sh/uv/) | Ubuntu 22.04 and older come with a Python that is too old. uv puts another one beside it, with the same commands everywhere | **Docker:** the whole system comes along, and devices have to be passed in. **Building Python:** slow on a small computer |

Gamepads to support: PlayStation 4, Xbox One, Logitech F710 and 8BitDo Ultimate 2C Wireless. On the car, each one gets a small layout file, so adding another needs no code.

## Choices that may change with performance

Each sits behind an interface, so changing it does not touch the modules.

| Choice | Measured by | Proposed limit | Switch to |
|---|---|---|---|
| Threads | Control loop lateness, shown on the page | 5 ms at the 99th percentile | That module in its own process, using the same topic calls |
| NumPy | Time per call | The sensor period, 25 ms at 40 Hz | numba |
| Canvas | Page frame rate with all layers on | 30 fps | A WebGL renderer drawing the same layers |

### Switching to numba

Set `backend` in the config or pass `--backend`:

| Value | Effect |
|---|---|
| `auto` (default) | Uses numba when it is installed, otherwise NumPy |
| `numpy` | Always NumPy |
| `numba` | Always numba, with a clear error if it is missing |

The page shows which one is active. The same tests run on both.

## Map format

Maps can be copied to and from the F1TENTH stack without conversion.

- **Files:** a folder per track with `<track>.yaml` and `<track>.png`. Both share one name, because the F1TENTH gym finds the image from the YAML's name.
- **YAML fields:** `image` (relative path), `resolution`, `origin`, `negate`, `occupied_thresh`, `free_thresh`.
- **Pixels:** pure black and white, with unknown areas black. Tools disagree on gray: the gym reads it as free.
- **Extras:** PySSARV data, such as the start line, goes in `<track>.toml`, which other tools ignore.
- **Race lines and centerlines:** CSV with the columns used by the public F1TENTH racetracks.

  | File | Columns |
  |---|---|
  | Race line | `s_m; x_m; y_m; psi_rad; kappa_radpm; vx_mps; ax_mps2` |
  | Centerline | `x_m, y_m, w_tr_right_m, w_tr_left_m` |

- **Import:** also accepts PGM and TIFF. If the YAML's image path is from another machine, the image beside the YAML is used.

## Real car

Only two modules know that they are in a simulator: `physics` and `lidar`. On the car, `vesc` and `hokuyo` take their places, and the control, drivers and assists stay as they are. It is built in three rounds, each tried on the car before the next:

| Round | Result | Does the car move? | State |
|---|---|---|---|
| 1 | The VESC, LiDAR and gamepad are found, read and [checked](car.md) | No | Built |
| 2 | Calibration, virtual laps with the real wheels turning, then driving by hand. One command starts a whole setup | On a stand, then slowly on the floor | [Virtual laps](car.md#on-a-stand) and [driving while a button is held](car.md#drive-the-car) are built, by hand and with a driver |
| 3 | Assists and drivers on the car, ready for a competition | Slow laps, then faster | |

### The settings of a VESC

A VESC sends and takes its settings over the same USB connection as its orders, so most of what is set in VESC Tool can be set from here. Reading, changing, storing and restoring them was tried on a real one with firmware 6.06.

| What | How | State |
|---|---|---|
| Read and judge them | `pyssarv check vesc` | Built |
| Timeout and its brake current | Set at every start, without storing. After a restart, the VESC has its own values again | Round 2 |
| Back up, compare, restore | `pyssarv vesc backup`, `compare`, `restore`. All settings in one file, in the config folder | Built |
| Store what a car needs | `pyssarv vesc set`. It shows the old and new values, and asks first | Built |
| Measure the motor | The VESC does it by itself, and stores the result. Wheels off the ground, and only after a question | Round 2 |
| Update the firmware | Stays with VESC Tool | |

- **Only known bytes are changed,** in layouts whose number is known. Everything else goes back as it came.
- **Never while driving:** to store, the VESC lets go of the motor for a moment.
- **Backed up before, compared after a restart,** since the VESC does not say whether storing worked.

### Hardware in the loop

The same program runs with any mix of real and simulated parts, so problems show up before the car is on the floor.

| Mode | VESC, motor, servo | LiDAR | Shows | State |
|---|---|---|---|---|
| Fake | Simulated, here or on a laptop | Simulated | Whether the car's computer keeps up, and what happens when a device fails | Built |
| Stand | **Real, wheels off the ground** | Simulated | Directions, speed control, real delays, heat. The driver laps a virtual track while the real wheels turn and steer | [Built](car.md#on-a-stand) |
| Dry | Read only | **Real** | What the driver would do, while the car is pushed around | [For a car that stands still](car.md#the-lidar-on-the-page), without its VESC |
| Car | Real | Real | On a stand: what the driver and the assists do with what the car sees. On the floor: driving | [Built](car.md#drive-the-car) |

### What lets the car move

Starting the program never moves the car. One setting, `go`, decides what does. It works with and without a gamepad. `hold` is [built](car.md#drive-the-car).

| `go` | The car moves | With a gamepad | Without |
|---|---|---|---|
| **`hold`** (default) | Only while something is held | One bumper to drive by hand, the other for the driver | On the page: the driving keys, or a button to hold for the driver |
| **`start`** | From one press until Stop | Its start button | The page's Start button, or Enter in the terminal |

- With `start`, something that can stop the car has to stay connected: the page, a gamepad or the terminal. If the last one is lost for a second, the car stops.
- The VESC's own timeout stops the car when the computer goes silent. The car does not go with [settings](#the-settings-of-a-vesc) that would let it roll on.
- **A gamepad that comes back counts only after everything on it was let go.** The same after a stop.

## Odometry with a VESC

Speed and turning sources are chosen separately, with a preset per motor type.

| Preset | Speed from | Turning from |
|---|---|---|
| Sensored, built | VESC telemetry (ERPM) | IMU yaw rate, or commanded steering |
| Sensorless | Commanded speed, limited by acceleration. Telemetry optional above a set speed | IMU yaw rate, or commanded steering |

The simulator produces the same signals, including poor low-speed telemetry, so both presets are tested before the car.

## Rates

How often each part runs decides how well the car drives, so every rate is a parameter, and the page always shows the measured value next to the one asked for.

| Part | Rate | Why |
|---|---|---|
| Physics | 100 Hz, in 5 ms steps inside | Smooth motion, and the tire model stays stable |
| Command priority | 100 Hz | Adds at most 10 ms of delay |
| LiDAR | 40 Hz | As the Hokuyo UTM-30LX-EW and UST-10LX |
| VESC | 100 Hz | As fast as commands come |
| Odometry | 100 Hz | As fast as the VESC measures |
| Assists | 100 Hz | They follow the car between two scans. At 8 m/s it moves 20 cm in that time |
| Driver | 40 Hz | Once per scan |
| Page | 60 Hz | Smooth to watch. It never slows the car down |

For each module, the page shows its rate, how late its steps start, how long they take, its load, and the steps it missed.

## Access from other devices

The car drives without a screen, so its page is opened from laptops and phones on the same network. At a race, that network also holds other cars and other teams.

| Risk | Answer |
|---|---|
| Someone opens the wrong car's page | Every car has a name, and its own keys |
| Someone else drives the car | One key to watch and another to control. Sharing is off by default |
| Two developers drive at once | One page is in control. Taking over is a deliberate click, and shows on every page |
| Another website sends commands through a developer's browser | Connections are only accepted from the car's own page |
| Someone listens on the network and reads a key | An SSH tunnel, which is encrypted |
| The network fails | The car stops after 0.25 s without a command. A gamepad that is connected to the car directly does not need the network |

For encryption without a tunnel:

| Option | For | Against |
|---|---|---|
| **SSH tunnel (recommended)** | Works today with no setup beyond an account on the car | One command to type, and awkward on a phone |
| HTTPS with the car's own certificate | One link, also on phones. Browsers then allow gamepads too | A browser warning on first use, and certificates to manage |
| A private network such as WireGuard | Covers every service on the car | Software on every device |

## Safety rules

These apply from phase 1.

- **Priority:** gamepad, then keyboard, then a program from outside (topic `program`), then the driver (topic `driver`).
- **Stale commands:** anything older than 0.25 s stops the car.
- **Assists:** they only advise. Stop wins over them, a person can always reverse, and advice older than 0.25 s is left out.
- **Go:** a real car moves only [when a person says so](#what-lets-the-car-move).
- **Checks:** what looks at the car's parts never moves them.
- **Network:** the page is local by default. Opening it to other devices is opt-in and needs a key, since it can drive the car.
- **Walls:** the simulator detects contact. The car slides along the wall or stops, as set.

## Known issues

| Issue | Seen on | Until it is solved |
|---|---|---|
| **8BitDo Ultimate 2C Wireless over its USB-C dongle:** the Mac only finds it in D-input mode, and the browser then reports no standard layout, so the page cannot use it | Intel Mac | Connect it over Bluetooth |

A layout file for the gamepad, as [on the car](car.md#gamepads), would solve it: which axis steers, and which ones are the triggers.

## Build order

Each phase ends with something to run and see, plus tests. Phases 0 to 3 are built, and phases 4 and 5 have begun.

| # | Phase | Done when |
|---|---|---|
| 0 | Packaging, runtime core, registries, live parameters, backend switch | A demo module publishes at its set rate, and is retuned and swapped while running. Tests pass on both backends, on macOS, Windows and Linux |
| 1 | Maps, simulator, page | A simulated car is driven with WASD and its LiDAR hits are drawn. The physics model is switched and tuned while driving. An algorithm drives from Python. An F1TENTH map loads unchanged, and a saved one follows the same format |
| 2 | Driver assistance | Each assist is tuned, switched, and combined with the others and with any driver. Driving straight at a wall ends in a stop before it. The steering assist keeps the car off the walls, or near a line. A crashed car backs out and drives on. A guide explains each assist |
| 3 | Reactive driving | Drivers use the same input as an algorithm in Python. Follow-the-gap laps a track unaided, then hands over to the disparity extender mid-lap. Parameters tune live, and the keyboard overrides. A tutorial shows how to write a driver |
| 4 | Real car | Its parts are found and read. Checks with the wheels off the ground pass, and the wheels lap a virtual track. Then the car drives laps by itself, started with one command |
| 5 | Recording, analysis, benchmarks | A run is recorded, watched, repeated exactly and compared with others. It is tried again from a moment with other settings. Two drivers are benchmarked on the same tracks and seeds, and repeating the run gives the same laps. The two are also watched side by side, live and at another speed |
| 6 | Race line and following | A line is planned and followed on the true pose, with lap time shown |
| 7 | Odometry and localization | The same laps run on the estimated pose with both odometry presets, with the error reported |
| 8 | Mapping | A map built from a recorded lap is saved and raced on |
| 9 | Opponents, detection, overtaking | The car passes a slower opponent without contact, by leaving its race line and by switching to another one |
| 10 | MPC | It is compared with pure pursuit on the same track |
| 11 | Learning-based and hybrid drivers | A trained policy laps a track it was not trained on |

- Phases 5 and 6 can swap.
- New family entries can be added any time after their family exists.

## Releases

Each group of phases ends with a release, so that people can use what is there without waiting for the rest, or without having it.

| Release | Phases | Adds |
|---|---|---|
| **0.1.0** | 0, 1 | The simulator |
| **0.2.0** | 2 | Emergency braking, steering help, recovery after a crash |
| **0.3.0** | 3 | Drivers that need no map: following walls and gaps, and a potential field |
| 0.4.0 | 4, and the first part of 5 | The real car, and recording and comparing runs |
| Benchmarks | 5 | Benchmarks over many tracks and seeds, and several cars side by side |
| Race line | 6 | Planning a line and following it |
| Position and mapping | 7, 8 | Odometry, localization, building maps |
| Racing others | 9 | Opponents, detection, overtaking |
| Advanced drivers | 10, 11 | MPC, learning-based and hybrid drivers |

- **A release holds everything built so far.** To have the simulator and nothing else, stay on 0.1.0. To have it with the assists but without drivers, stay on 0.2.0. To have it with drivers that need no map, stay on 0.3.0.
- **Numbers** follow the order in which groups are finished: 0.5.0 is the one after the real car, whichever it is. Fixes count up the last number, as in 0.1.1.
- **Old versions** stay available. They get a fix only when it is worth it to the people who stay on them.

[Releasing](releasing.md) has the steps.
