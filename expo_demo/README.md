# Netbots live expo demo: TurtleBot 2i follows a Khepera IV over a "bad network"

The Khepera IV is the **leader**. It drives a 1.5 m square at about 0.15 m/s and broadcasts its odometry
over UDP at 10 Hz, the same state broadcast as in Netbots.

The laptop is the **network** and the follower's brain. It delays, jitters or drops those packets on
demand, runs the Netbots follower law, and drives the TurtleBot 2i over ROS 2. The Khepera needs no
ROS 2: it only sends UDP text.

```
Khepera IV --UDP 10 Hz--> laptop: [delay / jitter / loss] -> follower law --/cmd_vel--> TurtleBot 2i
```

## Files
| File | Runs on | Purpose |
|---|---|---|
| `kh4_leader.c` | Khepera IV | drives the pattern and streams odometry (`seq t_ms x y theta v`) |
| `netbots_follower.py` | laptop (ROS 2) | impaired link + Netbots follower + live status + CSV log |
| `fake_khepera.py` | laptop | simulated leader stream, for testing without the Khepera |

## Setup (about 20 minutes)
1. **Same Wi-Fi.** Put the laptop, TurtleBot and Khepera on one network. Get the laptop IP with
   `hostname -I`. Allow the port if a firewall is on: `sudo ufw allow 5005/udp`.
2. **TurtleBot topics.** Check what the TurtleBot uses: run `ros2 topic list` and look for `/odom`,
   and for the velocity topic (`/cmd_vel` or `/commands/velocity`). Confirm the laptop sees it with
   `ros2 topic echo /odom --once`; if not, check `ROS_DOMAIN_ID`.
3. **Dry run, wheels off the ground.** Run `python3 fake_khepera.py 127.0.0.1` in one terminal and
   `python3 netbots_follower.py --ros-args -p cmd_topic:=/cmd_vel` in another. The wheels should turn,
   and keys 0–5 should change the status line.
4. **Khepera.** Build `kh4_leader.c` with the same compiler and flags as your existing C app
   (`-lkhepera -lm`). If your app initialises the robot differently, keep your init lines and paste in
   only the odometry and UDP parts. Check `KH4_PULSE_TO_MM` and `KH4_WHEELS_DISTANCE` in your `kh4.h`.
   Test it with `./kh4_leader <laptop_ip> stream` while running `nc -ul 5005` on the laptop: you
   should see lines scrolling and x growing as you push the robot by hand.
5. **Place the robots.** The TurtleBot goes 0.45 m directly behind the Khepera, both facing the same
   way. Clear a space of about 2.2 × 2.2 m; the square turns left.
6. **Start the laptop node first**, then `./kh4_leader <laptop_ip> square`. The Khepera waits 3 s,
   then drives.

## During the demo
| Key | Network |
|---|---|
| `0` | ideal |
| `1` | 700 ms delay |
| `2` | 1.8 s delay |
| `3` | jitter 0.3–1.8 s |
| `4` | 85% loss |
| `5` | bad Wi-Fi: 1 s delay + jitter + 50% loss |
| `s` | stop / resume the TurtleBot |
| `q` | quit; the robot stops |

The status line shows the AoI, the gap the follower **believes**, and the **actual** gap (from the
freshest packet).

Simulated with the same code: the mean gap grows from about 0.43 m (ideal) to 0.63 m (1.8 s delay).
Under heavy loss the follower moves stop-and-go, and it cuts the corners of the square. Each run is
logged to `netbots_live_HHMMSS.csv`.

**What to say:** "The follower drives toward where the leader *was*. Watch the believed gap and the
actual gap separate as I make the network worse. That gap is speed × Age of Information, which is
the finding on our poster."

## Safety
- Low speed limits: TurtleBot at most 0.30 m/s, never reverses.
- The TurtleBot stops if the leader is closer than 0.30 m, or if no fresh packet has arrived for 3 s.
- Ctrl-C on the Khepera stops its motors. `q` or Ctrl-C on the laptop sends zero velocity.
- Keep a hand near the TurtleBot during the first run.

## Honest framing
The delays are exaggerated (up to about 2 s) so the effect is visible at 0.15 m/s. Positions come
from each robot's wheel odometry, which drifts over a few minutes: re-place the robots and restart
every few laps. Treat it as an illustration of the mechanism, not a measurement.
