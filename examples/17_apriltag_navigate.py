"""Example 17 — Navigate toward a specific AprilTag.

The robot searches for a target tag (TARGET_ID). When found, two PID
controllers work simultaneously:

  - Lateral PID:  steers left/right to centre the tag horizontally
  - Depth PID:    drives forward/backward to reach STOP_DISTANCE_CM

When no tag is visible the robot slowly rotates to search. Use
robot.plot() on the dashboard to tune the PID gains live.

Hardware
--------
- Left motor controller  → D0
- Right motor controller → D1
- Pi camera or USB webcam

Setup
-----
Print a tag36h11 marker, set TARGET_ID to match its number, and measure
its physical side length for TAG_SIZE_CM. Tune FOCAL_PX once per camera
as described in 16_apriltag_distance.py.
"""

from redwing import Robot

# --- Configuration ---
TARGET_ID        = 0       # tag ID to approach
TAG_SIZE_CM      = 10.0    # physical side length in cm
FOCAL_PX         = 280     # focal length in pixels at 640 px wide
STOP_DISTANCE_CM = 30.0    # desired stopping distance

# --- Lateral (steering) PID ---
LAT_KP = 0.08   # proportional gain
LAT_KI = 0.002  # integral gain
LAT_KD = 0.01   # derivative gain

# --- Depth (forward/backward) PID ---
DEPTH_KP = 0.8
DEPTH_KI = 0.05
DEPTH_KD = 0.1

MAX_SPEED = 70   # % power cap for any motor

# --- Setup ---
robot = Robot()

left  = robot.D0.motor()
right = robot.D1.motor()

robot.start()

robot.camera.setup_apriltags(tag_size_cm=TAG_SIZE_CM, focal_px=FOCAL_PX)

# PID state
lat_integral   = 0.0
lat_prev_err   = 0.0
depth_integral = 0.0
depth_prev_err = 0.0
search_dir     = 1          # 1 = rotate right, -1 = rotate left

robot.log("Searching for tag…")

while True:
    # INPUT
    frame = robot.camera.read()
    tag   = robot.camera.find_apriltag(TARGET_ID, frame)   # None if not visible
    tag_found = tag is not None

    # DECIDE

    # Defaults: no tag in view — rotate slowly to search
    left_power  = 20 * search_dir
    right_power = -20 * search_dir
    distance_cm = 0.0
    lat_err     = 0.0
    status      = "Searching…"

    if tag_found:
        # --- Lateral error: pixels from image centre ---
        lat_err     = tag["offset_px"]            # +ve = tag to the right

        lat_integral  += lat_err
        lat_integral   = max(-300, min(300, lat_integral))   # anti-windup
        lat_deriv      = lat_err - lat_prev_err
        lat_prev_err   = lat_err
        lat_out        = LAT_KP * lat_err + LAT_KI * lat_integral + LAT_KD * lat_deriv

        # --- Depth error: cm from target distance ---
        distance_cm = tag["distance_cm"]
        depth_err   = distance_cm - STOP_DISTANCE_CM   # +ve = too far → drive forward

        depth_integral += depth_err
        depth_integral  = max(-200, min(200, depth_integral))
        depth_deriv     = depth_err - depth_prev_err
        depth_prev_err  = depth_err
        depth_out       = DEPTH_KP * depth_err + DEPTH_KI * depth_integral + DEPTH_KD * depth_deriv

        # Combine: depth sets forward speed, lateral steers.
        # Tag to the right (lat_out > 0) → left wheel faster → turn right.
        left_power  = max(-MAX_SPEED, min(MAX_SPEED,  depth_out + lat_out))
        right_power = max(-MAX_SPEED, min(MAX_SPEED,  depth_out - lat_out))
        status      = f"Tag {TARGET_ID}: {distance_cm:.1f} cm  lateral={lat_err:+.0f} px"
    else:
        # Clear PID memory so old errors don't carry over once the tag reappears
        lat_integral = lat_prev_err = depth_integral = depth_prev_err = 0.0

    # OUTPUT
    left.set_power(left_power)
    right.set_power(right_power)
    robot.log(status)
    if tag_found:
        robot.plot("distance_cm", distance_cm)
        robot.plot("lat_err_px",  lat_err)
    robot.camera.show(robot.camera.draw_apriltags(frame, tag))

    robot.sleep(0.05)
