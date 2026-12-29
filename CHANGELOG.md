# Changelog

What each version adds. All of them stay available under [releases](https://github.com/Israel-Charles/pyssarv/releases).

## 0.3.0 (in development)

- **Following a wall:** the car drives by itself along the left or right wall, in the middle, or on the inside of each bend. A second method does it the classic way, with two beams and a PID controller
- **Switches for its limits:** never past the middle, slower in bends, slower before walls. Each can be off
- **Following gaps:** `follow_gap` steers into the widest gap, and `disparity_extender` goes where the car can get farthest, with room beside every edge. `follow_gap_blaze` is the gap follower of [blaze_racer](https://github.com/airacer-ucf/blaze_racer) with the same settings
- **Potential field:** everything near pushes the car away, and the way ahead pulls it on
- <kbd>G</kbd> switches the driver off and on, and a person at the keyboard or gamepad takes over at any time
- Guides to wall following, following gaps, and the potential field
- **A lap counter** below the wall contacts, and as `sim.state.laps`
- **Place car** is on the map, so it is there in every view
- Buttons beside each number change it in about 20 steps from its lowest to its highest value, also on a phone
- Drivers are a family of their own, so a file with one class adds another
- `Simulation.command` now writes to the topic `program`, which goes before `driver`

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
