# Real car

How to connect a VESC, a Hokuyo UST-10LX and a gamepad, check that they work, and drive the car: on a stand first, then on the floor. Only [`pyssarv sim --stand`](#on-a-stand) and [`pyssarv car`](#drive-the-car) move anything.

**Contents:** [Overview](#overview) · [Install](#install) · [The VESC](#the-vesc) · [The LiDAR](#the-lidar) · [Gamepads](#gamepads) · [Checks](#checks) · [The LiDAR on the page](#the-lidar-on-the-page) · [On a stand](#on-a-stand) · [Drive the car](#drive-the-car) · [From a laptop](#from-a-laptop) · [Without a car](#without-a-car) · [Settings](#settings) · [Use it from Python](#use-it-from-python) · [What they say to each other](#what-they-say-to-each-other)

---

## Overview

```mermaid
flowchart LR
    B["Battery"] --> V["VESC"]
    B --> L["LiDAR, 10 to 30 V"]
    B --> C["Computer"]
    C <-- "USB" --> V
    C <-- "network cable" --> L
    G["Gamepad"] -- "USB or Bluetooth" --> C
    V -- "3 wires" --> M["Motor"]
    V -- "servo plug" --> S["Steering servo"]
```

| Part | What it does | Talks through |
|---|---|---|
| VESC | Runs the motor at the speed it is told, and turns the servo. Measures speed, distance, currents, voltage, temperatures, and turning if it has an IMU | USB, as a serial port |
| Hokuyo UST-10LX | Measures the distance to everything within 270°, 40 times a second | Network cable |
| Gamepad | Lets a person drive | USB, its own receiver, or Bluetooth |

## Install

[uv](https://docs.astral.sh/uv/) brings its own Python and leaves that of the system alone. The commands are the same on every system:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/Israel-Charles/pyssarv.git
cd pyssarv
uv venv --python 3.13
uv pip install -e ".[fast]"
source .venv/bin/activate
pyssarv check
```

If `git` or `curl` is missing on Ubuntu: `sudo apt install -y git curl`. On Windows, the first line is `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`, and the one before the last is `.venv\Scripts\activate`. Open a new terminal after installing uv.

| System | Its own Python | On a Jetson with |
|---|---|---|
| Ubuntu 26.04 | 3.14 | |
| Ubuntu 24.04 | 3.12 | JetPack 7 |
| **Ubuntu 22.04** | 3.10, too old | JetPack 6 |
| Ubuntu 20.04 | 3.8, too old | JetPack 5 |
| Ubuntu 18.04 | 3.6, too old | JetPack 4 |

### Permission on Linux

Linux keeps serial ports and gamepads from normal users. One file changes that for the VESC and for gamepads:

```sh
sudo cp src/pyssarv/car/99-pyssarv.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
```

Then plug them in again. The file also names the VESC `/dev/vesc`, stops ModemManager from talking to it as if it were a modem, and gives 8BitDo gamepads in X-input mode a driver on kernels that do not know them.

## The VESC

### Set it up once

1. In [VESC Tool](https://vesc-project.com/vesc_tool), update the firmware. PySSARV works with 5.03 and newer.
2. Run its motor setup with the **wheels off the ground**. It measures the motor and asks for the battery.
3. Close VESC Tool. Only one program can use the port.
4. `pyssarv vesc set` stores what else a car needs, and `pyssarv check vesc` says what is left to do.

| Setting | In VESC Tool | Default | For a car | Why |
|---|---|---|---|---|
| `timeout` | Timeout | 1000 ms | **150 ms** | For this long, the motor drives on when the computer goes silent |
| `timeout_brake` | Timeout Brake Current | 0 A | **5 A**, [then measured](#the-timeout-brake-current) | At 0, the car then only rolls out |
| `servo_output` | Enable Servo Output | off | **on** | Without it there is no steering |
| `app` | APP to Use | uart | uart or none | The ones with ppm need the pin that the servo is on |
| `allow_braking` | Allow Braking | on | **on** | Without it, a lower speed only lets the car roll |
| `ramp` | Ramp eRPMs per second | 25000 | **40000** | It limits speeding up and braking, to about 5 m/s² at 25000. The car needs at least its `max_braking` × `erpm_per_mps` |
| `min_erpm` | Minimum ERPM | 900 | | Below it, the motor is let go. The lowest speed in [the settings](#settings) has to be above it |
| `cut_start`, `cut_end` | Battery Voltage Cutoff Start, End | 10 V, 8 V | 3.4 V and 3 V for each cell | From the first one down the motor gets less current, and none below the second |

PySSARV reads them each time it connects. With a timeout above 250 ms, no brake current, no servo output, one of the ppm apps, or Allow Braking off, it does not drive, and says what to change.

### Show, save and change its settings

| Command | What it does |
|---|---|
| `pyssarv vesc` | Shows the settings above, and what a car needs |
| `pyssarv vesc set` | Stores what a car needs |
| `pyssarv vesc set timeout=100 ramp=50000` | Stores these values |
| `pyssarv vesc set --cells 3` | Fits the voltage limits to a battery with 3 cells |
| `pyssarv vesc backup first_car` | Saves all settings of the VESC in a file. Without a name, it gets the date |
| `pyssarv vesc compare first_car` | Shows what differs from a backup. Without a name, from the last one |
| `pyssarv vesc restore first_car` | Puts a backup back. Without a name, the last one |

```
  setting         now            new
  allow_braking   off            on
  ramp            25000 ERPM/s   40000 ERPM/s
  timeout         1000 ms        150 ms
  timeout_brake   0 A            5 A

The VESC restarts after that. Leave the battery and the cable connected.
Store this in the VESC? [y/N] y
  saved what it had: config/vesc_backups/2026-01-31_10-15-00.toml
  stored. It restarts now, which can take 15 s
Done. The VESC still has these settings after the restart.
To go back to what it had: pyssarv vesc restore 2026-01-31_10-15-00
```

- **It asks first,** and saves what the VESC had.
- **It restarts the VESC and compares,** since only that shows whether the settings were kept.
- **Not while the motor turns,** since the VESC lets go of it to store.
- **A backup holds everything,** also what was measured for the motor. It fits only the same firmware version. After an update of the firmware, run the motor setup again.
- **Everything else stays as it is.** With a firmware whose settings PySSARV does not know, it changes nothing. It knows the releases from 5.03 to 7.00.

### The timeout brake current

This is what the VESC does by itself when the computer has gone silent: the program crashed, the cable came out, or the computer lost power. It turns the motor into a generator, which slows the wheels. More current brakes harder, forward and in reverse.

- **0 A** lets the motor turn freely. The car rolls until something stops it.
- **Too much** locks the wheels. The car then slides, and turning the wheels would not help.

Stopping distance = speed × timeout + speed² / (2 × braking). At 3 m/s:

| Timeout | Braking | Before braking | While braking | Total |
|---|---|---|---|---|
| 1000 ms | None | 3 m, still driven | Rolls out | More than 3 m |
| 150 ms | Gentle, 2 m/s² | 0.45 m | 2.25 m | 2.7 m |
| 150 ms | Firm, 4 m/s² | 0.45 m | 1.1 m | 1.6 m |

How much current that takes depends on the motor, the gears, the tires and the weight. Begin with 5 A, and never leave it at 0: `pyssarv vesc set timeout_brake=5`. The servo has no timeout: it stays where it was.

### Motors with and without a sensor

A motor with a sensor knows its speed from standstill on. Without one, the VESC works it out from the voltage of the turning motor, which is too weak at low speeds. Such a motor starts with a jerk, and has a speed below which it does not run smoothly.

## The LiDAR

| Hokuyo UST-10LX | |
|---|---|
| Scan | 270°, 1081 beams, 0.25° apart, 40 per second |
| Range | 0.06 to 10 m on white, 4 m on a dark surface |
| Accuracy | ±40 mm |
| Power | 10 to 30 V, 150 mA, and 450 mA while it starts |
| Start | Up to 10 s. The blue light blinks until it is ready |
| Address | `192.168.0.10`, port 10940 |

- **Dark, shiny and glass walls** can send nothing back. This looks the same as nothing being there.
- **Mount it on metal,** since it needs a heat sink. Hokuyo recommends a plate of 200 × 200 × 2 mm.
- **Keep it out of direct sun,** and nothing within 6 cm of its window.
- **A 3-cell battery** falls to 10 V when it is nearly empty. Then the LiDAR stops, so give it 12 V from a converter.
- **It is not a safety device,** as Hokuyo says itself.

| Wire | Goes to |
|---|---|
| Brown | Plus, 10 to 30 V |
| Blue | Minus |
| Orange, light blue, red, gray | Nothing. They are the sync output and the reset of the address |

### Give the computer an address beside it

The LiDAR has a fixed address and gives out none. The computer needs one that begins with `192.168.0.` too. `pyssarv check lidar` prints the commands with the right names in them.

**Ubuntu with a desktop, and Jetsons.** This lasts, and leaves the Wi-Fi as it is:

```sh
sudo nmcli connection add type ethernet ifname eth0 con-name lidar ipv4.method manual ipv4.addresses 192.168.0.15/24 ipv4.never-default yes ipv6.method ignore
sudo nmcli connection up lidar
```

`ip -brief link` lists the names. The network port may be called `eth0`, `eno1` or `enp3s0`.

**Ubuntu Server.** Put this into `/etc/netplan/60-lidar.yaml`, then run `sudo netplan apply`:

```yaml
network:
  version: 2
  ethernets:
    eth0:
      addresses: [192.168.0.15/24]
      optional: true
```

**macOS:** `sudo networksetup -setmanual "USB 10/100/1000 LAN" 192.168.0.15 255.255.255.0`, with the name that `networksetup -listallnetworkservices` shows.

If that port already has an address for something else, this adds a second one until the next restart. `networksetup -listallhardwareports` shows its name, such as `en6`:

```sh
sudo ifconfig en6 alias 192.168.0.15 255.255.255.0
```

**Windows,** in PowerShell as administrator: `New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.0.15 -PrefixLength 24`, with the name that `Get-NetAdapter` shows.

### When the Wi-Fi uses the same addresses

Many routers also use `192.168.0.x`. The computer may then look for the LiDAR on the Wi-Fi. This sends only the LiDAR's address through the cable:

```sh
sudo nmcli connection add type ethernet ifname eth0 con-name lidar ipv4.method manual ipv4.addresses 192.168.0.15/32 ipv4.routes "192.168.0.10/32" ipv4.never-default yes ipv6.method ignore
sudo nmcli connection up lidar
```

If something on the Wi-Fi has the address `192.168.0.10`, it cannot be reached meanwhile.

## Gamepads

On Linux, PySSARV reads a gamepad that is plugged into the car's computer by itself. On Windows and macOS, the browser reads it, as in the [simulator](simulator.md#gamepads).

| Gamepad | Notes |
|---|---|
| Logitech F710 | Its switch on **D** works on more systems. Then the right stick is the throttle, since its triggers are only on or off |
| Xbox One | On a cable, or Bluetooth |
| PlayStation 4 | On a cable, or Bluetooth |
| 8BitDo Ultimate 2C, and most others of 8BitDo | On Bluetooth, or its receiver in D-input mode: works by itself. In X-input mode, older kernels such as those of Ubuntu 20.04 need the [file for Linux](#permission-on-linux). Models without analog triggers have the throttle on the right stick |
| Others | Work if Linux names their buttons in its [standard way](https://docs.kernel.org/input/gamepad.html) |

Each layout is a small file in [src/pyssarv/car/gamepad](../src/pyssarv/car/gamepad/__init__.py), and a new file adds a gamepad. `pyssarv check gamepad` shows its id and the numbers of its buttons.

## Checks

| Command | What it does |
|---|---|
| `pyssarv check` | Everything below, one after the other |
| `pyssarv check computer` | Drives a simulated car for 10 s through a pretend VESC and LiDAR, to see whether this computer keeps up |
| `pyssarv check vesc` | Finds the VESC, reads it and its settings, then shows live what it measures |
| `pyssarv check lidar` | Connects to the LiDAR, then draws live what it sees, as text. [The page](#the-lidar-on-the-page) shows more |
| `pyssarv check gamepad` | Finds the gamepad, then shows live what is pressed |

Nothing moves, and each problem comes with what to type or do. `--address` tries another port or address than the one in the settings.

```
VESC
  ok       VESC 60_MK6 with firmware 6.05, on /dev/ttyACM0
  ok       answers in 1.1 ms
  ok       battery 11.8 V, about 68% of 3 cells, board 25 °C, motor 25 °C
  ok       IMU, with its z up
  PROBLEM  when the computer goes silent, it drives on for 1000 ms, then only lets the car roll
           pyssarv vesc set timeout=150 timeout_brake=5

LiDAR at 192.168.0.10
  PROBLEM  no answer from tcp://192.168.0.10:10940: this computer has no address beside the LiDAR's, 192.168.0.10
           sudo nmcli connection add type ethernet ifname eth0 con-name lidar ...
```

What to look at while they show live:

- **VESC:** push the car forward by hand. Speed and distance have to go up. If they go down, set `motor_reversed`.
- **LiDAR:** compare the picture with the room. If left and right are swapped, set `upside_down`.
- **Gamepad out of reach:** hold a bumper, then take the battery out, or walk away. Some receivers go on sending the last state, with the bumper still held, and no program can tell. Do not rely on such a gamepad to stop the car.

## The LiDAR on the page

```sh
pyssarv sim --lidar
```

The page then shows what the real LiDAR sees, 40 times a second. The car stands on an open floor and faces up. Its motor is left alone, so nothing moves.

| Look at | It should |
|---|---|
| The dots | Look like the room. Red is near, violet is far, and the rings are 1, 2, 5 and 10 m from the LiDAR |
| **Scans** | Be 40 per second |
| **Beams that hit** | Be near 100% in a room. Glass, black and shiny things send nothing back |
| **Ahead**, **Left**, **Right** | Match a tape measure, within 4 cm |
| A hand on the left | Show up on the left, also under **Nearest**. If not, switch `upside_down` on the Tune tab, under `hokuyo`, and Save |
| <kbd>V</kbd> | Show the same from the car |
| <kbd>G</kbd> | Switch the driver on. **Asked**, **Steering** and the front wheels on the page show what it would do in this room |

- **When the LiDAR is gone,** the page says so and shows nothing old. It goes on by itself when the LiDAR is back.
- **One program at a time:** the LiDAR does not answer `pyssarv check lidar` while the page uses it.
- **With the wheels turning:** [`pyssarv car`](#drive-the-car).
- **Another address:** `pyssarv sim --lidar 192.168.0.11`. This also shows the LiDAR of `pyssarv fake`, with `--lidar 127.0.0.1`.
- **On a map:** with `--map` the car stands on it. **Place car** puts it where it really is, to compare the walls.

## On a stand

The motor and the steering are real, the track and the LiDAR are simulated. The simulated car moves as fast as the real wheels turn, so a driver can lap a virtual track while the car stays where it is.

1. Put the car on a stand with **all wheels off the ground**, so that it cannot fall or roll off. Keep hands and cables away from the wheels.
2. `pyssarv check vesc` should find no problem. With a timeout of 1000 ms, the wheels turn on for a second after a crash of the program.
3. Make an easy track, and start:

```sh
pyssarv generate-map --name easy
pyssarv sim --stand --map easy
```

The wheels are held at first, and the VESC gets no orders. **Once you press Release, real wheels turn.** The steering then goes to its middle. Try these in this order, and correct what is wrong on the Tune tab, under `vesc`. Press <kbd>Space</kbd> before you change `motor_reversed`, and Save at the end.

| Try | Should happen | If not |
|---|---|---|
| Release, nothing else | The front wheels point straight ahead | Change `servo_middle` |
| <kbd>A</kbd> | They steer to the left | Swap `servo_left` and `servo_right` |
| <kbd>A</kbd>, then <kbd>D</kbd>, held | They reach each end, and the servo does not hum there | Bring `servo_left` or `servo_right` closer to the middle |
| <kbd>W</kbd>, briefly | The wheels turn forward | Switch `motor_reversed` |
| <kbd>W</kbd>, held | They run smoothly, and **Real wheels** reaches **Asked** | If they jerk at low speed, raise `slowest` |
| <kbd>G</kbd> | The driver laps the track | Try another method on the Drive tab |

- **To stop:** <kbd>Space</kbd>, closing the page, or Ctrl-C in the terminal.
- **Never faster than `top_speed`,** which is 1 m/s until you raise it.
- **If the VESC drops out,** the wheels stop by its own timeout. When it is back, driving goes on unless the wheels are held.
- **It cannot show** grip, stopping distance, or how far the wheels really steer. In the air, they also speed up faster than on the floor.

## Drive the car

```sh
pyssarv car
```

Everything is real: the motor, the steering and the LiDAR. It does the same on a stand and on the floor, so what was tried on the stand is what drives later. On the page, the car stays in the middle and the room moves around it.

**The car moves only while somebody holds a button.** Let go, and it stops, whatever the driver and the assists want. It starts stopped, and Stop always wins.

| | On the gamepad of the car | On the page |
|---|---|---|
| Release the car | Start | **Release** |
| Drive by hand | **Hold the left bumper.** Right trigger forward, left trigger back, left stick steers | Hold <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> |
| Let the driver drive, once it is on | **Hold the right bumper** | Hold <kbd>H</kbd> |
| Switch the driver on, and off | | <kbd>G</kbd> |
| Stop, until it is released again | B or Circle | <kbd>Space</kbd> |
| [Record](recording.md), and end it | Y or Triangle | <kbd>Y</kbd> |
| Mark a moment in the recording | X or Square | <kbd>M</kbd> |

- **By hand goes first,** and the gamepad of the car before the page. A gamepad connected to the laptop works on the page, with the same buttons.
- **Hold again after a stop:** a bumper that was down while the car was released does not count until it was let go.
- **Recording** is off until you start it. **Save last 2 min** on the page keeps what just happened all the same.
- **Speed:** 1 m/s forward and 0.5 m/s back by hand, under Tune, `control`. Nothing goes past `top_speed` of `vesc`, which is 1 m/s at first.

### Try it without moving anything

`pyssarv car --fake` is the same with a pretend VESC and LiDAR. The gamepad is real, so this shows whether each button does what the table says. Its settings are kept apart, in `config/fake/`.

### On the stand first

All wheels off the ground, and `pyssarv check` without a problem. If the steering was not [set yet](#on-a-stand), do that first. Use a piece of cardboard, not your hands.

| Try | Should happen |
|---|---|
| Release, then nothing | The wheels stand still, and the front ones point straight ahead |
| Hold the left bumper and press the right trigger, then **let go of the bumper only** | The wheels turn, and stop |
| The same, then B. Then <kbd>Space</kbd> on the page | They stop, and stay stopped until released |
| Hold the left bumper with the trigger pressed, and **switch the gamepad off or take its battery out** | They stop. If not, do not rely on this gamepad alone |
| <kbd>B</kbd> for braking assistance, drive forward by hand, and hold cardboard in front | They stop before it |
| <kbd>G</kbd>, hold the right bumper, and bring cardboard closer from one side | The front wheels steer away from it |
| The same, then cover the LiDAR, or pull out its cable | They stop. By hand, the car still drives without its LiDAR |
| Drive forward by hand, and pull out the USB cable of the VESC | They stop by the VESC's own timeout |
| Hold <kbd>W</kbd> on the page, and switch off the Wi-Fi of the laptop | They stop |

- **The room does not move when the wheels turn,** so a driver goes on steering at the same wall. Follow-the-gap and the others can still be judged by where they steer.
- **Leave recovery off here.** It remembers what is behind the car from the way it came, which is wrong while the car stays where it is.

### Then on the floor

1. **Room:** soft walls, such as cardboard boxes, and nobody in the way.
2. **The size of the car:** compare it with Tune, `car_specs`. The drivers and assists keep that much room.
3. **By hand,** slowly. Then steer fully to one side and drive a circle. The wheel angle is atan(wheelbase / radius), with the radius to the middle of the rear axle. Enter it as `angle_left` or `angle_right`.
4. **Braking assistance on,** straight toward a box. Raise its `margin` if it stops too late.
5. **A driver:** <kbd>G</kbd>, then hold the right bumper. One person holds the gamepad, and another watches the page.
6. Raise the speed in small steps: `speed` of the driver, and `top_speed` of `vesc`. Measure the [stopping distance](#the-timeout-brake-current) again each time.

## From a laptop

The computer of the car needs no screen. Its page comes to the laptop through SSH, which is encrypted and needs no key:

```sh
ssh -L 8000:localhost:8000 me@car          # on the laptop, with your user name and the car's address
cd pyssarv && source .venv/bin/activate    # from here on, on the car
pyssarv car
```

Then open <http://localhost:8000> on the laptop. If something else uses port 8000 there, take another one: `-L 8001:localhost:8000`, and open port 8001. In a session without `-L`, PySSARV prints the command that adds it.

- **When the connection is lost,** the keys on the page count as let go after 0.25 s. The gamepad of the car goes on working until the session ends. PySSARV then brakes and ends too.
- **To keep it running without the laptop,** start it inside [tmux](https://github.com/tmux/tmux/wiki): `tmux new -A -s car`. The same command brings it back later.
- **For several people,** `pyssarv car --share` shows links with a key, one to watch and one to control. They are not encrypted.
- **Settings from another computer,** typed there in its `pyssarv` folder: `ssh me@car mkdir -p pyssarv/config`, then `scp config/vesc.toml me@car:pyssarv/config/`.
- **[Recordings](recording.md#from-the-car-to-a-laptop) from the car,** typed on the laptop in its `pyssarv` folder: `scp "me@car:pyssarv/recordings/*.mcap" recordings/`.
- **[What would another driver or setting have done?](recording.md#try-again-from-here)** Try it on a recording first, from any moment, while the car stands still.
- **One program at a time** can use the VESC and the LiDAR. Stop a ROS stack on the car before.

## Without a car

`pyssarv fake` is a simulated car that can only be reached through a pretend VESC and LiDAR. They speak like the real ones, so the software of the car can be tried before the car is built.

```sh
pyssarv fake --share                               # on a laptop
pyssarv check computer --fake 192.168.0.20         # on the car's computer, with the laptop's address
pyssarv vesc --address tcp://192.168.0.20:10941    # the settings of the pretend VESC
```

This way the car's computer has only its own work to do, and the scans come through a real network. Without `--fake`, `check computer` simulates the car as well, which is more work than a real car makes.

## Settings

The files are in `config/`, in the folder you start PySSARV from. A file needs only the values that differ from the default. `pyssarv info` shows where the folder is.

**`config/vesc.toml`**

| Setting | Default | |
|---|---|---|
| `port` | `"auto"` | Such as `"/dev/ttyACM0"` or `"COM3"`. For the UART pins, also set `rate_hz = 50`, since they are slower than USB |
| `erpm_per_mps` | 4600 | How fast the motor turns for each m/s: pole pairs × gear ratio × 60 / tire circumference in meters |
| `motor_reversed` | false | |
| `servo_middle`, `servo_left`, `servo_right` | 0.5, 0.2, 0.8 | Servo positions with the wheels straight, and all the way to each side |
| `angle_left`, `angle_right` | 0.25 rad | Wheel angles there |
| `imu_forward`, `imu_up` | `"x"`, `"z"` | Which way of the VESC points to the car's front, and up. One of x, y, z, or -x, -y, -z |
| `slowest` | 0.2 m/s | Lowest speed at which the motor runs smoothly |
| `top_speed` | 1 m/s | It never drives faster than this |
| `brake_current` | 5 A | Stops the car at the end, and keeps it still |
| `cells` | 0 | How many the battery has. 0 works it out from the voltage. Needed for its charge in percent |

With values from an F1TENTH car's `vesc.yaml`:

| PySSARV | F1TENTH |
|---|---|
| `erpm_per_mps` | `speed_to_erpm_gain` |
| `servo_middle` | `steering_angle_to_servo_offset` |
| `servo_left`, `servo_right` | `servo_min`, `servo_max`, if `steering_angle_to_servo_gain` is negative |
| `angle_left` | (offset − `servo_min`) / gain, without the sign |
| `angle_right` | (`servo_max` − offset) / gain, without the sign |

**The battery in percent** is judged by the voltage of a lithium polymer battery. It is an estimate: between a quarter and three quarters full, the voltage hardly changes. While the motor works, the voltage dips, and the percentage follows only slowly.

**`config/car_control.toml`**

| Setting | Default | |
|---|---|---|
| `forward_speed`, `reverse_speed` | 1 m/s, 0.5 m/s | At full throttle by hand |
| `keyboard_steering` | 0.7 | Share of the full angle that a key asks for |
| `gamepad_curve` | 1.5 | Above 1, the stick is gentler near its middle |

**`config/hokuyo.toml`**

| Setting | Default | |
|---|---|---|
| `address` | `"192.168.0.10"` | |
| `upside_down` | false | |
| `max_range` | 30 m | Hits farther away are left out |
| `fewest_hits` | 10% | With fewer of its beams hitting something, a scan is not used |
| `most_covered` | 20% | With more of its beams ending right at the LiDAR, a scan is not used |

## Use it from Python

The parts of a car are [modules](core.md), like those of the simulator. This reads a pretend car:

```python
import time

from pyssarv.car.fake import FakeCar
from pyssarv.car.hokuyo import Hokuyo
from pyssarv.car.vesc import Vesc
from pyssarv.core import Runtime
from pyssarv.maps import generate
from pyssarv.odometry import ODOMETRY

with FakeCar(generate(), lidar_port=0, vesc_port=0) as fake:
    runtime = Runtime()
    runtime.add("hokuyo", Hokuyo).tune(address=fake.lidar.address)
    runtime.add("vesc", Vesc).tune(port=fake.vesc.address)
    runtime.add("odometry", ODOMETRY, "sensored")
    with runtime:
        time.sleep(1.0)
        print(runtime.read("scan").value.ranges.size)  # 1081
        print(runtime.read("telemetry").value.battery_voltage)  # 11.8
        print(runtime.read("odometry").value.speed)  # 0.0
```

| Module | Reads | Writes |
|---|---|---|
| `Hokuyo` | `car_specs` | `scan`, `draw_lidar`, `hokuyo` |
| `Vesc` | `command`, `hold`, `car_specs` | `telemetry`, `imu`, `vesc` |
| `ODOMETRY`, with `sensored` | `telemetry`, `imu`, `car_specs` | `odometry`, `pose` |

- `hokuyo` and `vesc` tell whether the device answers, what it is, and what is wrong. Each module keeps trying to connect, once a second.
- `Vesc` sends nothing to the motor until something writes `command`. **From then on, real wheels turn.** While `hold` is on from the start, it also sends nothing. It brakes when commands are older than 0.25 s, and when it is closed. With Allow Braking off in the VESC, it only reads.
- `Hokuyo` writes no scan while the LiDAR is gone, covered or blind.
- `sensored` measures what the IMU is off by whenever the car stands, and takes it off.

## What they say to each other

### VESC

Everything is sent in packets:

| Bytes | Meaning |
|---|---|
| 1 | 2 for a short packet, 3 for one with more than 255 bytes |
| 1 or 2 | How many bytes the message has |
| The message | A command number, then its data |
| 2 | Checksum: CRC-16 with polynomial 0x1021, starting at 0 |
| 1 | 3 |

| Number | Message | Data |
|---|---|---|
| 0 | What are you? | Answer: firmware version, name of the board |
| 4 | What do you measure? | Answer: temperatures, currents, speed, voltage, distance, fault |
| 65 | What does your IMU measure? | Answer: acceleration and turning along each axis |
| 14, 17 | What are your motor settings, and your app settings? | Answer: all of them in one block |
| 13, 16 | Store these motor settings, or app settings | The whole block. Answer: only that it was taken |
| 6 | Push with this current | mA |
| 7 | Brake with this current | mA |
| 8 | Hold this speed | ERPM: turns per minute × pole pairs of the motor |
| 12 | Turn the servo | 0 to 1000 |
| 29 | Start again | |

Numbers have their highest byte first. Asking for the values is `02 01 04 40 84 03`. The place of each setting in its block changes with the firmware, and the number at the start of the block tells which layout it has. A VESC does not take a block with another number. The same packets work on the UART pins, at 115200 baud. A VESC can also be reached on a CAN bus, or controlled through its PPM and ADC pins like a remote control. PySSARV does not use these.

### LiDAR

Hokuyo's language is called SCIP. It is text, with a line for each request:

| Request | Answer |
|---|---|
| `QT` | Stops sending scans |
| `VV` | Its name, firmware and serial number |
| `PP` | How it measures: steps per turn, first, last and front step, speed |
| `MD0000108000000` | Every scan from now on, with steps 0 to 1080 |

An answer repeats the request, then has a line with a status, lines with data, and an empty line. A distance is a number of millimeters in 3 characters: each holds 6 bits, with 48 added to make it readable. `1Dh` is 1, 20, 56, so 1 × 64² + 20 × 64 + 56 = 5432 mm. Each line ends with a checksum.

65533 means that nothing came back, and values below 21 that something is right at the window.
