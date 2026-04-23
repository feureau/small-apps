"""
image_cropper.py  –  Multi-region image cropper  (PyQt6 + Pillow)
─────────────────────────────────────────────────────────────────
Install:
    pip install PyQt6 Pillow easyocr opencv-python

Run:
    python image_cropper.py

Controls:
    📂 Open  / Ctrl+O  – file picker
    📋 Paste / Ctrl+V  – paste image from clipboard
    Drag & drop        – drop an image file onto the canvas
    Click-drag         – draw a crop rectangle
    ✂ Crop  / Enter   – save every marked region as a PNG
    ↩ Undo  / Ctrl+Z  – remove the last rectangle
    🗑 Clear / Esc     – remove all rectangles

Output files are saved next to the source file:
    <name>_crop_1.png, _crop_2.png, …
Pasted images go to ~/clipboard_crop_1.png, …
"""

import os
import sys

import cv2
import easyocr
import numpy as np
from PIL import Image

from PyQt6.QtCore import Qt, QPoint, QRect
from PyQt6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

CANVAS_W = 840
CANVAS_H = 560


# ── image conversion helpers (no PIL.ImageQt dependency) ──────────────────────
def pil_to_qpixmap(img: Image.Image, w: int, h: int) -> QPixmap:
    """Convert a PIL Image to a QPixmap, scaled to (w, h)."""
    rgba = img.convert("RGBA")
    # Scale using Pillow (avoids needing Qt scaling here)
    rgba = rgba.resize((w, h), Image.LANCZOS)
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    # Keep a reference to data so it isn't GC'd before QImage is done with it
    qimg._data_ref = data
    return QPixmap.fromImage(qimg)


def qimage_to_pil(qimg: QImage) -> Image.Image:
    """Convert a QImage to a PIL Image via raw bytes."""
    qimg = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = qimg.width(), qimg.height()
    ptr = qimg.bits()
    ptr.setsize(h * w * 4)
    return Image.frombytes("RGBA", (w, h), bytes(ptr))


# ══════════════════════════════════════════════════════════════════════════════
class ImageCanvas(QWidget):
    """The drawing area: displays the image and lets the user draw rectangles."""

    def __init__(self, status_cb, count_cb, parent=None):
        super().__init__(parent)
        self.status_cb = status_cb
        self.count_cb = count_cb

        self.setFixedSize(CANVAS_W, CANVAS_H)
        self.setAcceptDrops(True)

        self.orig_img = None  # PIL Image (original resolution)
        self.src_path = None
        self.display_pix = None  # QPixmap fitted to canvas
        self.img_scale = 1.0
        self.img_off = (0.0, 0.0)

        self.rects = []  # confirmed [(x1,y1,x2,y2)] in image coords
        self.live_start = None
        self.live_end = None

    # ── coordinate helpers ─────────────────────────────────────────────────
    def _c2i(self, cx, cy):
        ox, oy = self.img_off
        s = self.img_scale
        return (cx - ox) / s, (cy - oy) / s

    def _i2c(self, ix, iy):
        ox, oy = self.img_off
        s = self.img_scale
        return ox + ix * s, oy + iy * s

    def _clamp(self, ix, iy):
        if self.orig_img is None:
            return ix, iy
        iw, ih = self.orig_img.size
        return max(0.0, min(float(iw), ix)), max(0.0, min(float(ih), iy))

    # ── load ───────────────────────────────────────────────────────────────
    def load_image(self, img: Image.Image, path=None):
        self.orig_img = img
        self.src_path = path
        self.rects.clear()
        self.live_start = self.live_end = None

        iw, ih = img.size
        s = min(CANVAS_W / iw, CANVAS_H / ih, 1.0)
        dw, dh = int(iw * s), int(ih * s)
        ox = (CANVAS_W - dw) / 2.0
        oy = (CANVAS_H - dh) / 2.0

        self.img_scale = s
        self.img_off = (ox, oy)
        self.display_pix = pil_to_qpixmap(img, dw, dh)

        self.update()
        self.count_cb(0)
        fname = os.path.basename(path) if path else "clipboard image"
        self.status_cb(
            f"Loaded {iw}×{ih} px  ({fname})  –  draw rectangles then Enter to crop"
        )

    # ── paint ──────────────────────────────────────────────────────────────
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#1e293b"))

        if self.display_pix is None:
            painter.setPen(QColor("#475569"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "📂  Open a file   •   Ctrl+V to paste   •   drag && drop here",
            )
            return

        ox, oy = self.img_off
        painter.drawPixmap(int(ox), int(oy), self.display_pix)

        for r in self.rects:
            self._paint_rect(painter, r, "#3b82f6", "#1e3a5f")

        if self.live_start and self.live_end:
            ix1, iy1 = self._clamp(*self._c2i(self.live_start.x(), self.live_start.y()))
            ix2, iy2 = self._clamp(*self._c2i(self.live_end.x(), self.live_end.y()))
            self._paint_rect(painter, (ix1, iy1, ix2, iy2), "#fbbf24", "#3d2e00")

    def _paint_rect(self, painter, r, stroke_hex, fill_hex, alpha=110):
        x1, y1 = self._i2c(min(r[0], r[2]), min(r[1], r[3]))
        x2, y2 = self._i2c(max(r[0], r[2]), max(r[1], r[3]))
        w, h = x2 - x1, y2 - y1
        if w < 1 or h < 1:
            return
        qr = QRect(int(x1), int(y1), int(w), int(h))
        fill = QColor(fill_hex)
        fill.setAlpha(alpha)
        painter.fillRect(qr, fill)
        painter.setPen(QPen(QColor(stroke_hex), 2))
        painter.drawRect(qr)

    # ── mouse ──────────────────────────────────────────────────────────────
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.orig_img:
            pt = event.position().toPoint()
            self.live_start = pt
            self.live_end = pt

    def mouseMoveEvent(self, event):
        if self.live_start and self.orig_img:
            self.live_end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.live_start:
            ix1, iy1 = self._clamp(*self._c2i(self.live_start.x(), self.live_start.y()))
            ix2, iy2 = self._clamp(*self._c2i(self.live_end.x(), self.live_end.y()))
            if abs(ix2 - ix1) > 4 and abs(iy2 - iy1) > 4:
                self.rects.append((ix1, iy1, ix2, iy2))
                n = len(self.rects)
                self.count_cb(n)
                self.status_cb(
                    "Draw more regions  •  Enter = crop  •  Ctrl+Z = undo  •  Esc = clear"
                )
            self.live_start = self.live_end = None
            self.update()

    # ── drag & drop ────────────────────────────────────────────────────────
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        try:
            img = Image.open(path)
            img.load()
            self.load_image(img, path)
        except Exception as ex:
            self.status_cb(f"⚠  Cannot open dropped file: {ex}")

    # ── actions ────────────────────────────────────────────────────────────
    def undo_last(self):
        if self.rects:
            self.rects.pop()
            n = len(self.rects)
            self.count_cb(n)
            self.status_cb("Last rectangle removed" if n else "All rectangles cleared")
            self.update()

    def clear_all(self):
        self.rects.clear()
        self.live_start = self.live_end = None
        self.count_cb(0)
        self.status_cb("All rectangles cleared")
        self.update()

    def do_crop(self):
        if not self.orig_img or not self.rects:
            self.status_cb("⚠  Load an image and draw at least one rectangle first")
            return

        img = self.orig_img
        path = self.src_path
        if path:
            base = os.path.splitext(path)[0]
            out_dir = os.path.dirname(os.path.abspath(path))
        else:
            out_dir = os.path.join(os.path.expanduser("~"), "Pictures")
            os.makedirs(out_dir, exist_ok=True)
            base = os.path.join(out_dir, "clipboard_crop")

        iw, ih = img.size
        for i, r in enumerate(self.rects, start=1):
            x1 = int(max(0, min(r[0], r[2])))
            y1 = int(max(0, min(r[1], r[3])))
            x2 = int(min(iw, max(r[0], r[2])))
            y2 = int(min(ih, max(r[1], r[3])))
            img.crop((x1, y1, x2, y2)).save(f"{base}_crop_{i}.png")

        n = len(self.rects)
        self.rects.clear()
        self.live_start = self.live_end = None
        self.count_cb(0)
        self.update()
        self.status_cb(f"✓  Saved {n} crop{'s' if n > 1 else ''}  →  {out_dir}")

    def auto_detect(self):
        if not self.orig_img:
            self.status_cb("⚠  Load an image first")
            return

        self.status_cb("🔍  Detecting regions...")
        self.update()

        img = self.orig_img.convert("RGB")
        img_np = np.array(img)
        ih, iw = img_np.shape[:2]

        detected = []
        min_area = 2500

        reader = easyocr.Reader(["en"], gpu=False)

        ocr_results = reader.readtext(img_np)
        for bbox, text, conf in ocr_results:
            if conf < 0.5:
                continue
            x1, y1 = bbox[0]
            x2, y2 = bbox[2]
            w, h = x2 - x1, y2 - y1
            if w * h >= min_area:
                detected.append((x1, y1, x2, y2))

        gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 50, 150)
        contours, _ = cv2.findContours(
            edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h >= min_area:
                detected.append((x, y, x + w, y + h))

        for r in detected:
            cx1, cy1 = self._i2c(r[0], r[1])
            cx2, cy2 = self._i2c(r[2], r[3])
            self.rects.append((r[0], r[1], r[2], r[3]))
            n = len(self.rects)
            self.count_cb(n)

        n_detected = len(detected)
        if n_detected == 0:
            self.status_cb("⚠  No obvious regions detected")
        else:
            self.status_cb(
                f"✓  Detected {n_detected} region{'s' if n_detected > 1 else ''}  •  "
                "review and press Enter to crop"
            )
        self.update()


# ══════════════════════════════════════════════════════════════════════════════
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("✂  Image Cropper")
        self.setStyleSheet("background-color: #0f172a; color: white;")

        self.status = QStatusBar()
        self.status.setStyleSheet("color: #64748b; font-size: 12px;")
        self.setStatusBar(self.status)

        self.count_lbl = QLabel("0 crop regions")
        self.count_lbl.setStyleSheet(
            "color: #38bdf8; font-weight: bold; font-size: 13px;"
        )
        self.status.addPermanentWidget(self.count_lbl)
        self.set_status(
            "Open a file  •  Ctrl+V to paste  •  drag & drop  •  "
            "draw rectangles  •  Enter to crop"
        )

        self.canvas = ImageCanvas(
            status_cb=self.set_status,
            count_cb=self.set_count,
        )

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        toolbar.addWidget(self._btn("📂  Open  (Ctrl+O)", "#1d4ed8", self.open_file))
        toolbar.addWidget(self._btn("📋  Paste  (Ctrl+V)", "#1d4ed8", self.paste_image))
        toolbar.addWidget(
            self._btn("🔍  Auto Detect  (Ctrl+D)", "#1d4ed8", self.canvas.auto_detect)
        )
        toolbar.addSpacing(8)
        toolbar.addWidget(self._btn("✂  Crop  (Enter)", "#047857", self.canvas.do_crop))
        toolbar.addWidget(
            self._btn("↩  Undo  (Ctrl+Z)", "#6d28d9", self.canvas.undo_last)
        )
        toolbar.addWidget(
            self._btn("🗑  Clear  (Esc)", "#b91c1c", self.canvas.clear_all)
        )
        toolbar.addStretch()
        toolbar.addWidget(self.count_lbl)

        title = QLabel("✂  Image Cropper")
        title.setStyleSheet(
            "font-size: 22px; font-weight: bold; color: white; padding: 4px 0;"
        )

        root = QVBoxLayout()
        root.setContentsMargins(24, 16, 24, 8)
        root.setSpacing(10)
        root.addWidget(title)
        root.addLayout(toolbar)
        root.addWidget(self.canvas)

        container = QWidget()
        container.setLayout(root)
        self.setCentralWidget(container)
        self.adjustSize()

        QShortcut(QKeySequence("Return"), self).activated.connect(self.canvas.do_crop)
        QShortcut(QKeySequence("Escape"), self).activated.connect(self.canvas.clear_all)
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self.canvas.undo_last)
        QShortcut(QKeySequence("Ctrl+V"), self).activated.connect(self.paste_image)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self.open_file)
        QShortcut(QKeySequence("Ctrl+D"), self).activated.connect(
            self.canvas.auto_detect
        )

    def set_status(self, msg: str):
        self.status.showMessage(msg)

    def set_count(self, n: int):
        self.count_lbl.setText(f"{n} crop region{'s' if n != 1 else ''}")

    def _btn(self, label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.clicked.connect(slot)
        b.setStyleSheet(f"""
            QPushButton {{
                background-color: {color};
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 14px;
                font-size: 13px;
            }}
            QPushButton:hover   {{ background-color: {color}cc; }}
            QPushButton:pressed {{ background-color: {color}99; }}
        """)
        return b

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Image",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.tiff *.gif);;All files (*)",
        )
        if not path:
            return
        try:
            img = Image.open(path)
            img.load()
            self.canvas.load_image(img, path)
        except Exception as ex:
            self.set_status(f"⚠  Cannot open file: {ex}")

    def paste_image(self):
        clipboard = QApplication.clipboard()

        # Primary: QImage directly from clipboard (screenshots, Print Screen, etc.)
        qimg = clipboard.image()
        if not qimg.isNull():
            try:
                pil_img = qimage_to_pil(qimg)
                self.canvas.load_image(pil_img)
                return
            except Exception as ex:
                self.set_status(f"⚠  Paste conversion error: {ex}")
                return

        # Fallback: clipboard holds a copied file (e.g. from Windows Explorer)
        mime = clipboard.mimeData()
        if mime.hasUrls():
            path = mime.urls()[0].toLocalFile()
            if os.path.isfile(path):
                try:
                    img = Image.open(path)
                    img.load()
                    self.canvas.load_image(img, path)
                    return
                except Exception as ex:
                    self.set_status(f"⚠  Cannot open clipboard file: {ex}")
                    return

        self.set_status("⚠  Clipboard contains no image")


# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
