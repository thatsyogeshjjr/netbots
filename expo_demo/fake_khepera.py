#!/usr/bin/env python3
"""Stand-in for the Khepera: sends the same UDP odometry stream for a robot driving a 0.75 m circle.
Use it to test the laptop node (and the TurtleBot) before the Khepera program is ready:
    python3 fake_khepera.py [laptop_ip] [port]
"""
import math
import socket
import sys
import time

ip = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 5005
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
v, R = 0.07, 0.75
t0 = time.monotonic()
seq = 0
print(f"sending to {ip}:{port}")
while True:
    t = time.monotonic() - t0
    th = v * t / R
    x, y = R * math.sin(th), R * (1 - math.cos(th))
    s.sendto(f"{seq} {int(t * 1000)} {x:.4f} {y:.4f} {math.atan2(math.sin(th), math.cos(th)):.4f} {v:.4f}\n".encode(), (ip, port))
    seq += 1
    time.sleep(0.1)
