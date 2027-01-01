"""Test flight for the Dhaka world: take off, fly a square above the roofs, come back and land.

  python3 fly.py [--link udp:127.0.0.1:14550] [--height 60] [--side 80]
Start Gazebo and ArduCopter first (see README.md). Needs: pip install pymavlink
"""
import argparse, math, time
from pymavlink import mavutil

a = argparse.ArgumentParser()
a.add_argument("--link", default="udp:127.0.0.1:14550")
a.add_argument("--height", type=float, default=60, help="metres above the start")
a.add_argument("--side", type=float, default=80, help="side of the square in metres")
a = a.parse_args()
m = mavutil.mavlink_connection(a.link)
m.wait_heartbeat(timeout=60) or exit("No drone found. Is ArduCopter running?")
m.mav.request_data_stream_send(m.target_system, m.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 5, 1)


def place():
    p = m.recv_match(type="LOCAL_POSITION_NED", blocking=True, timeout=10) or exit("Lost the drone")
    return p.x, p.y, -p.z


def go(north, east, up, limit=120):
    """Fly to a point given in metres from the start, and wait until the drone is there."""
    end = time.time() + limit
    while time.time() < end:
        m.mav.set_position_target_local_ned_send(0, m.target_system, m.target_component, mavutil.mavlink.MAV_FRAME_LOCAL_NED, 0b110111111000, north, east, -up, 0, 0, 0, 0, 0, 0, 0, 0)
        # camera: channels 6 roll, 7 pitch, 8 yaw. 1500 looks 45 degrees down
        m.mav.rc_channels_override_send(m.target_system, m.target_component, *[65535] * 5, 1500, 1500, 1500)
        for _ in range(5):
            at = place()
        if math.dist(at, (north, east, up)) < 1.5:
            print(f"reached north {at[0]:.1f}, east {at[1]:.1f}, height {at[2]:.1f} m", flush=True)
            return
    exit(f"Did not reach the point in {limit} s, stopped at {at}")


print("waiting until the drone is ready to arm", flush=True)
end = time.time() + 120
while time.time() < end and not m.motors_armed():
    m.set_mode("GUIDED")
    m.arducopter_arm()
    m.recv_match(type="HEARTBEAT", blocking=True, timeout=2)
    time.sleep(1)
m.motors_armed() or exit("Could not arm")
m.mav.command_long_send(m.target_system, m.target_component, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 0, a.height)
print("take off", flush=True)
end = time.time() + 120
while place()[2] < a.height - 1.5:
    time.time() < end or exit("Did not reach the height")
for north, east in ((0, 0), (a.side, 0), (a.side, a.side), (0, a.side), (0, 0)):
    go(north, east, a.height)
m.set_mode("LAND")
end = time.time() + 180
while m.motors_armed():
    m.recv_match(type="HEARTBEAT", blocking=True, timeout=5)
    time.time() < end or exit("Did not land")
print("landed %.1f north, %.1f east of the start" % place()[:2])
