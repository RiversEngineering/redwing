"""Example 16 — Estimate distance to an AprilTag.

Uses the pin-hole camera model to estimate how far away a tag is,
without needing full camera calibration.

The idea: if you know the tag's real width (tag_size_cm) and how wide
it appears in pixels (width_px), you can recover the distance:

    distance = (tag_size_cm × focal_length_px) / width_px

find_apriltags() does this for you once setup_apriltags() knows the tag
size. Measure the side of the printed tag's black square for TAG_SIZE_CM.

FOCAL_PX is the camera's focal length in pixels, for a 640-pixel-wide
image (the dashboard's default 640×480). The default (280) is for the
AR0234 camera with its 2.1 mm wide-angle lens. For a typical ~70°
webcam use about 450. If you change the camera resolution on the
dashboard, the library scales FOCAL_PX to match automatically.

To calibrate it precisely, hold a tag at a known distance D_cm at
640×480, read the tag's "width_px", then compute:
    FOCAL_PX = width_px × D_cm / TAG_SIZE_CM

Wide-angle lenses bend the image near the edges, so distances are most
accurate when the tag is near the middle of the picture.

Hardware
--------
- Pi camera or USB webcam

No motors needed. Values are logged to the dashboard.
"""

from redwing import Robot

TAG_SIZE_CM = 10.0   # physical side length of the printed tag in cm
FOCAL_PX    = 280    # focal length in pixels at 640 px wide (see note above)
TARGET_ID   = 0      # which tag ID to track (or None to track any)

robot = Robot()
cam   = robot.camera

robot.start()

cam.setup_apriltags(tag_size_cm=TAG_SIZE_CM, focal_px=FOCAL_PX)

while True:
    frame = cam.read()

    if TARGET_ID is None:
        tags = cam.find_apriltags(frame)      # every tag, nearest first
    else:
        tag  = cam.find_apriltag(TARGET_ID, frame)
        tags = [tag] if tag else []

    for tag in tags:
        robot.log(
            f"Tag {tag['id']}: distance={tag['distance_cm']:.1f} cm  "
            f"angle={tag['angle_deg']:+.1f}°  (+ = left)"
        )
        robot.plot("distance_cm", tag["distance_cm"])
        robot.plot("angle_deg",   tag["angle_deg"])

    cam.show(cam.draw_apriltags(frame, tags))

    robot.sleep(0.05)
