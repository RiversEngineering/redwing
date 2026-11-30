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
_DEFAULT_FOCAL_PX = 280.0   # AR0234 camera, 2.1 mm wide-angle lens

# Built-in colors as OpenCV HSV ranges (H 0–179, S and V 0–255). When the
# lower hue is above the upper hue the range wraps around the hue circle —
# red sits at both ends of it.
_BUILTIN_COLORS = {
    "red":    ((160, 80, 80),  (10, 255, 255)),
    "orange": ((5, 100, 100),  (20, 255, 255)),
    "yellow": ((20, 100, 100), (35, 255, 255)),
    "green":  ((40, 60, 60),   (90, 255, 255)),
    "blue":   ((100, 80, 80),  (140, 255, 255)),
}


def _check_hsv(value, what: str) -> tuple[int, int, int]:
    """Validate one HSV triple and return it as ints."""
    try:
        h, s, v = (int(round(x)) for x in value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be three numbers (h, s, v), got {value!r}") from None
    if not (0 <= h <= 179 and 0 <= s <= 255 and 0 <= v <= 255):
        raise ValueError(
            f"{what} {value!r} is out of range — hue is 0–179, "
            "saturation and value are 0–255 (OpenCV's HSV scale)"
        )
    return h, s, v


class Camera:
    """Access the robot's webcam and control what appears on the dashboard.

    Example::

        # Show the raw camera feed on the dashboard
        robot.camera.show()

        # Read, process, and display a frame
        frame = robot.camera.read()
        # ... do OpenCV processing ...
        robot.camera.show(frame)

        # Find colored objects and AprilTags
        ball = robot.camera.find_blob("red")
        tags = robot.camera.find_apriltags()
    """

    def __init__(self, conn):
        self._conn = conn
        # Focal length for distance/angle — see set_focal_px()
        self._focal_px = _DEFAULT_FOCAL_PX
        # AprilTag settings — see setup_apriltags()
        self._tag_detector = None
        self._tag_family = "36h11"
        self._tag_size_cm: float | None = None
        # Color settings — see setup_colors() and add_color()
        self._colors: dict[str, tuple] = dict(_BUILTIN_COLORS)
        self._min_area = 200
        self._object_width_cm: float | None = None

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
        color,
    ) -> np.ndarray:
        """Return a binary mask highlighting pixels of the given color.

        ``color`` is a color name — ``"red"``, ``"orange"``, ``"yellow"``,
        ``"green"``, ``"blue"``, or one added with ``add_color()`` — or an
        HSV range ``((h_lo, s_lo, v_lo), (h_hi, s_hi, v_hi))``.

        Example::

            frame = robot.camera.read()
            mask  = robot.camera.color_mask(frame, "red")
            area  = cv2.countNonZero(mask)
            if area > 500:
                robot.log("Red object detected!")
        """
        cv2 = _cv()
        _, lower, upper = self._resolve_color(color)
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        return self._mask_from_hsv(hsv, lower, upper)

    def _resolve_color(self, color) -> tuple[str, tuple, tuple]:
        """Turn a color name or (lower, upper) HSV range into (name, lower, upper)."""
        if isinstance(color, str):
            if color not in self._colors:
                raise ValueError(
                    f"Unknown color '{color}'. Choose from: "
                    f"{', '.join(self._colors)} — or add your own with add_color()."
                )
            lower, upper = self._colors[color]
            return color, lower, upper
        try:
            lower, upper = color
        except (TypeError, ValueError):
            raise ValueError(
                'color must be a name like "red" or an HSV range '
                "((h_lo, s_lo, v_lo), (h_hi, s_hi, v_hi))"
            ) from None
        return "custom", _check_hsv(lower, "lower"), _check_hsv(upper, "upper")

    @staticmethod
    def _mask_from_hsv(hsv: np.ndarray, lower, upper) -> np.ndarray:
        import numpy as np
        cv2 = _cv()
        lo = np.array(lower, dtype=np.uint8)
        hi = np.array(upper, dtype=np.uint8)
        if lower[0] <= upper[0]:
            mask = cv2.inRange(hsv, lo, hi)
        else:
            # Hue wraps (e.g. red): lower..179 plus 0..upper
            mask = (cv2.inRange(hsv, lo, np.array([179, hi[1], hi[2]], dtype=np.uint8))
                    | cv2.inRange(hsv, np.array([0, lo[1], lo[2]], dtype=np.uint8), hi))
        # Remove speckle noise
        return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))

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
    # Focal length (shared by AprilTags and color blobs)
    # ------------------------------------------------------------------

    def set_focal_px(self, focal_px: float):
        """Set the camera's focal length in pixels, for a 640-pixel-wide image.

        Used for every ``distance_cm`` and ``angle_deg``, from both
        ``find_apriltags()`` and ``find_blobs()``. It's scaled automatically
        if the dashboard is set to a different resolution.

        The default (280) suits the AR0234 camera with its 2.1 mm
        wide-angle lens; a typical ~70° webcam is about 450. To calibrate
        it, hold an object of known width ``W`` cm at a known distance ``D``
        cm, at 640×480, and use ``focal_px = width_px * D / W``.
        """
        if focal_px <= 0:
            raise ValueError("focal_px must be greater than 0.")
        self._focal_px = float(focal_px)

    def _scaled_focal(self, frame_width: int) -> float:
        return self._focal_px * frame_width / _FOCAL_REF_WIDTH

    def _direction(self, cx: float, frame_width: int) -> dict:
        """offset_px / offset / angle_deg for a horizontal pixel position."""
        offset_px = cx - frame_width / 2
        angle = -math.degrees(math.atan2(offset_px, self._scaled_focal(frame_width)))
        return {
            "offset_px": round(offset_px, 1),
            "offset":    round(offset_px / (frame_width / 2), 3),
            # "+ 0.0" turns a rounded -0.0 into a plain 0.0 for display
            "angle_deg": round(angle, 1) + 0.0,
        }

    # ------------------------------------------------------------------
    # AprilTags
    # ------------------------------------------------------------------

    def setup_apriltags(
        self,
        tag_size_cm: float | None = None,
        focal_px: float | None = None,
        family: str = "36h11",
    ):
        """Set up AprilTag detection. Call once, before your loop.

        ``tag_size_cm`` is the side length of the printed tag's black
        square. Without it, tags are still found but ``distance_cm`` is
        ``None``.

        ``focal_px``, if given, does the same as ``set_focal_px()``: the
        camera's focal length in pixels for a 640-pixel-wide image (default
        280, for the AR0234 camera). To calibrate it, hold a tag at a known
        distance ``D`` cm at 640×480 and use
        ``focal_px = tag["width_px"] * D / tag_size_cm``.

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
        if focal_px is not None:
            self.set_focal_px(focal_px)
        self._tag_size_cm = None if tag_size_cm is None else float(tag_size_cm)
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
        focal_px = self._scaled_focal(width)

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
                **self._direction(cx, width),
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
            self._label(out, label, (x, y))
        return out

    # ------------------------------------------------------------------
    # Color blobs
    # ------------------------------------------------------------------

    def setup_colors(self, min_area: int = 200, object_width_cm: float | None = None):
        """Set up color-blob detection. Optional — call once, before your loop.

        ``min_area`` ignores blobs smaller than this many pixels (at
        640×480; scaled for other resolutions), which filters out noise.

        ``object_width_cm`` is the real width of the object you're tracking,
        e.g. a ball's diameter. With it, blobs get a ``distance_cm``. It
        works best for balls, which look the same width from any side.

        Example::

            robot.camera.setup_colors(min_area=300, object_width_cm=6.5)
        """
        if min_area < 0:
            raise ValueError("min_area must be 0 or more.")
        if object_width_cm is not None and object_width_cm <= 0:
            raise ValueError("object_width_cm must be greater than 0.")
        self._min_area = int(min_area)
        self._object_width_cm = None if object_width_cm is None else float(object_width_cm)

    def add_color(self, name: str, lower, upper):
        """Save an HSV range under a name, to use like ``"red"`` or ``"blue"``.

        ``lower`` and ``upper`` are ``(h, s, v)`` on OpenCV's scale: hue
        0–179, saturation and value 0–255. If ``lower``'s hue is above
        ``upper``'s, the range wraps around (as red does). Reusing a
        built-in name replaces it. The easiest way to get the numbers is
        ``sample_color()``.

        Example::

            robot.camera.add_color("ball", (5, 120, 90), (25, 255, 255))
            ball = robot.camera.find_blob("ball")
        """
        if not isinstance(name, str) or not name:
            raise ValueError("Color name must be a non-empty string.")
        self._colors[name] = (_check_hsv(lower, "lower"), _check_hsv(upper, "upper"))

    def find_blobs(
        self,
        color,
        frame: np.ndarray | None = None,
        object_width_cm: float | None = None,
    ) -> list[dict]:
        """Find every blob of a color and return a list of dictionaries.

        ``color`` is a color name (``"red"``, ``"orange"``, ``"yellow"``,
        ``"green"``, ``"blue"`` or one from ``add_color()``), an HSV range
        ``((h_lo, s_lo, v_lo), (h_hi, s_hi, v_hi))``, or a list of these to
        look for several colors at once. If ``frame`` is left out, a new
        frame is read from the camera. ``object_width_cm`` overrides the one
        from ``setup_colors()`` for this call.

        The list is sorted largest first, so ``blobs[0]`` is the biggest.
        It's empty if nothing is found.

        Each dictionary has:

        - ``"color"`` — which color matched (``"custom"`` for an HSV range)
        - ``"center"`` — ``(x, y)`` pixel position of the blob's centre
        - ``"area"`` — size in pixels
        - ``"box"`` — bounding rectangle ``(x, y, w, h)``
        - ``"width_px"``, ``"height_px"`` — size of that rectangle
        - ``"offset_px"`` — pixels from the middle of the picture to the
          blob's centre (+ = right of centre)
        - ``"offset"`` — the same, from -1.0 (left edge) to +1.0 (right edge)
        - ``"angle_deg"`` — direction to the blob in degrees, **+ = left**,
          so ``drive.rotate_by(blob["angle_deg"])`` turns to face it
        - ``"distance_cm"`` — distance from the camera, or ``None`` if no
          ``object_width_cm`` was given
        - ``"circularity"`` — 0 to 1, where 1 is a perfect circle. Helps tell
          a ball from other things of the same color.

        Example::

            for blob in robot.camera.find_blobs(["red", "blue"]):
                robot.log(f"{blob['color']} blob at {blob['center']}")
        """
        cv2 = _cv()

        if frame is None:
            frame = self.read()
        if object_width_cm is None:
            object_width_cm = self._object_width_cm

        # A list of colors — but a single HSV range is also a 2-item sequence
        # of triples, so only treat it as a list if it isn't one.
        if isinstance(color, str) or self._looks_like_range(color):
            colors = [color]
        else:
            colors = list(color)
        resolved = [self._resolve_color(c) for c in colors]

        height, width = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        min_area = self._min_area * (width * height) / (640 * 480)
        focal_px = self._scaled_focal(width)

        blobs = []
        for name, lower, upper in resolved:
            mask = self._mask_from_hsv(hsv, lower, upper)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                area = cv2.contourArea(contour)
                if area < max(min_area, 1):
                    continue
                m = cv2.moments(contour)
                if m["m00"] == 0:
                    continue
                cx = m["m10"] / m["m00"]
                cy = m["m01"] / m["m00"]
                x, y, w, h = cv2.boundingRect(contour)
                perimeter = cv2.arcLength(contour, True)
                circularity = 4 * math.pi * area / (perimeter * perimeter) if perimeter else 0.0

                distance_cm = None
                if object_width_cm is not None:
                    distance_cm = round(object_width_cm * focal_px / w, 1)

                blobs.append({
                    "color":       name,
                    "center":      (int(round(cx)), int(round(cy))),
                    "area":        int(area),
                    "box":         (int(x), int(y), int(w), int(h)),
                    "width_px":    int(w),
                    "height_px":   int(h),
                    **self._direction(cx, width),
                    "distance_cm": distance_cm,
                    "circularity": round(min(circularity, 1.0), 2),
                })

        blobs.sort(key=lambda b: b["area"], reverse=True)
        return blobs

    @staticmethod
    def _looks_like_range(color) -> bool:
        """True for ((h, s, v), (h, s, v)) — a single HSV range."""
        try:
            lower, upper = color
            return (not isinstance(lower, str) and len(lower) == 3
                    and not isinstance(upper, str) and len(upper) == 3)
        except (TypeError, ValueError):
            return False

    def find_blob(
        self,
        color,
        frame: np.ndarray | None = None,
        object_width_cm: float | None = None,
    ) -> dict | None:
        """Find the largest blob of a color, or ``None`` if there isn't one.

        Takes the same arguments and returns the same dictionary as
        ``find_blobs()``.

        Example::

            ball = robot.camera.find_blob("orange")
            if ball is not None:
                robot.log(f"Ball is {ball['angle_deg']:+.0f}° away")
        """
        blobs = self.find_blobs(color, frame, object_width_cm)
        return blobs[0] if blobs else None

    def draw_blobs(self, frame: np.ndarray, blobs: list[dict] | dict | None) -> np.ndarray:
        """Return a copy of ``frame`` with each blob boxed and labelled.

        ``blobs`` is the list from ``find_blobs()``, or a single blob from
        ``find_blob()`` (``None`` draws nothing).

        Example::

            frame = robot.camera.read()
            blobs = robot.camera.find_blobs("red", frame)
            robot.camera.show(robot.camera.draw_blobs(frame, blobs))
        """
        cv2 = _cv()

        out = frame.copy()
        if blobs is None:
            return out
        if isinstance(blobs, dict):
            blobs = [blobs]

        for blob in blobs:
            x, y, w, h = blob["box"]
            cv2.rectangle(out, (x, y), (x + w, y + h), (0, 255, 0), 2)
            cv2.circle(out, blob["center"], 4, (0, 255, 0), -1)
            label = blob["color"]
            if blob.get("distance_cm") is not None:
                label += f"  {blob['distance_cm']:.0f} cm"
            self._label(out, label, (x, max(y - 10, 15)))
        return out

    @staticmethod
    def _label(img: np.ndarray, text: str, org: tuple[int, int]):
        """Green text with a dark outline so it reads on any background."""
        cv2 = _cv()
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

    def sample_color(self, frame: np.ndarray | None = None, size: int = 30) -> dict:
        """Measure the color in a square at the middle of the picture.

        Hold the object so it fills the square (``draw_color_sample()``
        shows where it is), then use the suggested range with
        ``add_color()``. ``size`` is the square's side in pixels at 640×480.

        Returns a dictionary with:

        - ``"hsv"`` — the average ``(h, s, v)`` in the square
        - ``"lower"``, ``"upper"`` — a suggested range for ``add_color()``
        - ``"box"`` — the sampled square ``(x, y, w, h)``
        - ``"reliable"`` — ``False`` if the color is too pale, grey or dark
          to track well (low saturation or brightness)

        Example::

            sample = robot.camera.sample_color()
            robot.log(f"add_color('mine', {sample['lower']}, {sample['upper']})")
        """
        import numpy as np
        cv2 = _cv()

        if frame is None:
            frame = self.read()
        height, width = frame.shape[:2]
        side = max(4, int(round(size * width / _FOCAL_REF_WIDTH)))
        x0 = (width - side) // 2
        y0 = (height - side) // 2
        patch = cv2.cvtColor(frame[y0:y0 + side, x0:x0 + side], cv2.COLOR_BGR2HSV)
        hue = patch[:, :, 0].astype(np.float64).ravel()
        sat = patch[:, :, 1].astype(np.float64).ravel()
        val = patch[:, :, 2].astype(np.float64).ravel()

        # Hue is an angle (0–179 ↔ 0–360°), so average it on the circle —
        # otherwise red pixels at 2 and 177 would average to green-ish 90.
        rad = hue * (2 * math.pi / 180)
        mean_rad = math.atan2(np.sin(rad).mean(), np.cos(rad).mean())
        h = int(round(mean_rad * 180 / (2 * math.pi))) % 180
        s = int(round(np.median(sat)))
        v = int(round(np.median(val)))

        # Hue ±12, and accept anything at least a bit paler/darker than the
        # palest/darkest tenth of the sample, so shadows still match.
        lower = ((h - 12) % 180, int(max(40, np.percentile(sat, 10) - 40)),
                 int(max(40, np.percentile(val, 10) - 60)))
        upper = ((h + 12) % 180, 255, 255)

        return {
            "hsv":      (h, s, v),
            "lower":    lower,
            "upper":    upper,
            "box":      (x0, y0, side, side),
            "reliable": s >= 60 and v >= 50,
        }

    def draw_color_sample(self, frame: np.ndarray, sample: dict | None = None) -> np.ndarray:
        """Return a copy of ``frame`` showing the ``sample_color()`` square.

        The measured HSV numbers are written below the square, with a
        swatch of the measured color beside it. If ``sample`` is left out,
        the frame is sampled first.
        """
        import numpy as np
        cv2 = _cv()

        out = frame.copy()
        if sample is None:
            sample = self.sample_color(frame)
        x, y, w, h = sample["box"]
        cv2.rectangle(out, (x - 2, y - 2), (x + w + 1, y + h + 1), (255, 255, 255), 2)
        cv2.rectangle(out, (x - 4, y - 4), (x + w + 3, y + h + 3), (0, 0, 0), 1)

        hh, ss, vv = sample["hsv"]
        swatch = cv2.cvtColor(np.uint8([[[hh, ss, vv]]]), cv2.COLOR_HSV2BGR)[0, 0]
        sx, sy = x + w + 12, y
        cv2.rectangle(out, (sx, sy), (sx + h, sy + h), tuple(int(c) for c in swatch), -1)
        cv2.rectangle(out, (sx, sy), (sx + h, sy + h), (255, 255, 255), 1)

        text = f"H{hh} S{ss} V{vv}"
        if not sample.get("reliable", True):
            text += "  (too pale/dark)"
        self._label(out, text, (x, y + h + 24))
        return out
