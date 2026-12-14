"""SVG icons for the OpenSCR editor.

Icons are drawn as 24x24 stroke outlines and tinted at render time, so the
same artwork follows the light/dark theme and the checked/unchecked state of
navigation buttons.
"""

from PySide2.QtCore import QByteArray, QRectF, Qt
from PySide2.QtGui import QIcon, QPainter, QPixmap
from PySide2.QtSvg import QSvgRenderer


_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
    'fill="none" stroke="{color}" stroke-width="{stroke}" '
    'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)

ICONS = {
    "images": (
        '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
        '<circle cx="8.5" cy="9.5" r="1.6"/>'
        '<path d="M21 15.5l-4.6-4.6L6 20"/>'
    ),
    "effects": (
        '<path d="M10 3.5l1.7 4.3 4.3 1.7-4.3 1.7L10 15.5l-1.7-4.3L4 9.5'
        'l4.3-1.7z"/>'
        '<path d="M18 13.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9z"/>'
        '<path d="M18.5 3v3M17 4.5h3"/>'
    ),
    "text": (
        '<path d="M5 7V5h14v2"/>'
        '<path d="M12 5v14"/>'
        '<path d="M9 19h6"/>'
    ),
    "layers": (
        '<path d="M12 3.5l8.5 4.5-8.5 4.5-8.5-4.5z"/>'
        '<path d="M3.5 12.2l8.5 4.5 8.5-4.5"/>'
        '<path d="M3.5 16.4l8.5 4.5 8.5-4.5"/>'
    ),
    "play": '<path d="M8 5.5v13l10-6.5z" fill="{color}"/>',
    "build": (
        '<path d="M12 4v11"/>'
        '<path d="M7.5 10.5L12 15l4.5-4.5"/>'
        '<path d="M5 19.5h14"/>'
    ),
    "general": (
        '<path d="M4 6.5h9M17 6.5h3M4 12h3M11 12h9M4 17.5h11M19 17.5h1"/>'
        '<circle cx="15" cy="6.5" r="2"/>'
        '<circle cx="9" cy="12" r="2"/>'
        '<circle cx="17" cy="17.5" r="2"/>'
    ),
    "expand": (
        '<path d="M14 4h6v6M10 20H4v-6"/>'
        '<path d="M20 4l-6.5 6.5M4 20l6.5-6.5"/>'
    ),
    "video": (
        '<rect x="3" y="5" width="18" height="14" rx="2.5"/>'
        '<path d="M10 9.2v5.6l4.6-2.8z" fill="{color}"/>'
    ),
    "web": (
        '<circle cx="12" cy="12" r="8.5"/>'
        '<path d="M3.5 12h17"/>'
        '<path d="M12 3.5c2.4 2.4 3.5 5.3 3.5 8.5s-1.1 6.1-3.5 8.5'
        'c-2.4-2.4-3.5-5.3-3.5-8.5s1.1-6.1 3.5-8.5z"/>'
    ),
    "add": '<path d="M12 5v14M5 12h14"/>',
    "remove": (
        '<path d="M4 7h16"/>'
        '<path d="M10 11v6M14 11v6"/>'
        '<path d="M6 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h7a1.5 1.5 0 0 0 1.5-1.5'
        'L18 7"/>'
        '<path d="M9 7V4.5h6V7"/>'
    ),
    "duplicate": (
        '<rect x="9" y="9" width="11" height="11" rx="2"/>'
        '<path d="M5 15V6a1 1 0 0 1 1-1h9"/>'
    ),
    "up": '<path d="M12 19V5M6.5 10.5L12 5l5.5 5.5"/>',
    "down": '<path d="M12 5v14M6.5 13.5L12 19l5.5-5.5"/>',
    "clear": '<path d="M6 6l12 12M18 6L6 18"/>',
    "select_all": (
        '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/>'
        '<path d="M8 12.5l2.7 2.7L16 9.5"/>'
    ),
    "select_none": '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/>',
}


def render_svg(name, color, size=20, ratio=1.0, stroke=2.0):
    body = ICONS[name].replace("{color}", color)
    svg = _SVG_TEMPLATE.format(color=color, stroke=stroke, body=body)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixels = max(1, int(round(size * ratio)))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, pixels, pixels))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def svg_icon(name, color, checked_color=None, disabled_color=None,
             size=20, ratio=1.0):
    """Build a QIcon; checked_color is used for the On state of checkable
    buttons (navigation tabs)."""
    icon = QIcon()
    icon.addPixmap(render_svg(name, color, size, ratio), QIcon.Normal, QIcon.Off)
    if checked_color:
        icon.addPixmap(
            render_svg(name, checked_color, size, ratio), QIcon.Normal, QIcon.On
        )
    if disabled_color:
        disabled = render_svg(name, disabled_color, size, ratio)
        icon.addPixmap(disabled, QIcon.Disabled, QIcon.Off)
        icon.addPixmap(disabled, QIcon.Disabled, QIcon.On)
    return icon
