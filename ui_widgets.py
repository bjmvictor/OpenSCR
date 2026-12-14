"""Custom widgets of the OpenSCR editor."""

import html
import math
import re
import time
from pathlib import Path

from PySide2.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide2.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QTextDocument, QTextOption,
)
from PySide2.QtWidgets import QAbstractItemView, QListWidget, QSizePolicy, QWidget

from builder import is_supported_media_file
from openscr_variables import render_variables


# Reference screen used to scale previews. The runtime draws at physical
# pixels, so a 1920x1080 monitor is the most common target.
REFERENCE_WIDTH = 1920.0
REFERENCE_HEIGHT = 1080.0


def cover_rect(source_size, target):
    """Rect that covers (crops) or fits the target keeping proportions."""
    if source_size.width() <= 0 or source_size.height() <= 0:
        return QRectF(target)
    scale = max(target.width() / source_size.width(),
                target.height() / source_size.height())
    width, height = source_size.width() * scale, source_size.height() * scale
    return QRectF(target.center().x() - width / 2, target.center().y() - height / 2,
                  width, height)


def contain_rect(source_size, target):
    if source_size.width() <= 0 or source_size.height() <= 0:
        return QRectF(target)
    scale = min(target.width() / source_size.width(),
                target.height() / source_size.height())
    width, height = source_size.width() * scale, source_size.height() * scale
    return QRectF(target.center().x() - width / 2, target.center().y() - height / 2,
                  width, height)


def sample_slide(index, size=QSize(640, 360)):
    """Placeholder artwork used when the project has fewer than 2 images."""
    palettes = (("#2563EB", "#7C3AED"), ("#F97316", "#DB2777"), ("#059669", "#0EA5E9"))
    start, end = palettes[index % len(palettes)]
    pixmap = QPixmap(size)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    gradient = QLinearGradient(0, 0, size.width(), size.height())
    gradient.setColorAt(0, QColor(start))
    gradient.setColorAt(1, QColor(end))
    painter.fillRect(pixmap.rect(), gradient)
    painter.setPen(QColor(255, 255, 255, 210))
    font = QFont("Segoe UI", 1, QFont.Bold)
    font.setPixelSize(int(size.height() * 0.38))
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "AB"[index % 2])
    painter.end()
    return pixmap


def load_scaled_pixmap(path, max_side=1280):
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return None
    if max(pixmap.width(), pixmap.height()) > max_side:
        pixmap = pixmap.scaled(max_side, max_side, Qt.KeepAspectRatio,
                               Qt.SmoothTransformation)
    return pixmap


# ------------------------------------------------------------
# Image list with drag & drop from the file manager
# ------------------------------------------------------------

class ImageDropList(QListWidget):
    """List that reorders internally and imports what is dropped from outside.

    Accepts image and video files, folders (their supported files,
    non-recursive) and http(s) links dragged from a browser. Network
    locations are accepted here: the user chose them explicitly.
    """

    filesDropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.placeholder = ""
        self.drop_active = False
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)

    @staticmethod
    def _external_files(event):
        mime = event.mimeData()
        if not mime.hasUrls():
            return []
        files = []
        for url in mime.urls():
            if url.scheme().lower() in ("http", "https"):
                files.append(url.toString())
                continue
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_dir():
                try:
                    children = sorted(path.iterdir(), key=lambda item: item.name.lower())
                except OSError:
                    continue
                files.extend(str(child) for child in children
                             if child.is_file() and is_supported_media_file(child))
            elif path.is_file() and is_supported_media_file(path):
                files.append(str(path))
        return files

    def _is_external(self, event):
        return event.source() is not self and event.mimeData().hasUrls()

    def dragEnterEvent(self, event):
        if self._is_external(event):
            if self._external_files(event):
                self.drop_active = True
                self.viewport().update()
                event.setDropAction(Qt.CopyAction)
                event.accept()
            else:
                event.ignore()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._is_external(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self.drop_active = False
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.drop_active = False
        self.viewport().update()
        if self._is_external(event):
            files = self._external_files(event)
            event.setDropAction(Qt.CopyAction)
            event.accept()
            if files:
                self.filesDropped.emit(files)
            return
        super().dropEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.count() and not self.drop_active:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        accent = self.palette().color(self.palette().Highlight)
        muted = self.palette().color(self.palette().PlaceholderText)
        rect = QRectF(self.viewport().rect()).adjusted(10, 10, -10, -10)
        pen = QPen(accent if self.drop_active else muted, 1.5, Qt.DashLine)
        painter.setPen(pen)
        if self.drop_active:
            fill = QColor(accent)
            fill.setAlpha(28)
            painter.setBrush(fill)
        painter.drawRoundedRect(rect, 10, 10)
        if not self.count():
            painter.setPen(muted)
            painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, self.placeholder)
        painter.end()


# ------------------------------------------------------------
# Transition preview
# ------------------------------------------------------------

class TransitionPreview(QWidget):
    """Animated approximation of the native runtime transitions."""

    HOLD_SECONDS = 0.9

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.slides = [sample_slide(0), sample_slide(1)]
        self.effects = ["fade"]
        self.effect_index = 0
        self.slide_index = 0
        self.duration = 1.5
        self.fit = "cover"
        self.background = QColor("#000000")
        self.phase_started = time.monotonic()
        self.transitioning = False
        self.caption = ""
        self.caption_provider = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(33)

    def heightForWidth(self, width):
        return int(width * 9 / 16)

    def hasHeightForWidth(self):
        return True

    def set_images(self, paths):
        slides = []
        for path in paths[:4]:
            pixmap = load_scaled_pixmap(path)
            if pixmap is not None:
                slides.append(pixmap)
        while len(slides) < 2:
            slides.append(sample_slide(len(slides)))
        self.slides = slides
        self.slide_index %= len(self.slides)
        self.update()

    def set_effects(self, effects):
        effects = [effect for effect in effects if effect] or ["fade"]
        if effects != self.effects:
            self.effects = effects
            self.effect_index = 0
            self.restart()

    def restart(self):
        self.transitioning = False
        self.phase_started = time.monotonic()
        self.update()

    def current_effect(self):
        return self.effects[self.effect_index % len(self.effects)]

    def showEvent(self, event):
        self.timer.start(33)
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    # -- animation ------------------------------------------------------

    def _progress(self):
        elapsed = time.monotonic() - self.phase_started
        if not self.transitioning:
            if elapsed >= self.HOLD_SECONDS:
                self.transitioning = True
                self.phase_started = time.monotonic()
            return None
        duration = max(0.1, min(self.duration, 4.0))
        progress = elapsed / duration
        if progress >= 1.0:
            self.transitioning = False
            self.phase_started = time.monotonic()
            self.slide_index = (self.slide_index + 1) % len(self.slides)
            self.effect_index = (self.effect_index + 1) % len(self.effects)
            return None
        return progress

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        width = area.width()
        height = width * 9 / 16
        if height > area.height():
            height = area.height()
            width = height * 16 / 9
        screen = QRectF(area.center().x() - width / 2, area.center().y() - height / 2,
                        width, height)

        clip = QPainterPath()
        clip.addRoundedRect(screen, 10, 10)
        painter.setClipPath(clip)
        painter.fillRect(screen, self.background)

        # Advance the animation first: when a transition ends, _progress()
        # moves to the next slide, and drawing the slides picked before that
        # would show the previous image for one frame (a visible blink).
        progress = self._progress()
        current = self.slides[self.slide_index % len(self.slides)]
        following = self.slides[(self.slide_index + 1) % len(self.slides)]
        if progress is None:
            self._draw(painter, current, screen)
        else:
            self._draw_transition(painter, current, following, screen,
                                  self._ease(progress), self.current_effect())

        painter.setClipping(False)
        if self.caption_provider is not None:
            self._draw_caption(painter, screen, self.caption_provider(self.current_effect()))
        painter.end()

    @staticmethod
    def _ease(progress):
        return 0.5 - 0.5 * math.cos(math.pi * progress)

    def _draw(self, painter, pixmap, screen, opacity=1.0, dx=0.0, dy=0.0, scale=1.0):
        rect = (cover_rect if self.fit == "cover" else contain_rect)(pixmap.size(), screen)
        if scale != 1.0:
            center = rect.center()
            rect = QRectF(0, 0, rect.width() * scale, rect.height() * scale)
            rect.moveCenter(center)
        rect.translate(dx, dy)
        painter.setOpacity(max(0.0, min(1.0, opacity)))
        painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        painter.setOpacity(1.0)

    def _draw_clipped(self, painter, pixmap, screen, clip_rect, opacity=1.0, dx=0.0):
        painter.save()
        painter.setClipRect(clip_rect, Qt.IntersectClip)
        self._draw(painter, pixmap, screen, opacity, dx)
        painter.restore()

    def _draw_transition(self, painter, current, following, screen, p, effect):
        w, h = screen.width(), screen.height()
        unit = w / REFERENCE_WIDTH
        if effect == "fade":
            self._draw(painter, current, screen, 1 - p)
            self._draw(painter, following, screen, p)
        elif effect == "slide_left":
            self._draw(painter, current, screen, dx=-w * p)
            self._draw(painter, following, screen, dx=w * (1 - p))
        elif effect == "slide_right":
            self._draw(painter, current, screen, dx=w * p)
            self._draw(painter, following, screen, dx=-w * (1 - p))
        elif effect == "slide_up":
            self._draw(painter, current, screen, dy=-h * p)
            self._draw(painter, following, screen, dy=h * (1 - p))
        elif effect == "slide_down":
            self._draw(painter, current, screen, dy=h * p)
            self._draw(painter, following, screen, dy=-h * (1 - p))
        elif effect == "zoom":
            self._draw(painter, current, screen, 1 - p * 0.35)
            self._draw(painter, following, screen, p, scale=1.12 - p * 0.12)
        elif effect == "gradient":
            self._draw(painter, current, screen)
            layer = QPixmap(int(math.ceil(w)), int(math.ceil(h)))
            layer.fill(Qt.transparent)
            layer_painter = QPainter(layer)
            layer_painter.setRenderHint(QPainter.SmoothPixmapTransform)
            local = QRectF(0, 0, w, h)
            rect = (cover_rect if self.fit == "cover" else contain_rect)(following.size(), local)
            layer_painter.drawPixmap(rect, following, QRectF(following.rect()))
            edge = p * 1.2 * w
            feather = 0.2 * w
            mask = QLinearGradient(edge - feather, 0, edge, 0)
            mask.setColorAt(0, QColor(0, 0, 0, 255))
            mask.setColorAt(1, QColor(0, 0, 0, 0))
            layer_painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            layer_painter.fillRect(local, mask)
            layer_painter.end()
            painter.drawPixmap(screen.topLeft(), layer)
        elif effect in ("pixel", "dissolve"):
            self._draw(painter, current, screen)
            cell = (72.0 if effect == "pixel" else 36.0) * unit
            columns, rows = int(math.ceil(w / cell)), int(math.ceil(h / cell))
            for row in range(rows):
                for column in range(columns):
                    if effect == "pixel":
                        threshold = ((row + column) % 9) / 9.0
                    else:
                        value = ((column * 73856093) ^ (row * 19349663)) & 0xFFFFFFFF
                        threshold = (value % 1000) / 1000.0
                    if p < threshold:
                        continue
                    self._draw_clipped(painter, following, screen, QRectF(
                        screen.left() + column * cell, screen.top() + row * cell,
                        cell + 0.5, cell + 0.5))
        elif effect == "glitch":
            self._draw(painter, current, screen, 1 - p)
            strip = 32.0 * unit
            for index in range(int(math.ceil(h / strip))):
                offset = ((index % 3) - 1) * (1 - p) * 42.0 * unit
                self._draw_clipped(painter, following, screen, QRectF(
                    screen.left(), screen.top() + index * strip, w, strip + 0.5),
                    p, offset)
        elif effect == "blinds":
            self._draw(painter, current, screen)
            strip = 48.0 * unit
            for index in range(int(math.ceil(h / strip))):
                self._draw_clipped(painter, following, screen, QRectF(
                    screen.left(), screen.top() + index * strip, w * p, strip + 0.5))
        else:
            self._draw(painter, following, screen, p)

    def _draw_caption(self, painter, screen, text):
        if not text:
            return
        font = QFont(self.font())
        font.setPointSizeF(max(8.0, self.font().pointSizeF()))
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        pad = 8
        box = QRectF(0, 0, metrics.horizontalAdvance(text) + pad * 2, metrics.height() + pad)
        box.moveTopLeft(QPointF(screen.left() + 12, screen.top() + 12))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        painter.drawRoundedRect(box, 8, 8)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(box, Qt.AlignCenter, text)


# ------------------------------------------------------------
# Text layout preview
# ------------------------------------------------------------

_MARKUP_TOKENS = re.compile(r"(\[/?b\]|\[/?i\]|\[size=\d+\]|\[/size\])")

_ALIGN = {
    "top_left": ("left", "top"), "top_center": ("center", "top"),
    "top_right": ("right", "top"), "center": ("center", "middle"),
    "bottom_left": ("left", "bottom"), "bottom_center": ("center", "bottom"),
    "bottom_right": ("right", "bottom"),
    "center_left": ("left", "middle"), "center_right": ("right", "middle"),
}
_FRACTION = {"left": 0.0, "center": 0.5, "right": 1.0,
             "top": 0.0, "middle": 0.5, "bottom": 1.0}


def markup_to_html(markup, base_size, scale, color):
    """Convert OpenSCR markup ([b], [i], [size=N]) into escaped HTML."""
    bold = italic = False
    size = base_size
    parts = []
    for token in _MARKUP_TOKENS.split(markup):
        if not token:
            continue
        if token in ("[b]", "[/b]"):
            bold = token == "[b]"
        elif token in ("[i]", "[/i]"):
            italic = token == "[i]"
        elif token.startswith("[size="):
            size = int(token[6:-1])
        elif token == "[/size]":
            size = base_size
        else:
            text = html.escape(token).replace("\n", "<br>")
            parts.append(
                f'<span style="font-size:{max(1.0, size * scale):.2f}px;'
                f'font-weight:{700 if bold else 400};'
                f'font-style:{"italic" if italic else "normal"};'
                f'color:{color}">{text}</span>'
            )
    return "".join(parts)


class LayoutPreview(QWidget):
    """Scaled 1920x1080 screen showing where every element is drawn
    (texts, images, and web pages as a labelled rectangle).

    Emits clicked() on a left click (used to open an enlarged copy)."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(240, 135)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.background_pixmap = None
        self.background = QColor("#000000")
        self.fit = "cover"
        self.layers = []
        self.selected = -1
        self.examples = None
        self.accent = QColor("#4F8CFF")
        self.element_pixmaps = {}
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update)
        self.clock.start(1000)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return int(width * 9 / 16)

    def sizeHint(self):
        return QSize(480, 270)

    def set_image(self, path):
        self.background_pixmap = load_scaled_pixmap(path) if path else None
        self.update()

    def copy_state(self, other):
        """Show exactly what another preview shows."""
        for name in ("background_pixmap", "background", "fit", "layers",
                     "selected", "examples", "accent", "element_pixmaps"):
            setattr(self, name, getattr(other, name))
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def set_layers(self, layers, selected):
        self.layers = layers
        self.selected = selected
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        width = area.width()
        height = width * 9 / 16
        if height > area.height():
            height = area.height()
            width = height * 16 / 9
        screen = QRectF(area.center().x() - width / 2, area.center().y() - height / 2,
                        width, height)
        clip = QPainterPath()
        clip.addRoundedRect(screen, 10, 10)
        painter.setClipPath(clip)
        painter.fillRect(screen, self.background)
        if self.background_pixmap is not None:
            pixmap = self.background_pixmap
            rect = (cover_rect if self.fit == "cover" else contain_rect)(pixmap.size(), screen)
            painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))

        scale = screen.width() / REFERENCE_WIDTH
        for index, layer in enumerate(self.layers):
            if not layer["enabled"]:
                continue
            selected = index == self.selected
            painter.save()
            painter.setOpacity(layer.get("opacity", 100) / 100.0)
            kind = layer.get("type", "text")
            if kind == "text" and layer["text"]:
                self._draw_layer(painter, screen, scale, layer, selected)
            elif kind in ("image", "web"):
                self._draw_box_element(painter, screen, scale, layer, selected)
            painter.restore()
        painter.end()

    def _element_pixmap(self, path):
        """(preview pixmap, width of the original image) of an image element."""
        if path not in self.element_pixmaps:
            if len(self.element_pixmaps) > 32:
                self.element_pixmaps.clear()
            original = QPixmap(str(path)) if path else QPixmap()
            if original.isNull():
                self.element_pixmaps[path] = (None, 0)
            else:
                preview = original
                if max(original.width(), original.height()) > 1024:
                    preview = original.scaled(1024, 1024, Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation)
                self.element_pixmaps[path] = (preview, original.width())
        return self.element_pixmaps[path]

    def _draw_box_element(self, painter, screen, scale, layer, selected):
        """Image or web element, sized and placed like the runtime does."""
        margin = layer["margin"]
        area = QRectF(
            screen.left() + margin["left"] * scale,
            screen.top() + margin["top"] * scale,
            screen.width() - (margin["left"] + margin["right"]) * scale,
            screen.height() - (margin["top"] + margin["bottom"]) * scale,
        )
        if area.width() <= 4 or area.height() <= 4:
            return
        pixmap = None
        if layer["type"] == "image":
            pixmap, original_width = self._element_pixmap(layer.get("path", ""))
            if pixmap is None:
                natural_w, natural_h = 320.0, 180.0
            else:
                natural_w = float(original_width)
                natural_h = natural_w * pixmap.height() / pixmap.width()
            width = float(layer.get("width") or natural_w)
            height = width * natural_h / natural_w
        else:
            width = float(layer.get("width", 480))
            height = float(layer.get("height", 270))
        width *= scale
        height *= scale
        fit = min(1.0, area.width() / width, area.height() / height)
        width *= fit
        height *= fit
        horizontal, vertical = _ALIGN.get(layer["position"], ("right", "bottom"))
        rect = QRectF(
            area.left() + (area.width() - width) * _FRACTION[horizontal],
            area.top() + (area.height() - height) * _FRACTION[vertical],
            width, height,
        )
        if pixmap is not None:
            painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        else:
            painter.save()
            fill = QColor(self.accent)
            fill.setAlpha(50)
            painter.setBrush(fill)
            painter.setPen(QPen(self.accent, 1.2, Qt.DashLine))
            painter.drawRoundedRect(rect, 4, 4)
            font = QFont("Segoe UI")
            font.setPixelSize(max(8, min(14, int(height / 4))))
            painter.setFont(font)
            painter.setPen(QColor("#FFFFFF"))
            if layer["type"] == "web":
                label = layer.get("url") or "Web"
                if layer.get("selector"):
                    label += "\n" + layer["selector"]
            else:
                label = layer.get("name", "")
            painter.drawText(rect.adjusted(4, 2, -4, -2),
                             Qt.AlignCenter | Qt.TextWrapAnywhere, label)
            painter.restore()
        if selected:
            painter.save()
            painter.setOpacity(1.0)
            painter.setPen(QPen(self.accent, 1.5, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 6, 6)
            painter.restore()

    def _draw_layer(self, painter, screen, scale, layer, selected):
        margin = layer["margin"]
        box = QRectF(
            screen.left() + margin["left"] * scale,
            screen.top() + margin["top"] * scale,
            screen.width() - (margin["left"] + margin["right"]) * scale,
            screen.height() - (margin["top"] + margin["bottom"]) * scale,
        )
        if box.width() <= 4 or box.height() <= 4:
            return
        text = render_variables(layer["text"], self.examples)
        horizontal, vertical = _ALIGN.get(layer["position"], ("right", "bottom"))

        def document(color):
            doc = QTextDocument()
            doc.setDocumentMargin(0)
            option = QTextOption()
            option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            doc.setDefaultTextOption(option)
            font = QFont("Segoe UI")
            font.setPixelSize(max(1, int(layer["size"] * scale)))
            doc.setDefaultFont(font)
            doc.setTextWidth(box.width())
            doc.setHtml(f'<div align="{horizontal}">'
                        f'{markup_to_html(text, layer["size"], scale, color)}</div>')
            return doc

        main = document(layer["color"])
        content_height = min(main.size().height(), box.height())
        if vertical == "top":
            top = box.top()
        elif vertical == "middle":
            top = box.center().y() - content_height / 2
        else:
            top = box.bottom() - content_height

        shadow = layer["shadow"]
        painter.save()
        painter.setClipRect(box, Qt.IntersectClip)
        if shadow["enabled"]:
            shadow_color = QColor(shadow["color"])
            shadow_color.setAlpha(shadow["opacity"])
            painter.save()
            painter.translate(box.left() + shadow["offset_x"] * scale,
                              top + shadow["offset_y"] * scale)
            document(
                f"rgba({shadow_color.red()},{shadow_color.green()},"
                f"{shadow_color.blue()},{shadow_color.alpha()})"
            ).drawContents(painter)
            painter.restore()
        painter.translate(box.left(), top)
        main.drawContents(painter)
        painter.restore()

        if selected:
            painter.save()
            pen = QPen(self.accent, 1.5, Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(
                QRectF(box.left(), top, box.width(), content_height).adjusted(-4, -4, 4, 4),
                6, 6)
            painter.restore()
