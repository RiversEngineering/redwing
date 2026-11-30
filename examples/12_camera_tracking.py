"""Example 12 — Camera color tracking with servo pan.

Finds the largest blob of a chosen color in the camera image and pans
a servo so that the robot's "head" always points at it.

A P-controller converts the blob's horizontal offset from the image
centre into a servo correction. Use robot.plot() to watch the error
shrink.

find_blob() returns a dictionary for the largest blob — or None if the
color isn't in view — with its "center", "area", "box", "offset_px",
"offset", "angle_deg", "distance_cm" and "circularity". Use find_blobs()
for a list of every blob, largest first.

Hardware
--------
- Pan servo → S0 (single-pin port)
- Pi camera or USB webcam (connected to Raspberry Pi)

Tuning
------
Change TARGET_COLOR to one of: "red", "orange", "yellow", "green",
"blue". If your object isn't picked up well under your lighting, run
18_color_sample.py to measure its color and add it with
cam.add_color().
"""

from redwing import Robot

TARGET_COLOR  = "red"
SERVO_CENTER  = 150    # degrees (mid-point of 300° range)
KP            = 0.05   # proportional gain: pixels → degrees of correction

robot = Robot()

pan   = robot.S0.servo()     # 0–300° pan servo
cam   = robot.camera

robot.start()

cam.setup_colors(min_area=300)   # ignore blobs smaller than 300 pixels

pan.set_angle(SERVO_CENTER)  # start centered
current_angle = float(SERVO_CENTER)

while True:
    frame = cam.read()
    blob  = cam.find_blob(TARGET_COLOR, frame)

    if blob is not None:
        error = blob["offset_px"]             # pixels right of center
        correction = KP * error
        current_angle = max(0, min(300, current_angle + correction))
        pan.set_angle(current_angle)

        robot.plot("blob_x",      blob["center"][0])
        robot.plot("error_px",    error)
        robot.plot("servo_angle", current_angle)

    cam.show(cam.draw_blobs(frame, blob))
    robot.sleep(0.05)
