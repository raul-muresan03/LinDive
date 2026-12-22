"""Transparent agent-cursor overlay, drawn by a small Qt helper process.

Run under system python (`/usr/bin/python3`, like the AT-SPI helper) by
`src.app`: reads `{"points": [[x, y], ...], "tip": [x, y], "size": 64}`
JSON from stdin, glides a frameless translucent window along the points,
pulses the ring at the target, then exits. The arrow is drawn from code
with the Qt painter; no image asset is involved. PySide6 is imported
lazily in main() so the pure parse helper stays importable and testable
under the uv environment, which has no Qt.
"""

import json
import sys
import time

_ARROW_POINTS = ((24, 24), (24, 50), (31, 43), (36, 54), (40, 52), (35, 41), (44, 41))


def parse_points(payload: str) -> tuple[list[tuple[int, int]], tuple[int, int], int]:
    """Parse the glide payload from src.app into points, tip and size."""
    data = json.loads(payload)
    points = [(int(x), int(y)) for x, y in data["points"]]
    tip = (int(data["tip"][0]), int(data["tip"][1]))
    size = int(data["size"])
    return points, tip, size


def main() -> int:
    """Animate the overlay once; exit 2 on malformed payload, 0 on success."""
    try:
        points, tip, size = parse_points(sys.stdin.read())
    except (ValueError, KeyError, TypeError, IndexError):
        return 2
    if not points or size <= 0:
        return 2

    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QApplication, QWidget

    class CursorWindow(QWidget):
        """Frameless translucent window painting the arrow and target ring."""

        def __init__(self) -> None:
            super().__init__(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.ToolTip,
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.resize(size, size)
            self.ring_radius = 10

        def paintEvent(self, event: object) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            arrow = QPolygonF([QPointF(x, y) for x, y in _ARROW_POINTS])
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#111111"), 2))
            painter.drawPolygon(arrow)
            tip_x, tip_y = tip
            radius = self.ring_radius
            painter.setPen(QPen(QColor("#ff3b30"), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(tip_x - radius, tip_y - radius, 2 * radius, 2 * radius))
            painter.end()

    app = QApplication([])
    window = CursorWindow()
    tip_x, tip_y = tip
    for point_x, point_y in points:
        window.move(max(0, point_x - tip_x), max(0, point_y - tip_y))
        window.show()
        app.processEvents()
        time.sleep(0.018)
    for radius in (13, 10, 13, 10):
        window.ring_radius = radius
        window.update()
        app.processEvents()
        time.sleep(0.08)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
