#!/usr/bin/env python3
"""Netbots live expo demo (ROS 2): a TurtleBot 2i follows a Khepera IV leader over Wi-Fi.

The Khepera streams its odometry as UDP text at 10 Hz (kh4_leader.c). This node is the "network":
it holds every packet for an adjustable delay (+ jitter) or drops it (loss), exactly like the Netbots
receiver, then runs the Netbots follower law and publishes geometry_msgs/Twist to the TurtleBot.

Keys (in this terminal):  0 ideal | 1 200 ms | 2 500 ms | 3 jitter | 4 50% loss | 5 bad Wi-Fi
                          s stop/resume | q quit
Run:   python3 netbots_follower.py --ros-args -p cmd_topic:=/cmd_vel -p start_gap:=0.45

Setup: place the TurtleBot start_gap metres directly BEHIND the Khepera, both facing the same way,
start this node first, then the Khepera program. Speeds are deliberately low.
"""
import csv
import heapq
import math
import os
import random
import select
import socket
import sys
import termios
import threading
import time
import tty

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node

# key -> (delay ms, jitter ms, loss probability, label)
# Delays are exaggerated on purpose: the visible lag is about leader speed x AoI, and a small robot
# at 0.15 m/s needs over a second of AoI before visitors can see it.
PRESETS = {
    "0": (0, 0, 0.0, "IDEAL network"),
    "1": (700, 0, 0.0, "700 ms delay"),
    "2": (1800, 0, 0.0, "1.8 s delay"),
    "3": (300, 1500, 0.0, "jitter 0.3-1.8 s"),
    "4": (0, 0, 0.85, "85% packet loss"),
    "5": (1000, 800, 0.5, "BAD Wi-Fi (1 s + jitter + 50% loss)"),
}


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def compose(base, rel):
    """Pose `rel` (x, y, th) expressed in frame `base` -> world."""
    bx, by, bt = base
    x, y, t = rel
    return (bx + x * math.cos(bt) - y * math.sin(bt), by + x * math.sin(bt) + y * math.cos(bt), wrap(bt + t))


def follower_cmd(me, leader, v_leader, d_star, k_d, k_th, v_max, w_max, min_dist):
    """The Netbots follower law (simulation/robots.py), with no reversing for safety."""
    dx, dy = leader[0] - me[0], leader[1] - me[1]
    dist = math.hypot(dx, dy)
    err = wrap(math.atan2(dy, dx) - me[2])
    v = min(max(v_leader + k_d * (dist - d_star), 0.0), v_max)
    v *= max(math.cos(err), 0.0)
    if dist < min_dist:
        v = 0.0
    w = min(max(k_th * err, -w_max), w_max) if dist > 0.15 else 0.0
    return v, w, dist


class ImpairedLink:
    """Delay / jitter / loss applied to every received packet; newest-sequence-wins receiver."""

    def __init__(self):
        self.lock = threading.Lock()
        self.heap = []
        self.delay_ms, self.jitter_ms, self.loss, self.label = PRESETS["0"]
        self.freshest = None      # newest packet seen by the laptop (what the leader REALLY is doing)
        self.received = self.dropped = 0

    def set(self, key):
        with self.lock:
            self.delay_ms, self.jitter_ms, self.loss, self.label = PRESETS[key]

    def push(self, pkt, now):
        with self.lock:
            self.received += 1
            if self.freshest is None or pkt["seq"] > self.freshest["seq"]:
                self.freshest = dict(pkt, t_rx=now)
            if random.random() < self.loss:
                self.dropped += 1
                return
            due = now + (self.delay_ms + random.uniform(0, self.jitter_ms)) / 1000.0
            heapq.heappush(self.heap, (due, pkt["seq"], dict(pkt, t_rx=now)))

    def pop_due(self, now):
        out = []
        with self.lock:
            while self.heap and self.heap[0][0] <= now:
                out.append(heapq.heappop(self.heap)[2])
        return out


def parse(data):
    """'seq t_ms x y th v' (Khepera frame, metres / radians / m/s)."""
    f = data.decode(errors="ignore").split()
    if len(f) < 6:
        return None
    try:
        return dict(seq=int(f[0]), t_ms=int(f[1]), x=float(f[2]), y=float(f[3]), th=float(f[4]), v=float(f[5]))
    except ValueError:
        return None


class Follower(Node):
    def __init__(self):
        super().__init__("netbots_follower")
        p = dict(cmd_topic="/cmd_vel", odom_topic="/odom", udp_port=5005, start_gap=0.45, d_star=0.45,
                 k_d=1.2, k_theta=2.0, v_max=0.30, w_max=1.2, min_dist=0.30, max_age=3.0, log_dir=".")
        for k, v in p.items():
            self.declare_parameter(k, v)
        g = lambda k: self.get_parameter(k).value  # noqa: E731
        self.cfg = {k: g(k) for k in p}
        self.pub = self.create_publisher(Twist, self.cfg["cmd_topic"], 10)
        self.create_subscription(Odometry, self.cfg["odom_topic"], self.on_odom, 10)
        self.link = ImpairedLink()
        self.me = None            # TurtleBot pose in its odom frame
        self.origin = None        # where the Khepera's odometry frame sits in the TurtleBot odom frame
        self.belief = None        # newest applied leader packet
        self.last_seq = -1
        self.running = True
        self.stopped = False
        self.t_status = 0.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", int(self.cfg["udp_port"])))
        self.sock.settimeout(0.2)
        threading.Thread(target=self.udp_loop, daemon=True).start()
        os.makedirs(self.cfg["log_dir"], exist_ok=True)
        self.log = open(os.path.join(self.cfg["log_dir"], time.strftime("netbots_live_%H%M%S.csv")), "w", newline="")
        self.csv = csv.writer(self.log)
        self.csv.writerow(["t", "condition", "delay_ms", "jitter_ms", "loss", "aoi_s", "gap_believed_m", "gap_actual_m", "v", "w"])
        self.create_timer(0.05, self.step)          # 20 Hz control
        self.get_logger().info(f"listening for the Khepera on UDP {self.cfg['udp_port']}; publishing {self.cfg['cmd_topic']}")

    # ---------------------------------------------------------------- inputs
    def on_odom(self, msg):
        q = msg.pose.pose.orientation
        th = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        self.me = (msg.pose.pose.position.x, msg.pose.pose.position.y, th)
        if self.origin is None:   # Khepera starts start_gap ahead, same heading
            self.origin = compose(self.me, (self.cfg["start_gap"], 0.0, 0.0))

    def udp_loop(self):
        while self.running:
            try:
                data, _ = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            pkt = parse(data)
            if pkt:
                self.link.push(pkt, time.monotonic())

    # ---------------------------------------------------------------- control
    def leader_world(self, pkt):
        return compose(self.origin, (pkt["x"], pkt["y"], pkt["th"]))

    def step(self):
        now = time.monotonic()
        for pkt in self.link.pop_due(now):
            if pkt["seq"] > self.last_seq:          # discard out-of-order, keep newest (Netbots receiver)
                self.last_seq = pkt["seq"]
                self.belief = pkt
        cmd = Twist()
        aoi = gap_b = gap_a = float("nan")
        if self.me and self.origin and self.belief:
            aoi = now - self.belief["t_rx"]          # age since the laptop got it (+ a few ms of Wi-Fi)
            leader_b = self.leader_world(self.belief)
            if aoi <= self.cfg["max_age"] and not self.stopped:
                v, w, gap_b = follower_cmd(self.me, leader_b, self.belief["v"], self.cfg["d_star"], self.cfg["k_d"],
                                           self.cfg["k_theta"], self.cfg["v_max"], self.cfg["w_max"], self.cfg["min_dist"])
                cmd.linear.x, cmd.angular.z = v, w
            else:
                gap_b = math.dist(self.me[:2], leader_b[:2])
            fr = self.link.freshest
            if fr:
                gap_a = math.dist(self.me[:2], self.leader_world(fr)[:2])
            # safety: never drive into the real leader, whatever the belief says
            if not math.isnan(gap_a) and gap_a < self.cfg["min_dist"]:
                cmd.linear.x = 0.0
        self.pub.publish(cmd)
        L = self.link
        self.csv.writerow([f"{now:.3f}", L.label, L.delay_ms, L.jitter_ms, L.loss, f"{aoi:.3f}", f"{gap_b:.3f}",
                           f"{gap_a:.3f}", f"{cmd.linear.x:.3f}", f"{cmd.angular.z:.3f}"])
        if now - self.t_status > 0.5:
            self.t_status = now
            state = "STOPPED" if self.stopped else ("waiting for Khepera" if not self.belief else
                                                    ("STALE: holding" if aoi > self.cfg["max_age"] else "following"))
            sys.stdout.write(f"\r\x1b[K[{L.label}]  AoI {aoi:5.2f} s | follower believes gap {gap_b:4.2f} m"
                             f" | actual gap {gap_a:4.2f} m (target {self.cfg['d_star']:.2f}) | lost {L.dropped}/{L.received} | {state}")
            sys.stdout.flush()

    def halt(self):
        self.running = False
        for _ in range(5):
            self.pub.publish(Twist())
            time.sleep(0.02)
        self.log.close()


def keyboard(node):
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while rclpy.ok() and node.running:
            if select.select([sys.stdin], [], [], 0.1)[0]:
                k = sys.stdin.read(1)
                if k in PRESETS:
                    node.link.set(k)
                elif k == "s":
                    node.stopped = not node.stopped
                elif k == "q":
                    node.running = False
                    rclpy.try_shutdown()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def main():
    rclpy.init()
    node = Follower()
    print(__doc__.split("Keys")[1].split("Run:")[0].rstrip())
    threading.Thread(target=keyboard, args=(node,), daemon=True).start()
    try:
        while rclpy.ok() and node.running:
            rclpy.spin_once(node, timeout_sec=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        node.halt()
        node.destroy_node()
        rclpy.try_shutdown()
        print("\nstopped; log written")


if __name__ == "__main__":
    main()
