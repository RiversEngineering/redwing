"""Camera access and dashboard display control."""

from __future__ import annotations

import base64
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # For type checkers only — not imported at runtime (see lazy loading below).
    import numpy as np


# ── Lazy OpenCV loading ─────────────────────────────────────────────────────
# OpenCV is imported on first camera use rather than at module load. Importing
# `cv2` costs ~200 MB of resident memory, and on a 2 GB Pi 4 the daemon already
# holds one copy for the live feed. Deferring the import here means a student
# program that never touches the camera (drive, sensors, lidar, gamepad, PID…)
# never loads a second copy — it only appears when vision code actually runs.
_OPENCV_THREADS = 2  # Cap OpenCV's internal thread pool. On a 4-core Pi this
                     # leaves cores free for the daemon's camera-feed loop, so
                     # a student's heavy vision work (e.g. AprilTag detection)
                     # can't starve the feed and make it stutter.
_cv2 = None


def _cv():
    """Import OpenCV on first use and cap its thread pool (once)."""
    global _cv2
    if _cv2 is None:
        import cv2
        cv2.setNumThreads(_OPENCV_THREADS)
        _cv2 = cv2
    return _cv2


# AprilTag families OpenCV can detect, by the name students pass in.
_APRILTAG_FAMILIES = {
    "36h11": "DICT_APRILTAG_36h11",
    "36h10": "DICT_APRILTAG_36h10",
    "25h9":  "DICT_APRILTAG_25h9",
    "16h5":  "DICT_APRILTAG_16h5",
}

# focal_px is given for a 640-pixel-wide image and scaled to the real width.
_FOCAL_REF_WIDTH = 640


class Camera:
    """Access the robot's webcam and control what appears on the dashboard.

    Example::

        # Show the raw camera feed on the dashboard
        robot.camera.show()

        # Read, process, and display a frame
        frame = robot.camera.read()
        # ... do OpenCV processing ...
        robot.camera.show(frame)

        # Color detection helper
        mask = robot.camera.color_mask(frame, "red")
    """

    def __init__(self, conn):
        self._conn = conn
        # AprilTag settings — see setup_apriltags()
        self._tag_detector = None
        self._tag_family = "36h11"
        self._tag_size_cm: float | None = None
        self._tag_focal_px = 280.0

    def read(self) -> np.ndarray:
        """Return the latest camera frame as a NumPy array (BGR, same as OpenCV).

        Returns an empty black frame if no camera is available.
        """
        import numpy as np
        cv2 = _cv()

        frame_b64 = self._conn.get_camera_frame()
        if not frame_b64:
            return np.zeros((480, 640, 3), dtype=np.uint8)
        raw = base64.b64decode(frame_b64)
        buf = np.frombuffer(raw, dtype=np.uint8)
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)

    def show(self, frame: np.ndarray | None = None):
        """Send a frame to the dashboard camera display.

        If ``frame`` is ``None``, the dashboard shows the raw camera feed.
        Pass a processed frame (e.g., with OpenCV annotations drawn on it)
        to display that instead.
        """
        if frame is None:
            self._conn.send_command(cmd="camera_show_raw")
            return
        cv2 = _cv()
        _, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        b64 = base64.b64encode(encoded.tobytes()).decode()
        self._conn.send_command(cmd="camera_show_frame", frame=b64)

    def color_mask(
        self,
        frame: np.ndarray,
        color: str,
    ) -> np.ndarray:
        """Return a binary mask highlighting pixels of the given color.

        ``color`` can be ``"red"``, ``"green"``, ``"blue"``, ``"yellow"``,
        or ``"orange"``.

        Example::

            frame = robot.camera.read()
            mask  = robot.camera.color_mask(frame, "red")
            area  = cv2.countNonZero(mask)
            if area > 500:
                robot.log("Red object detected!")
        """
        import numpy as np
        cv2 = _cv()

        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

        ranges = {
            "red":    [(0, 80, 80),   (10, 255, 255),  (160, 80, 80), (180, 255, 255)],
            "green":  [(40, 60, 60),  (90, 255, 255)],
            "blue":   [(100, 80, 80), (140, 255, 255)],
            "yellow": [(20, 100, 100),(35, 255, 255)],
            "orange": [(5, 100, 100), (20, 255, 255)],
        }

        if color not in ranges:
            raise ValueError(
                f"Unknown color '{color}'. "
                f"Choose from: {', '.join(ranges.keys())}"
            )

        bounds = ranges[color]
        if len(bounds) == 4:
            # Red wraps around the HSV hue circle — combine two ranges
            lo1 = np.array(bounds[0], dtype=np.uint8)
            hi1 = np.array(bounds[1], dtype=np.uint8)
            lo2 = np.array(bounds[2], dtype=np.uint8)
            hi2 = np.array(bounds[3], dtype=np.uint8)
            mask = cv2.inRange(hsv, lo1, hi1) | cv2.inRange(hsv, lo2, hi2)
        else:
            lo = np.array(bounds[0], dtype=np.uint8)
            hi = np.array(bounds[1], dtype=np.uint8)
            mask = cv2.inRange(hsv, lo, hi)

        kernel = np.ones((5, 5), np.uint8)
        return cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

    def find_largest_contour(self, mask: np.ndarray):
        """Return the centroid ``(x, y)`` and area of the largest blob in a mask.

        Returns ``(None, None, 0)`` if no blob is found.

        Example::

            mask = robot.camera.color_mask(frame, "blue")
            x, y, area = robot.camera.find_largest_contour(mask)
            if area > 500:
                robot.log(f"Blue blob at ({x}, {y}), area={area}")
        """
        cv2 = _cv()

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None, None, 0
        largest = max(contours, key=cv2.contourArea)
        area = cv2.contourArea(largest)
        m = cv2.moments(largest)
        if m["m00"] == 0:
            return None, None, 0
        cx = int(m["m10"] / m["m00"])
        cy = int(m["m01"] / m["m00"])
        return cx, cy, int(area)

    # ------------------------------------------------------------------
    # AprilTags
    # ------------------------------------------------------------------

    def setup_apriltags(
        self,
        tag_size_cm: float | None = None,
        focal_px: float = 280,
        family: str = "36h11",
    ):
        """Set up AprilTag detection. Call once, before your loop.

        ``tag_size_cm`` is the side length of the printed tag's black
        square. Without it, tags are still found but ``distance_cm`` is
        ``None``.

        ``focal_px`` is the camera's focal length in pixels for a
        640-pixel-wide image. It's scaled automatically if the dashboard is
        set to a different resolution. The default (280) suits the AR0234
        camera with its 2.1 mm wide-angle lens; a typical ~70° webcam is
        about 450. To calibrate it, hold a tag at a known distance ``D`` cm
        at 640×480 and use ``focal_px = tag["width_px"] * D / tag_size_cm``.

        ``family`` is the tag family printed: ``"36h11"`` (default),
        ``"36h10"``, ``"25h9"`` or ``"16h5"``.

        Example::

            robot.camera.setup_apriltags(tag_size_cm=10)
        """
        if family not in _APRILTAG_FAMILIES:
            raise ValueError(
                f"Unknown AprilTag family '{family}'. "
                f"Choose from: {', '.join(_APRILTAG_FAMILIES)}"
            )
        if tag_size_cm is not None and tag_size_cm <= 0:
            raise ValueError("tag_size_cm must be greater than 0.")
        if focal_px <= 0:
            raise ValueError("focal_px must be greater than 0.")
        self._tag_size_cm = None if tag_size_cm is None else float(tag_size_cm)
        self._tag_focal_px = float(focal_px)
        if family != self._tag_family:
            self._tag_family = family
            self._tag_detector = None   # rebuilt for the new family on next use

    def find_apriltags(self, frame: np.ndarray | None = None) -> list[dict]:
        """Find every AprilTag in a frame and return a list of dictionaries.

        If ``frame`` is left out, a new frame is read from the camera.
        The list is sorted nearest first (largest in the picture first), so
        ``tags[0]`` is the closest tag. It's empty if no tags are visible.

        Each dictionary has:

        - ``"id"`` — the tag's number
        - ``"center"`` — ``(x, y)`` pixel position of the tag's centre
        - ``"corners"`` — four ``(x, y)`` points: top-left, top-right,
          bottom-right, bottom-left (as printed on the tag)
        - ``"width_px"`` — how wide the tag looks, in pixels
        - ``"offset_px"`` — pixels from the middle of the picture to the
          tag's centre (+ = right of centre)
        - ``"offset"`` — the same, from -1.0 (left edge) to +1.0 (right
          edge), so it doesn't depend on the resolution
        - ``"angle_deg"`` — direction to the tag in degrees, **+ = left**,
          matching the drive's turning direction. ``drive.rotate_by(
          tag["angle_deg"])`` turns the robot to face the tag.
        - ``"distance_cm"`` — distance from the camera, or ``None`` if no
          ``tag_size_cm`` was given to ``setup_apriltags()``
        - ``"rotation_deg"`` — how far the tag is tilted in the picture,
          + = counter-clockwise

        Example::

            tags = robot.camera.find_apriltags()
            for tag in tags:
                robot.log(f"Tag {tag['id']} is {tag['distance_cm']:.0f} cm away")
        """
        import numpy as np
        cv2 = _cv()

        if frame is None:
            frame = self.read()

        if self._tag_detector is None:
            dictionary = cv2.aruco.getPredefinedDictionary(
                getattr(cv2.aruco, _APRILTAG_FAMILIES[self._tag_family])
            )
            self._tag_detector = cv2.aruco.ArucoDetector(
                dictionary, cv2.aruco.DetectorParameters()
            )

        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self._tag_detector.detectMarkers(gray)
        if ids is None:
            return []

        height, width = frame.shape[:2]
        focal_px = self._tag_focal_px * width / _FOCAL_REF_WIDTH

        tags = []
        for tag_corners, tag_id in zip(corners, ids.flatten()):
            pts = tag_corners[0]   # (4, 2): TL, TR, BR, BL
            cx = float(pts[:, 0].mean())
            cy = float(pts[:, 1].mean())

            # Average the top and bottom edges for a steadier width
            width_px = float(
                np.linalg.norm(pts[1] - pts[0]) + np.linalg.norm(pts[2] - pts[3])
            ) / 2
            if width_px < 1:
                continue

            offset_px = cx - width / 2
            distance_cm = None
            if self._tag_size_cm is not None:
                distance_cm = round(self._tag_size_cm * focal_px / width_px, 1)

            # Image y points down, so negate to make counter-clockwise positive
            top = pts[1] - pts[0]
            rotation_deg = -math.degrees(math.atan2(float(top[1]), float(top[0])))

            tags.append({
                "id":           int(tag_id),
                "center":       (int(round(cx)), int(round(cy))),
                "corners":      [(int(round(x)), int(round(y))) for x, y in pts],
                "width_px":     round(width_px, 1),
                "offset_px":    round(offset_px, 1),
                "offset":       round(offset_px / (width / 2), 3),
                # "+ 0.0" turns a rounded -0.0 into a plain 0.0 for display
                "angle_deg":    round(-math.degrees(math.atan2(offset_px, focal_px)), 1) + 0.0,
                "distance_cm":  distance_cm,
                "rotation_deg": round(rotation_deg, 1) + 0.0,
            })

        tags.sort(key=lambda t: t["width_px"], reverse=True)
        return tags

    def find_apriltag(self, tag_id: int, frame: np.ndarray | None = None) -> dict | None:
        """Find one AprilTag by its number.

        Returns the same dictionary as ``find_apriltags()``, or ``None`` if
        that tag isn't visible. If the tag appears more than once, the
        nearest copy is returned.

        Example::

            tag = robot.camera.find_apriltag(3)
            if tag is not None:
                robot.log(f"Tag 3 is {tag['angle_deg']:+.0f}° away")
        """
        for tag in self.find_apriltags(frame):
            if tag["id"] == tag_id:
                return tag
        return None

    def draw_apriltags(self, frame: np.ndarray, tags: list[dict] | dict | None) -> np.ndarray:
        """Return a copy of ``frame`` with each tag outlined and labelled.

        ``tags`` is the list from ``find_apriltags()``, or a single tag from
        ``find_apriltag()`` (``None`` draws nothing). Pass the result to
        ``show()`` to see it on the dashboard.

        Example::

            frame = robot.camera.read()
            tags  = robot.camera.find_apriltags(frame)
            robot.camera.show(robot.camera.draw_apriltags(frame, tags))
        """
        import numpy as np
        cv2 = _cv()

        out = frame.copy()
        if tags is None:
            return out
        if isinstance(tags, dict):
            tags = [tags]

        for tag in tags:
            pts = np.array(tag["corners"], dtype=np.int32)
            cv2.polylines(out, [pts], isClosed=True, color=(0, 255, 0), thickness=2)
            # Mark the top-left corner so the tag's orientation is visible
            cv2.circle(out, tuple(int(v) for v in pts[0]), 4, (0, 0, 255), -1)
            cv2.circle(out, tag["center"], 4, (0, 255, 0), -1)

            label = f"ID {tag['id']}"
            if tag.get("distance_cm") is not None:
                label += f"  {tag['distance_cm']:.0f} cm"
            x = int(pts[:, 0].min())
            y = max(int(pts[:, 1].min()) - 10, 15)
            cv2.putText(out, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (0, 0, 0), 4)            # dark outline for contrast
            cv2.putText(out, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (0, 255, 0), 2)
        return out
