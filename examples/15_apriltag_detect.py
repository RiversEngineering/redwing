"""Example 15 — Detect AprilTags with the camera.

Reads the camera, finds every AprilTag 36h11 marker in the frame, and
sends a picture to the dashboard with each tag outlined and labelled.

AprilTags are fiducial markers — printed squares that the robot can
uniquely identify and locate. Each tag has a numeric ID encoded in its
pattern. Print tags from:
  https://github.com/AprilRobotics/apriltag-imgs/tree/master/tag36h11

find_apriltags() returns a list with one dictionary per tag, nearest
first. Each one has the tag's "id", "center", "corners", "width_px",
"offset_px", "offset", "angle_deg", "distance_cm" and "rotation_deg".
See 16_apriltag_distance.py for distance.

Hardware
--------
- Pi camera or USB webcam (connected to Raspberry Pi)

No motors or Pico ports are needed for this example.
"""

from redwing import Robot

robot = Robot()
cam   = robot.camera

robot.start()

while True:
    frame = cam.read()
    tags  = cam.find_apriltags(frame)

    if tags:
        robot.log(f"Detected tags: {[tag['id'] for tag in tags]}")
        for tag in tags:
            x, y = tag["center"]
            robot.log(f"  Tag {tag['id']} at ({x}, {y}), tilted {tag['rotation_deg']:+.0f}°")

    cam.show(cam.draw_apriltags(frame, tags))

    robot.sleep(0.05)
