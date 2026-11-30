"""Example 18 — Measure an object's color for tracking.

The built-in colors ("red", "blue", …) are rough guesses, and lighting
changes how colors look to the camera. This example measures the real
color of your object so you can track it reliably.

How to use it
-------------
1. Run this program and open the camera view on the dashboard.
2. Hold the object so it fills the white square in the middle.
3. Copy the add_color(...) line from the dashboard log into your own
   program, after robot.start():

       cam.add_color("ball", (5, 140, 90), (29, 255, 255))
       ball = cam.find_blob("ball")

While it runs, everything matching the measured color is boxed in
green, so you can see straight away whether the range picks up just
your object, or also things in the background.

HSV
---
Colors are measured as HSV: hue (which color, 0–179 in OpenCV),
saturation (how strong, 0–255) and value (how bright, 0–255). Pale,
grey, white or black objects have low saturation and are hard to track
by color — the dashboard says "too pale/dark" if so.

Hardware
--------
- Pi camera or USB webcam (connected to Raspberry Pi)
"""

from redwing import Robot

COLOR_NAME = "ball"   # name to use in the add_color() line

robot = Robot()
cam   = robot.camera

robot.start()

cam.setup_colors(min_area=300)

frames = 0
while True:
    frame  = cam.read()
    sample = cam.sample_color(frame)

    # Preview: box everything that matches the measured range
    blobs = cam.find_blobs((sample["lower"], sample["upper"]), frame)
    shown = cam.draw_blobs(frame, blobs)
    cam.show(cam.draw_color_sample(shown, sample))

    frames += 1
    if frames % 20 == 0:   # about once a second
        if sample["reliable"]:
            robot.log(
                f'cam.add_color("{COLOR_NAME}", {sample["lower"]}, {sample["upper"]})'
            )
        else:
            robot.log(f"HSV {sample['hsv']} — too pale or dark to track well")

    robot.sleep(0.05)
