# Changelog

What each version adds. All of them stay available under [releases](https://github.com/Israel-Charles/pyssarv/releases).

## 0.4.0, not released yet

The first part of the real car: finding and reading its parts, and driving it slowly while somebody holds a button. And recording, in the simulator and on the car.

### Recording

- **Record** on the page, with Y on the keyboard or gamepad, or with `--record`: one file per run, with every scan, command, setting and drawing
- **Save last 2 min** keeps what just happened, though nothing was being recorded. Two minutes take about 30 MB of memory. How long can be changed, and it can be switched off
- **Marks** note a moment, to find it again
- **What to leave out:** each kind of data has a switch, and the page shows how much space it takes. Everything is on at first
- **The Runs page** lists the recordings and plays them at any speed, with all the views of the driving page. `pyssarv runs` opens it without a car
- **Repeat exactly** runs a recording again and compares every value
- **Try again from here** goes on from any moment of a recording with another driver, other assists or other values, and shows it over what happened. In the simulator the car takes its new path. For a real car it shows what would have been asked for, and where that leads in the next second. Also as `pyssarv runs try`, and `try_again` in Python
- **In Python,** `Recording(file).table("true_state")` gives NumPy columns
- A page about [recording](https://github.com/Israel-Charles/pyssarv/blob/main/docs/recording.md)
- The simulated LiDAR reports whole millimeters, as a real one does. Paths with the same seed differ slightly from 0.3.0

### The real car

- **`pyssarv car`** drives with the real motor, steering and LiDAR, on a stand and on the floor. It moves only while a bumper of the gamepad or a key on the page is held: one to drive by hand, one for the driver. `--fake` tries this without moving anything
- **Without a screen on the car:** started over SSH, it prints the command that brings the page to the laptop. When the session is lost, the car brakes
- **`pyssarv check`** finds and reads the VESC, the LiDAR and the gamepad, shows live what they measure, and says what to type or do about each problem
- **`pyssarv vesc`** shows the settings stored in a VESC and says which do not suit a car. `set` stores better ones, and `backup`, `compare` and `restore` keep all of them in files. It asks first, and restarts the VESC to see that they were kept
- **`pyssarv sim --lidar`** shows on the page what a real LiDAR sees, with its distances in numbers, and what the driver would do there. The motor is left alone
- **`pyssarv sim --stand`** drives a simulated track with the real motor and steering of a car whose wheels are off the ground. They are held until you press Release
- **VESC** over USB, with firmware 5.03 and newer. **Hokuyo UST-10LX** over the network. A LiDAR that is covered or sees nothing counts as gone
- **Gamepads** on the car's own computer, on Linux: Logitech F710, Xbox One, PlayStation 4, 8BitDo, and others that follow the standard of Linux
- **The battery in percent** beside its voltage, on the page and in `pyssarv check vesc`
- **A VESC with settings that do not suit a car** is not driven, and the page says what to change
- **`pyssarv fake`** is a simulated car behind a pretend VESC and LiDAR, on the same computer or on another one
- **Odometry** from the motor's speed and the IMU, or the steering where there is none
- A page about the [real car](https://github.com/Israel-Charles/pyssarv/blob/main/docs/car.md), with the settings that a VESC needs, and the network of the LiDAR on each system
- Modules can let go of ports and connections, with `close`, and a `Watcher` is told what each of them does
- `kill` and a lost terminal end PySSARV as Ctrl-C does, so that real wheels brake first
- On Windows, modules that wait their turn leave the processors free

**Known limits:** real VESCs and a real LiDAR were read, and one VESC had its settings changed. Turning wheels, the gamepads and recording on a car were only tried with pretend ones.

## 0.3.0

Drivers that need no map: the car drives by itself, by what its LiDAR sees right now. They are off at first.

- **Following a wall:** `follow_wall` keeps its distance to the left or right wall, drives in the middle, or on the inside of each bend. `follow_wall_pid` does it the classic way, with two beams and a PID controller
- **Following gaps:** `follow_gap` steers into the widest gap, and `disparity_extender` goes where the car can get farthest, with room beside every edge. `follow_gap_blaze` is the gap follower of [blaze_racer](https://github.com/airacer-ucf/blaze_racer) with the same settings
- **Potential field:** with `potential_field`, everything near pushes the car away, and the way ahead pulls it on
- **Switches for the limits of a driver:** never past the middle, slower in bends, slower before walls
- <kbd>G</kbd> switches the driver off and on. The method can change while driving, and a person at the keyboard or gamepad takes over at any time
- A file with one class adds a driver of your own
- **A lap counter** below the wall contacts, and as `sim.state.laps`
- **Place car** is on the map, so it is there in every view
- Buttons beside each number change it in about 20 steps from its lowest to its highest value, also on a phone
- [Guides](https://github.com/Israel-Charles/pyssarv/blob/v0.3.0/guides/README.md#reactive-driving) to wall following, following gaps, and the potential field. All guides are now in two groups, safety and reactive driving

**Changed:** `Simulation.command` writes to the topic `program` instead of `driver`, and goes before a driver that is on. The start of ICRA 2025 faces the other way around the track.

**Known limits:** the drivers were tried in the simulator only. They see the walls, not where the track goes, so none of them gets around ICRA 2025 without recovery. `follow_gap_blaze` hits boxes on the track, and `potential_field` stops before one that is straight ahead. The page was tried in Chrome only.

## 0.2.0

Assists that help whoever drives, a person or an algorithm. All are off at first.

- **Braking** stops the car before a wall, with two methods: along the car's curve, or by the time to collision straight ahead
- **Steering** keeps the car off the walls when the driver would leave no way out, or near the line of a map. With no room beside the line, it follows it by itself
- **Recovery** backs the car out after a crash: toward the biggest gap, on with the turn, the way it came, or straight back
- Every assist can only show what it would do, or help, from a light touch to taking over. Priorities decide which one has the last word
- [Guides](https://github.com/Israel-Charles/pyssarv/blob/v0.2.0/guides/README.md) that explain how the parts work, with pictures and experiments
- New topics: `asked`, the command before the assists, `odometry`, the car's speed and turning, and `pose`, where it is
- Drawings can move with the car, and can mark a point

**Known limits:** the assists were tried in the simulator only. They know the walls around the car, not where the track goes: in a hairpin with a pocket beside it, steering and braking stop there, and recovery has to get the car out. The page was tried in Chrome only.

## 0.1.0

The first release: a simulated car with a LiDAR, driven and tuned from the browser.

- Drive with the keyboard or a gamepad, or with your own algorithm from Python
- Two physics models, switched and tuned while driving. At a wall, the car slides or stops
- A LiDAR with 1081 beams at 40 Hz, drawn in the color of its distance
- Maps in the ROS and F1TENTH format, and a track generator
- Views from above, from the car and from behind it
- The timing of every module, and time that can be paused, slowed down or sped up
- Access from other devices, with one key to control and one to watch

**Known limits:** the page was tried in Chrome only. The 8BitDo Ultimate 2C works over Bluetooth, but not with its dongle on a Mac.
