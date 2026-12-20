"""Small self-contained widgets and dialogs.

Each class here needs Qt only. It can be imported and tested without the main
window.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from PyQt6.QtCore import (QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon,
                         QKeySequence, QPainter, QPalette, QPen, QPixmap,
                         QPolygonF)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                             QComboBox, QDialog, QFileDialog, QFrame,
                             QHBoxLayout, QKeySequenceEdit, QLabel, QLayout,
                             QLineEdit, QMessageBox, QPushButton, QStyle,
                             QStyledItemDelegate, QStyleOptionViewItem,
                             QTextBrowser, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)


class FlowLayout(QLayout):
    """Lay widgets out left to right, and wrap when a row is full.

    A widget moves to the next row only when the row has no room for it. A
    wide panel keeps every widget in one row; a narrow panel uses more rows.
    """

    def __init__(self, parent=None, h_spacing=4, v_spacing=4):
        super().__init__(parent)
        self._items = []
        self._h_spacing = int(h_spacing)
        self._v_spacing = int(v_spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRectF(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(QRectF(rect), False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return QSize(size.width() + margins.left() + margins.right(),
                     size.height() + margins.top() + margins.bottom())

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        x = area.x()
        y = area.y()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            width, height = hint.width(), hint.height()
            if x > area.x() and x + width > area.right() + 0.5:
                x = area.x()
                y += line_height + self._v_spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(int(x), int(y), int(width),
                                       int(height)))
            x += width + self._h_spacing
            line_height = max(line_height, height)
        return int(y + line_height - rect.y() + margins.bottom())


class WheelGuard(QObject):
    """Stop the mouse wheel from changing a control. The wheel scrolls the panel."""

    def __init__(self, scroll: Optional[QWidget],
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.scroll = scroll

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            bar = None if self.scroll is None else self.scroll.verticalScrollBar()
            if bar is not None:
                bar.setValue(bar.value() - event.angleDelta().y())
            return True
        return False


def start_icon(kind: str, side: int = 44) -> QPixmap:
    """A small flat drawing for a start tile, in the FreeCAD mood."""
    pix = QPixmap(side, side)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(side / 44.0, side / 44.0)

    def cube(x, y, size, top, front, flank):
        half = size * 0.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(top))
        painter.drawPolygon(QPolygonF([
            QPointF(x, y + half * 0.5), QPointF(x + half, y),
            QPointF(x + size, y + half * 0.5),
            QPointF(x + half, y + size * 0.5)]))
        painter.setBrush(QColor(front))
        painter.drawPolygon(QPolygonF([
            QPointF(x, y + half * 0.5), QPointF(x + half, y + size * 0.5),
            QPointF(x + half, y + size * 1.4), QPointF(x, y + size * 0.9)]))
        painter.setBrush(QColor(flank))
        painter.drawPolygon(QPolygonF([
            QPointF(x + size, y + half * 0.5), QPointF(x + half, y + size * 0.5),
            QPointF(x + half, y + size * 1.4),
            QPointF(x + size, y + size * 0.9)]))

    def page(x, y, w, h, fill="#e6e6e6"):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRect(QRectF(x, y, w, h))
        painter.setBrush(QColor("#d98b45"))
        painter.drawPolygon(QPolygonF([
            QPointF(x + w - 10, y), QPointF(x + w, y + 10),
            QPointF(x + w - 10, y + 10)]))

    if kind == "body":
        cube(5, 9, 30, "#8ab6e0", "#4c86bd", "#2f6493")
    elif kind == "assembly":
        cube(3, 5, 22, "#8ec9a6", "#57a577", "#3a7d57")
        cube(17, 19, 22, "#f0d27c", "#cfaa3f", "#9c7c24")
    elif kind == "draft":
        page(7, 5, 30, 34)
        painter.setPen(QPen(QColor("#c9871c"), 2.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF([QPointF(12, 32), QPointF(12, 15),
                                        QPointF(31, 15)]))
    elif kind == "bim":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#8d8d8d"))
        painter.drawRect(QRectF(8, 13, 28, 26))
        painter.setBrush(QColor("#d9d9d9"))
        for row in range(3):
            for col in range(4):
                painter.drawRect(QRectF(11 + col * 6, 16 + row * 7, 4, 4))
    elif kind == "open":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#dfb14c"))
        painter.drawRect(QRectF(6, 14, 32, 20))
        painter.setBrush(QColor("#f0cf77"))
        painter.drawPolygon(QPolygonF([QPointF(6, 14), QPointF(17, 14),
                                       QPointF(20, 9), QPointF(6, 9)]))
    else:
        page(9, 5, 26, 34)
        painter.setPen(QPen(QColor("#a9a9a9"), 1.5))
        for row in range(5):
            painter.drawLine(QPointF(13, 18 + row * 4), QPointF(31, 18 + row * 4))
    painter.end()
    return pix


class StartTile(QFrame):
    """One clickable tile in the New File row."""

    clicked = pyqtSignal(str, object)

    def __init__(self, key: str, title: str, subtitle: str, icon: str,
                 payload: Any = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.key = key
        self.payload = payload
        self.setObjectName("startTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QFrame#startTile { background: #3a3a3a; border: 1px solid #4d4d4d;"
            " border-radius: 3px; }"
            "QFrame#startTile:hover { background: #464646;"
            " border-color: #7a7a7a; }")
        self.setMinimumWidth(150)
        self.setMaximumWidth(400)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(9)
        badge = QLabel()
        badge.setPixmap(start_icon(icon))
        badge.setFixedSize(44, 44)
        badge.setStyleSheet("border: none; background: transparent;")
        row.addWidget(badge)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = QLabel(title)
        name.setStyleSheet("color: #f0f0f0; font-weight: 600; border: none;"
                           " background: transparent;")
        note = QLabel(subtitle)
        note.setStyleSheet("color: #b4b4b4; font-size: 11px; border: none;"
                           " background: transparent;")
        note.setWordWrap(True)
        words.addWidget(name)
        words.addWidget(note)
        row.addLayout(words)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key, self.payload)
        super().mouseReleaseEvent(event)


class StartCard(QFrame):
    """A picture card for a recent file or an example."""

    clicked = pyqtSignal(str, object)

    def __init__(self, key: str, title: str, subtitle: str, pixmap: QPixmap,
                 payload: Any = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.key = key
        self.payload = payload
        self.setObjectName("startCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QFrame#startCard { background: #3a3a3a; border: 1px solid #4d4d4d;"
            " border-radius: 3px; }"
            "QFrame#startCard:hover { background: #464646;"
            " border-color: #7a7a7a; }")
        self.setFixedWidth(134)
        column = QVBoxLayout(self)
        column.setContentsMargins(8, 8, 8, 6)
        column.setSpacing(3)
        picture = QLabel()
        picture.setPixmap(pixmap)
        picture.setFixedSize(pixmap.width(), pixmap.height())
        picture.setStyleSheet("border: 1px solid #6f6f6f; background: #f4f4f4;")
        column.addWidget(picture, alignment=Qt.AlignmentFlag.AlignHCenter)
        name = QLabel(title)
        name.setStyleSheet("color: #e8e8e8; font-size: 11px; border: none;"
                           " background: transparent;")
        name.setWordWrap(False)
        name.setToolTip(title)
        size = QLabel(subtitle)
        size.setStyleSheet("color: #a8a8a8; font-size: 10px; border: none;"
                           " background: transparent;")
        column.addWidget(name)
        column.addWidget(size)
        column.addStretch()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key, self.payload)
        super().mouseReleaseEvent(event)


FREECAD_PANEL_BG = "#232629"


FREECAD_PANEL_TEXT = "#dcdcdc"


FREECAD_PANEL_DIM = "#7a7f84"


FREECAD_PANEL_SELECT = "#a047ff"


FREECAD_PANEL_SELECT_ALPHA = 53


FREECAD_SECTION_BG = "#1b1e20"


FREECAD_PROP_NAME = "#b9bdc1"


FREECAD_PROP_VALUE = "#e9eaeb"


FREECAD_GRID_LINE = "#2f3436"


FREECAD_TREE_STYLE = (
    "QTreeWidget { background: %(bg)s; color: %(text)s; border: none;"
    " outline: 0px; }"
    "QTreeWidget::branch { background: transparent; }"
    "QTreeWidget::item { height: 20px; }"
    % {"bg": FREECAD_PANEL_BG, "text": FREECAD_PANEL_TEXT})


FREECAD_TABLE_STYLE = (
    "QTableWidget { background: %(bg)s; color: %(text)s; border: none;"
    " gridline-color: %(line)s; }"
    "QHeaderView::section { background: #2b2e31; color: %(text)s;"
    " border: none; border-right: 1px solid %(line)s;"
    " border-bottom: 1px solid %(line)s; padding: 2px 4px; }"
    % {"bg": FREECAD_PANEL_BG, "text": FREECAD_PANEL_TEXT,
       "line": FREECAD_GRID_LINE})


class FreeCadTreeDelegate(QStyledItemDelegate):
    """Draw a tree row the way FreeCAD's Model tree draws it."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        painter.save()
        painter.setClipRect(opt.rect)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        hovered = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        left = opt.rect.left() + 2
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        has_icon = isinstance(icon, QIcon) and not icon.isNull()
        if has_icon:
            left += 19
        font = QFont(opt.font)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        width = max(0, opt.rect.right() - left - 4)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width)
        if selected or hovered:
            # FreeCAD marks the name with a soft block, not the whole row.
            shade = QColor(FREECAD_PANEL_SELECT)
            shade.setAlpha(FREECAD_PANEL_SELECT_ALPHA if selected else 26)
            block = QRect(left - 3, opt.rect.top() + 1,
                          min(opt.rect.width(),
                              metrics.horizontalAdvance(text) + 10),
                          opt.rect.height() - 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawRoundedRect(block, 3, 3)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        if has_icon:
            icon.paint(painter, QRect(opt.rect.left() + 2, opt.rect.top() + 2,
                                      16, 16))
        colour = QColor(FREECAD_PANEL_TEXT)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if isinstance(brush, QBrush) and brush.color().isValid():
            colour = brush.color()
        if not (opt.state & QStyle.StateFlag.State_Enabled):
            colour = QColor(FREECAD_PANEL_DIM)
        painter.setPen(colour)
        if width > 8:
            painter.drawText(QRect(left, opt.rect.top(), width,
                                   opt.rect.height()),
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(20, size.height()))


class FreeCadPropertyDelegate(QStyledItemDelegate):
    """Draw the property table the way FreeCAD's property view draws it."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        section = index.data(Qt.ItemDataRole.UserRole) == "section"
        selected = bool(opt.state & QStyle.StateFlag.State_Selected) and not section
        painter.save()
        painter.setClipRect(opt.rect)
        if section:
            painter.fillRect(opt.rect, QColor(FREECAD_SECTION_BG))
        elif selected:
            painter.fillRect(opt.rect, QColor(FREECAD_PANEL_SELECT))
        else:
            painter.fillRect(opt.rect, QColor(FREECAD_PANEL_BG))
        font = QFont(opt.font)
        font.setBold(section)
        painter.setFont(font)
        if section:
            colour = QColor("#e8e8e8")
        elif selected and index.column() == 0:
            colour = QColor("#ffffff")
        elif index.column() == 0:
            colour = QColor(FREECAD_PROP_NAME)
        else:
            colour = QColor(FREECAD_PROP_VALUE)
        if not (opt.state & QStyle.StateFlag.State_Enabled) and not section:
            colour = QColor(FREECAD_PANEL_DIM)
        painter.setPen(colour)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        inner = opt.rect.adjusted(4, 0, -4, 0)
        if inner.width() > 8:
            metrics = QFontMetrics(font)
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                      inner.width())
            painter.drawText(inner,
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, text)
        # FreeCAD draws a line at the right and under every cell.
        painter.setPen(QPen(QColor(FREECAD_GRID_LINE)))
        if index.column() == 1 or not section:
            painter.drawLine(opt.rect.right(), opt.rect.top(),
                             opt.rect.right(), opt.rect.bottom())
        painter.drawLine(opt.rect.left(), opt.rect.bottom(),
                         opt.rect.right(), opt.rect.bottom())
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(20, size.height() + 5))


HELP_SECTIONS = [
    ("Start here",
     "Open a picture, then find your way around the window.",
     [
         ("Ctrl+O", "Open an image. Camera RAW files work too."),
         ("Ctrl+N", "New blank canvas. Pick a size or a preset."),
         ("Ctrl+Shift+O", "Import an image as a new layer on top of the stack."),
         ("Each tab", "Each tab has its own keys, listed under Image tab keys, "
                        "Sound tab keys, Video tab keys and 3D tab keys. Open, save, "
                        "export, record, play, fit, undo and full screen keep the "
                        "same key where the tab has that job. Workstation &gt; "
                        "Keyboard Shortcuts... changes a key and resets the "
                        "defaults."),
         ("File &gt; Open Recent", "The last 8 files you opened."),
         ("Tab", "Hide or show both side panels, for more room to paint."),
         ("Ctrl+0", "Fit the whole picture on the screen."),
         ("Status bar", "Shows the last action, and a hint for the active tool."),
     ]),

    ("Tools (28)",
     "A letter key picks the tool. Smudge, Blur, Sharpen and Sponge have no "
     "letter key; pick them in the Tools menu.",
     [
         ("V", "<b>Move</b> &mdash; Drag to shift the active layer, or the selected part of it."),
         ("M", "<b>Marquee</b> &mdash; Drag a rectangular selection. Click once to clear it."),
         ("Shift+M", "<b>Ellipse</b> &mdash; Drag an elliptical selection."),
         ("L", "<b>Lasso</b> &mdash; Drag freehand to select a shape."),
         ("W", "<b>Magic Wand</b> &mdash; Click to select an area of a similar color."),
         ("P", "<b>Pen</b> &mdash; Click for a corner, drag for a curve. Click the first point to close."),
         ("Shift+P", "<b>Freeform Pen</b> &mdash; Drag a freehand path. Its points stay editable."),
         ("A", "<b>Path Select</b> &mdash; Move the points and handles of a path."),
         ("C", "<b>Crop</b> &mdash; Drag a box, then press Enter or click Apply Crop."),
         ("B", "<b>Brush</b> &mdash; Paint on the active layer, or on its mask."),
         ("E", "<b>Eraser</b> &mdash; Erase pixels to clear."),
         ("Shift+E", "<b>Magic Eraser</b> &mdash; Click to erase an area of a similar color."),
         ("S", "<b>Clone</b> &mdash; Alt+Click to sample, then drag to copy that area."),
         ("J", "<b>Heal</b> &mdash; Alt+Click a clean area, then paint over the flaw."),
         ("Tools menu", "<b>Smudge</b> &mdash; Drag to pull pixels along."),
         ("Tools menu", "<b>Blur</b> &mdash; Drag to soften pixels."),
         ("Tools menu", "<b>Sharpen</b> &mdash; Drag to sharpen pixels."),
         ("O", "<b>Dodge</b> &mdash; Lighten the area you paint."),
         ("Shift+O", "<b>Burn</b> &mdash; Darken the area you paint."),
         ("Tools menu", "<b>Sponge</b> &mdash; Drag to boost or lower the color saturation."),
         ("T", "<b>Text</b> &mdash; Click the picture to add a text layer."),
         ("I", "<b>Eyedropper</b> &mdash; Click to pick a color as the foreground."),
         ("G", "<b>Bucket</b> &mdash; Click to flood fill an area of a similar color."),
         ("Shift+G", "<b>Gradient</b> &mdash; Drag to fill from the foreground to the background color."),
         ("N", "<b>Line</b> &mdash; Drag to draw a straight line."),
         ("U", "<b>Rect</b> &mdash; Drag to draw a filled rectangle."),
         ("Z", "<b>Zoom</b> &mdash; Click to zoom in. Alt+Click zooms out."),
         ("H", "<b>Hand</b> &mdash; Drag to move the view. Space+drag does the same."),
     ]),

    ("Brush and paint",
     "The brush panel sets how the paint looks and mixes.",
     [
         ("Presets", "Pencil, Hard Round, Airbrush, Marker, Calligraphy, Spray, "
                     "Chalk, Watercolor, Soft Light and Eraser."),
         ("Mode", "How the paint mixes with the layer: Normal, Multiply, Screen, "
                  "Soft Light, Erase and more."),
         ("Size", "The width of the tip, in pixels."),
         ("Hardness", "A hard tip has a crisp edge. A soft tip fades out."),
         ("Opacity", "The strength of one stroke."),
         ("Spacing", "The gap between dabs. A small gap makes a smooth line."),
         ("Scatter", "Spreads the dabs away from the stroke line."),
         ("Roundness", "Makes an oval tip instead of a round one."),
         ("Angle", "Turns that oval tip."),
         ("Taper", "Fades the tip in at the start of a stroke."),
         ("Use pen pressure", "Lets a drawing tablet change the size. A mouse has no pressure."),
         ("Dual tip", "Adds a second, smaller tip beside the main tip."),
         ("Save Preset", "Keeps all of these settings under your own name."),
         ("[ and ]", "Brush size down and up by 5 pixels."),
         ("Alt+Click", "Picks a color as the foreground. Works with most tools."),
         ("Right-click", "A menu that follows the active tool."),
     ]),

    ("Pen and paths",
     "A pen path stays editable. You can fill it, stroke it, or turn it into a selection.",
     [
         ("Click", "Adds a corner point."),
         ("Drag", "Makes a smooth curve. The handles set the shape."),
         ("Click the first point", "Closes the path."),
         ("Click a path line", "Adds a point there."),
         ("Double-click a point", "Switches it between a corner and a smooth curve."),
         ("A", "Path Select moves points and handles. Delete removes the selected point."),
         ("Pen Mode: Path", "Keeps the path open for more edits."),
         ("Pen Mode: Shape", "Fills the path with the foreground color."),
         ("Pen Mode: Selection", "Turns the path into a selection."),
         ("Fill Path / Stroke Path", "Use the tool buttons at any time."),
         ("Make Selection", "Turns the finished path into a selection."),
         ("Enter", "Finishes the path you are drawing."),
         ("Esc", "Cancels the path you are drawing. Finished paths stay."),
         ("Ctrl+Z", "Undoes a path edit, step by step."),
     ]),

    ("Selections",
     "A selection limits what an edit can change. Filters and fills apply only inside it.",
     [
         ("Ctrl+A", "Select the whole layer."),
         ("Ctrl+D", "Deselect."),
         ("Ctrl+Shift+I", "Invert the selection."),
         ("Feather", "Softens the edge of the selection."),
         ("Grow", "Makes the selection 4 pixels bigger."),
         ("Select Subject", "Finds the subject and selects it. An AI-style cutout."),
         ("Magic Cutout", "Removes the background behind the subject."),
         ("Ctrl+C", "Copies the selection, or the whole layer when nothing is selected."),
         ("Ctrl+V", "Pastes the copy as a new layer, in the same place."),
         ("Ctrl+X", "Cuts the selection to a new layer above the active layer."),
         ("Marquee click", "A click with the marquee or ellipse clears the selection."),
         ("Alt+Backspace", "Fills the selection with the foreground color."),
         ("Stroke Selection", "Draws a line around the selection."),
         ("Content-Aware Fill", "Fills the selection with the colors around it."),
     ]),

    ("Layers, masks and styles",
     "A picture is a stack of layers. The top layer covers the ones below it.",
     [
         ("Ctrl+Shift+N", "New empty layer."),
         ("Ctrl+J", "Duplicate the active layer."),
         ("Ctrl+E", "Merge the active layer down into the one below."),
         ("Ctrl+] / Ctrl+[", "Move the layer up or down one place."),
         ("Blend mode", "26 modes, such as Multiply, Screen, Overlay and Soft Light."),
         ("Opacity", "How much of the layer below shows through."),
         ("Add Mask", "Adds a mask from the selection, so the layer shows only inside it."),
         ("Apply Mask", "Keeps the mask result, and drops the mask."),
         ("Remove Mask", "Drops the mask and shows the whole layer again."),
         ("Layer Style", "Adds a drop shadow, an outer glow or a stroke. The layer list shows fx."),
         ("+ Group", "Makes a group. Group blend and opacity act on every layer in the group."),
         ("Clip to layer below", "Keeps the layer inside the shape of the layer below."),
         ("Toggle Layer Lock", "Stops edits on that layer."),
         ("Flatten Image", "Merges all layers into one."),
     ]),

    ("Tone, color and detail",
     "The tabs on the right panel change the active layer. The sliders do not "
     "destroy pixels; you can set them back to zero.",
     [
         ("Tone tab", "Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Gamma, Clarity."),
         ("Color tab", "Temperature, Tint, Hue Shift, Saturation, Vibrance, Lightness, Dehaze."),
         ("Effects tab", "Sharpness, Noise Reduction, Micro De-Blur, Vignette, Film Grain, Posterize."),
         ("Labs tab", "3D Relight with a light X and Y, and Style DNA from a reference picture."),
         ("Check boxes", "Monochrome / B&amp;W, Invert Negative and Sepia Tone."),
         ("Ctrl+Shift+L", "Auto Tone. Auto Contrast and Auto Color are in the same menu."),
         ("Ctrl+U", "Hue / Saturation."),
         ("Ctrl+B", "Color Balance."),
         ("Ctrl+L", "Levels."),
         ("Ctrl+Shift+U", "Desaturate."),
         ("Ctrl+I", "Invert the colors."),
         ("Image menu", "Brightness / Contrast, Posterize, Threshold and Sepia."),
     ]),

    ("Filters",
     "A filter changes the pixels of the active layer. Inside a selection, it changes only that part.",
     [
         ("Blur", "Gaussian Blur, Box Blur, Motion Blur and Radial / Zoom Blur."),
         ("Sharpen", "Unsharp Mask, Sharpen, High Pass and Edge Enhance."),
         ("Noise", "Add Noise, Median, Reduce Noise and Film Grain."),
         ("Distort", "Ripple, Twirl and Pixelate / Mosaic."),
         ("Stylize", "Oil Paint, Cartoon, Pencil Sketch, Emboss, Find Edges and Soft Glow."),
         ("Vignette", "Darkens or lightens the edges of the picture."),
         ("Preview", "Each filter window shows the result as you move the slider."),
     ]),

    ("Text",
     "Text stays as text. You can change the words at any time.",
     [
         ("T", "Click the picture and type. The text goes on its own layer."),
         ("Layer &gt; Edit Text", "Changes the words, size, color and place of a text layer."),
     ]),

    ("Files, save and export",
     "A project keeps every layer. An export makes one flat picture.",
     [
         ("Ctrl+S", "Saves an .omp project with all layers, masks and styles."),
         ("Ctrl+Alt+O", "Opens an .omp project."),
         ("Ctrl+Shift+E", "Exports a flat picture as PNG, JPEG, WebP and more."),
         ("Ctrl+Shift+S", "Exports all layers as a layered PSD that other editors can open."),
         ("Ctrl+O", "Opens a PSD and keeps its layers, names and blend modes."),
         ("Ctrl+Shift+C", "Image Converter: changes the file type of one or many files."),
         ("Ctrl+Alt+B", "Batch Process: runs one edit on a whole folder."),
         ("Export Maps", "Normal map and height map PNG files for 3D work."),
         ("Autosave", "The editor writes a recovery copy every 2 minutes."),
         ("Ctrl+Q", "Quit. Open tabs ask before they close."),
     ]),

    ("View, zoom and guides",
     "Move the picture without moving the pixels.",
     [
         ("Space+drag", "Moves the view."),
         ("Mouse wheel", "Zooms at the mouse point."),
         ("Ctrl+wheel", "Turns the view."),
         ("Ctrl+0 / Ctrl+1", "Fit on screen, or show at 100 percent."),
         ("Ctrl++ / Ctrl+-", "Zoom in and out."),
         ("Ctrl+, / Ctrl+.", "Turn the view left and right by 15 degrees."),
         ("Ctrl+\\", "Before and after split view."),
         ("Rulers", "The top and left rulers show pixels. Drag from a ruler to add a guide."),
         ("View menu", "Shows or hides the rulers, the guides and the checker for clear pixels, "
                       "clears all guides and opens or leaves fullscreen."),
         ("Tab", "Hides both side panels."),
         ("F11", "Opens or leaves fullscreen."),
     ]),

    ("Convert, video and animation",
     "The Convert menu holds the tools that work on whole files.",
     [
         ("Image Converter", "PNG, JPEG, WebP, TIFF, BMP, GIF, ICO, TGA, PPM or PDF."),
         ("Audio Converter", "MP3, WAV, FLAC, OGG, Opus, M4A, ALAC, AIFF, WMA or AC3. "
                             "It also cuts the file, changes the speed, the level, "
                             "the fades, the tone, the channels and the tags. "
                             "Ctrl+Shift+A."),
         ("Image to 3D Object", "Builds a simple 3D object from the light and dark of the picture."),
         ("Video Style Converter", "Applies a look to a video and writes a new file."),
         ("Add Video...", "Picks a video and puts it on the timeline."),
         ("Video Mode", "Opens a new video tab with a clip timeline. It does not ask for a file first."),
         ("Record...", "Records all screens, one screen or a dragged area, or the webcam, "
                       "with a microphone, a countdown and a stop bar."),
         ("Animation", "Opens an animation, or makes a new one."),
         ("Ctrl+Shift+B", "Remove Background: cuts out the subject, a background color, "
                          "or the selection. The background goes clear."),
     ]),

    ("Automation and the workspace",
     "Repeat an edit, or make the window fit the way you work.",
     [
         ("Ctrl+Alt+A", "Actions: records your edits, then plays them again."),
         ("Check for Updates", "Asks GitHub for a newer version, then downloads and installs it."),
         ("Check at Start", "Turns the update check at start on or off. The app keeps the choice."),
         ("Ctrl+Z / Ctrl+Shift+Z", "Undo and redo. Ctrl+Y also redoes."),
         ("Ctrl+T", "Free Transform on the active layer."),
         ("Arrange Tools", "Sets the tool order, or hides the tools you do not use."),
         ("Put the Tool Panel", "Left, right, bottom, or in a floating window."),
         ("Reset Tool Layout", "Goes back to the default tools."),
         ("New Project Tab", "A second picture in the same window. Copy and paste works between tabs."),
         ("Ctrl+Alt+I / Ctrl+Alt+C", "Image Size and Canvas Size."),
         ("Speed and Memory", "View > Speed and Memory picks Fast, Balanced, Best quality or Maximum for the preview. On first start the app picks a fit for the computer: Maximum on a strong one, Fast on a small one, Balanced otherwise. Fast uses less memory, Maximum uses more. The preview caps and the export memory grow with the computer's CPU cores and memory, so a faster PC gets larger previews and more export workers. Image maths gets every CPU core and export frames use memory for more workers. The optional ONNX Runtime package lets a graphics card do the tone, colour and detail steps: it reaches AMD, Intel and NVIDIA cards on Windows 10 and 11. Install it with: pip install onnxruntime-directml. PyTorch is a second card path for NVIDIA and Apple cards."),
        ("Encoding and Rendering", "View > Encoding and Rendering shows what makes the video files and what does the picture work on this computer, and lets you change both. A new install asks every graphics card encoder once, with a very short test file, and keeps the answer. Automatic picks the best card that answered: NVIDIA first, then AMD, then Intel, then Apple. When no card answers, the CPU makes the files. Test Again asks the cards again, for example after a driver update. The picture work choice is the graphics card when it is faster, the graphics card for every picture, or the CPU only. The box named Turn off hardware acceleration sends both the video files and the picture work to the CPU at once, and greys the two choices. Tick it when a graphics card driver causes a fault. The app keeps your choices."),
         ("Mode menu", "Animation, Video Mode and the 3D Object Editor live in the Mode menu."),
         ("3D Object Editor", "Mode menu. A new tab for 3D shapes, holes and STL or OBJ export."),
         ("3D Assemblies", "Ctrl+click the shapes in OBJECTS, press Group and type a name. The group row moves every shape with X, Y and Z. Show Group hides or shows the body. Groups save in the project."),
         ("Open a 3D File", "File > Open 3D Object opens an STL or OBJ in the 3D editor. An STL or OBJ picked in Open Image opens there too."),
         ("Export OBJ", "The 3D editor has Export OBJ below Export STL. Holes are cut in both files."),
         ("Sketch Constraints", "Sketch edges stay horizontal and vertical. Square keeps the sides equal. A polygon keeps equal sides and equal angles. Width, Height and Extrude are the dimension numbers."),
         ("Move and Resize in 3D", "Drag a shape with the left mouse button to move it. Drag the green square at the corner to make it bigger or smaller. Pick the axis in Resize to change one size only. A whole group moves, turns and resizes together."),
         ("Combine Shapes in 3D", "Pick a solid shape and a shape marked A Hole, then press Combine. The hole cuts the solid, and the new shape replaces both. The new shape is a mesh of small steps. Undo brings the old shapes back."),
         ("Turn a 3D Group", "Pick the group row, then set RX, RY or RZ. The body turns around its middle, every shape keeps its place in the body, and the base stays on its height."),
         ("Keep the Base on the Plane", "Turning a body or resizing a shape on Z keeps the lowest point at the height it had, so nothing sinks under the work plane."),
         ("3D Position Z", "Z is the height of the bottom of the shape above the work plane. Z = 0 stands the shape on the plane. X = 0 and Y = 0 are the middle of the plane."),
     ]),

    ("Sound tab keys",
     "These keys work on a sound tab. Open, save, export, fit, undo and full "
     "screen keep the same keys as on the other tabs.",
     [
         ("Ctrl+N", "New empty track."),
         ("Ctrl+O", "Open a sound file."),
         ("Ctrl+R", "Record from the microphone."),
         ("Ctrl+Shift+O", "Add tracks from sound files."),
         ("Ctrl+Shift+S", "Save the sound as a file."),
         ("Ctrl+Shift+E", "Export the selection."),
         ("Ctrl+Shift+M", "Export stems: one file for each track."),
         ("Ctrl+Alt+M", "Open Music Studio."),
         ("Ctrl+Alt+P", "Publish for a podcast or audiobook."),
         ("Space / Shift+Space", "Play or pause, or stop."),
         ("Ctrl+A / Ctrl+D", "Select all, or clear the selection."),
         ("Ctrl+T", "Trim to the selection."),
         ("Ctrl+L", "Silence the selection."),
         ("Ctrl+Shift+R", "Reverse the selection."),
         ("Ctrl+Alt+N", "Normalize the level."),
         ("Ctrl+Shift+I", "Invert the phase."),
         ("Ctrl+0 / Ctrl++ / Ctrl+-", "Fit the sound, zoom in and zoom out."),
         ("Ctrl+Z / Ctrl+Shift+Z", "Undo and redo. Ctrl+Y also redoes."),
         ("F11", "Full screen."),
     ]),

    ("Video tab keys",
     "These keys work on a video tab. Open, save, export and full screen use "
     "the same keys as on the other tabs.",
     [
         ("Ctrl+N", "New video project."),
         ("Ctrl+O", "Open a video project."),
         ("Ctrl+S", "Save the video project."),
         ("Ctrl+Shift+S", "Save Video As."),
         ("Ctrl+Alt+S", "Save As in any format."),
         ("Ctrl+Shift+E", "Export the video."),
         ("Ctrl+K", "Split the selected clip at the playhead."),
         ("Delete", "Delete the selected clip."),
         ("Space / Shift+Space", "Play or pause, or stop."),
         ("Ctrl+R", "Record the screen or the webcam."),
         ("Ctrl+Alt+V", "Add a video."),
         ("Ctrl+I", "Add a picture."),
         ("Ctrl+M", "Add music."),
         ("Ctrl+T", "Add text or a caption."),
         ("Ctrl+Shift+T", "Auto transcribe with Whisper."),
         ("Ctrl+Shift+O", "Import captions (SRT)."),
         ("Ctrl+Shift+C", "Export captions (SRT)."),
         ("Ctrl+Shift+N", "Add an audio row."),
         ("Ctrl+Shift+P", "Add a PIP row."),
         ("Ctrl+Alt+P", "Publish the video."),
         ("F11", "Full screen."),
     ]),

    ("3D tab keys",
     "These keys work on a 3D tab. Open, save, export, fit, undo and full "
     "screen use the same keys as on the other tabs. The number keys follow "
     "FreeCAD.",
     [
         ("Ctrl+N", "New 3D object."),
         ("Ctrl+O", "Open a 3D object."),
         ("Ctrl+Shift+O", "Import an STL or OBJ file."),
         ("Ctrl+Shift+E", "Export STL."),
         ("Ctrl+Shift+S", "Export OBJ."),
         ("Ctrl+0", "Fit all."),
         ("0 / 1 / 2 / 3", "Isometric, front, top and right views."),
         ("S / L", "Create a sketch, then draw a line."),
         ("Delete", "Delete the selected sketch constraint."),
         ("B", "Create a body."),
         ("A / Shift+A", "Add an additive box or cylinder."),
         ("P / Shift+P", "Pad or pocket the sketch."),
         ("Shift+B", "Boolean: combine the shapes."),
         ("E", "Build the exact solid with FreeCAD."),
         ("F", "Open the model in FreeCAD."),
         ("G", "Check the geometry."),
         ("T", "Open the Texture Painter."),
         ("Ctrl+P", "Print Prep (slicer)."),
         ("W", "Open World Builder."),
         ("Ctrl+Z / Ctrl+Y", "Undo and redo. Ctrl+Shift+Z also redoes."),
         ("F11", "Full screen."),
     ]),

    ("Change the keys",
     "Change any key, save it and put the defaults back.",
     [
         ("Workstation &gt; Keyboard Shortcuts...",
          "Opens the key editor. Pick a tab, pick a command, press the new keys "
          "in the box and choose Apply Key."),
         ("Ctrl+Alt+K", "Opens the Keyboard Shortcuts window from any tab."),
         ("Apply Key", "Sets the key for the chosen command. Clear Key gives "
                       "the command no key."),
         ("Swap Keys or Replace", "When another command on the tab uses the "
                                  "key, the editor offers to swap the two keys "
                                  "or clear the other command."),
         ("Reset This Key / Reset Tab / Reset All", "Puts one key, one tab or "
                                                    "every key back to the default."),
         ("Apply", "Saves your keys in shortcuts.json in the OmniPixel config "
                   "folder. They load at the next start."),
         ("Export... / Import...", "Writes your keys to a file, or reads a file "
                                   "made on another computer."),
         ("Search Tools, Shortcuts & Tool Guide", "Both windows show the keys "
                                                  "in use now, after a change."),
     ]),
]


class ToolSearchDialog(QDialog):
    """Search every menu command and every toolbar or panel button.

    A result stores its QAction or button. Opening the result closes this
    window first, then runs the command, so a command can open its own dialog.
    """

    def __init__(self, app_ref: Any) -> None:
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Search Tools and Functions")
        self.setModal(True)
        self.resize(820, 570)
        self.setMinimumSize(640, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        title = QLabel("Search Tools and Functions")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)

        hint = QLabel("Every menu command, toolbar button and panel button is here. "
                      "Type a name, a menu or a key. The Key column shows the keys "
                      "in use now.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(hint)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a tool or function...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill)
        self.search.returnPressed.connect(self._open_first)
        layout.addWidget(self.search)

        self.results = QTreeWidget()
        self.results.setHeaderLabels(["Tool", "Where", "Key"])
        self.results.setRootIsDecorated(False)
        self.results.setAlternatingRowColors(False)
        self.results.setUniformRowHeights(True)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results.setColumnWidth(0, 330)
        self.results.setColumnWidth(1, 330)
        self.results.setColumnWidth(2, 100)
        self.results.setStyleSheet(
            "QTreeWidget { background-color: #1f1f23; color: #f4f4f5;"
            " border: 1px solid #3f3f46; border-radius: 6px; }"
            "QTreeWidget::item { padding: 3px; }"
            "QTreeWidget::item:selected { background-color: #2563eb;"
            " color: #ffffff; }"
            "QHeaderView::section { background-color: #27272a;"
            " color: #d4d4d8; border: 0px; padding: 4px; }")
        self.results.itemActivated.connect(self._open_current)
        layout.addWidget(self.results, 1)

        row = QHBoxLayout()
        self.count = QLabel("")
        self.count.setStyleSheet("color: #a1a1aa;")
        row.addWidget(self.count)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #fca5a5;")
        row.addWidget(self.status)
        row.addStretch()
        self.shortcuts_btn = QPushButton("Keyboard Shortcuts...")
        self.shortcuts_btn.setToolTip("Change, save or reset the keys of every tab")
        self.shortcuts_btn.setAutoDefault(False)
        self.shortcuts_btn.clicked.connect(self._open_shortcuts)
        row.addWidget(self.shortcuts_btn)
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.open_btn.setAutoDefault(False)
        self.open_btn.clicked.connect(lambda: self._open_current())
        row.addWidget(self.open_btn)
        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._entries = app_ref.searchable_commands()
        self._fill()
        self.search.setFocus()

    @staticmethod
    def _rank(entry, query):
        name = entry["name"].lower().replace("...", "").strip()
        wanted = query.replace("...", "").strip()
        kind = {"menu": 0, "toolbar": 1, "button": 2}.get(entry["kind"], 3)
        if wanted:
            if name == wanted:
                place = 0
            elif name.startswith(wanted):
                place = 1
            elif wanted in name:
                place = 2
            else:
                place = 3
        else:
            place = 0
        return (place, kind, name, entry["path"].lower())

    def _is_available(self, entry):
        target = entry.get("action") or entry.get("widget")
        try:
            return target is not None and target.isEnabled()
        except RuntimeError:
            return False

    def _fill(self, *_args):
        query = self.search.text().strip().lower()
        words = query.split()
        self.status.setText("")
        matches = []
        for index, entry in enumerate(self._entries):
            haystack = " ".join((entry["name"], entry["path"],
                                 entry["shortcut"], entry["tip"])).lower()
            if words and not all(word in haystack for word in words):
                continue
            matches.append((self._rank(entry, query), entry, index))
        matches.sort(key=lambda row: row[0])

        self.results.clear()
        for _rank_value, entry, index in matches:
            where = entry["path"]
            if not self._is_available(entry):
                where += " (not available now)"
            item = QTreeWidgetItem([entry["name"], where, entry["shortcut"]])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            lines = [entry["name"], entry["path"]]
            if entry["shortcut"]:
                lines.append(entry["shortcut"])
            if entry["tip"]:
                lines.append(entry["tip"])
            item.setToolTip(0, "\n".join(lines))
            self.results.addTopLevelItem(item)

        shown = self.results.topLevelItemCount()
        if shown:
            self.results.setCurrentItem(self.results.topLevelItem(0))
            if query:
                self.count.setText(f"{shown} of {len(self._entries)} commands match")
            else:
                self.count.setText(f"{shown} commands")
        else:
            self.count.setText(f"No match in {len(self._entries)} commands")
        self.open_btn.setEnabled(bool(shown))

    def _open_first(self):
        item = self.results.currentItem()
        if item is None and self.results.topLevelItemCount():
            item = self.results.topLevelItem(0)
        self._open_current(item)

    def _open_shortcuts(self):
        """Close this search and open the keyboard shortcut editor."""
        app = self.app_ref
        self.accept()
        opener = getattr(app, "open_shortcut_editor", None)
        if callable(opener):
            QTimer.singleShot(0, opener)

    def _open_current(self, item=None, _column=0):
        if item is None:
            item = self.results.currentItem()
        if item is None:
            return
        index = item.data(0, Qt.ItemDataRole.UserRole)
        try:
            entry = self._entries[int(index)]
        except (TypeError, ValueError, IndexError):
            return
        if not self._is_available(entry):
            self.status.setText("This tool is not available on this tab now.")
            return
        action = entry.get("action")
        widget = entry.get("widget")
        self.accept()
        if action is not None:
            QTimer.singleShot(0, action.trigger)
        elif widget is not None:
            QTimer.singleShot(0, widget.click)


class HelpGuideDialog(QDialog):
    """A wide, scrollable guide with a filter box.

    The height follows the free space on the screen, so the window never runs
    past the bottom edge.
    """

    def __init__(self, app_ref: Any) -> None:
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Shortcuts & Tool Guide")
        self.setModal(True)
        self.setMinimumSize(720, 430)
        self._fit_to_screen()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        title = QLabel("Shortcuts & Tool Guide")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)

        sub = QLabel("Every tool, key and feature, grouped by the job you want to do. "
                     "The keys show what is in use now. Type in the box to find one, "
                     "use Change Shortcuts to change a key, or use Search Every Tool "
                     "for every menu and button command.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(sub)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a tool, a key or a feature...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._render)
        layout.addWidget(self.search)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setStyleSheet("QTextBrowser { border: 1px solid #3f3f46; "
                                "border-radius: 6px; padding: 6px; }")
        palette = self.view.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor("#1f1f23"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#f4f4f5"))
        self.view.setPalette(palette)
        self.view.document().setDefaultFont(QFont("Segoe UI", 10))
        layout.addWidget(self.view, 1)

        row = QHBoxLayout()
        self.count = QLabel("")
        self.count.setStyleSheet("color: #a1a1aa;")
        row.addWidget(self.count)
        row.addStretch()
        self.shortcuts_btn = QPushButton("Change Shortcuts...")
        self.shortcuts_btn.setToolTip("Change, save or reset the keys of every tab")
        self.shortcuts_btn.clicked.connect(self._open_shortcuts)
        row.addWidget(self.shortcuts_btn)
        search_btn = QPushButton("Search Every Tool...")
        search_btn.setToolTip("Search every menu and toolbar command")
        search_btn.clicked.connect(self._search_tools)
        row.addWidget(search_btn)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary")
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._render()
        self.search.setFocus()

    def _search_tools(self):
        """Close this guide and open the command search."""
        app = self.app_ref
        self.accept()
        QTimer.singleShot(0, app.open_tool_search)

    def _open_shortcuts(self):
        """Close this guide and open the keyboard shortcut editor."""
        app = self.app_ref
        self.accept()
        opener = getattr(app, "open_shortcut_editor", None)
        if callable(opener):
            QTimer.singleShot(0, opener)

    def _fit_to_screen(self):
        """Pick a size that fits the screen, with room to spare."""
        width, height = 1140, 840
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width = max(720, min(width, area.width() - 70))
            height = max(430, min(height, area.height() - 80))
        self.resize(width, height)

    def _render(self, *_args):
        query = self.search.text().strip().lower()
        parts = [
            "<html><body>",
            "<p style='color:#a1a1aa; margin:0;'>OmniPixel Studio &mdash; 28 tools, "
            "26 blend modes, masks, layer styles, adjustments, filters, pen paths "
            "and PSD export.</p>",
        ]
        shown = 0
        for title, intro, rows in self._sections():
            hits = rows
            if query:
                hits = [r for r in rows
                        if query in r[0].lower() or query in r[1].lower()]
                if not hits and (query in title.lower() or query in intro.lower()):
                    hits = rows
                if not hits:
                    continue
            shown += len(hits)
            parts.append("<h2 style='color:#60a5fa; font-size:13pt; "
                         f"margin:15px 0 2px 0;'>{title}</h2>")
            if intro:
                parts.append(f"<p style='color:#d4d4d8; margin:0 0 6px 0;'>{intro}</p>")
            parts.append("<table width='100%' cellspacing='0' cellpadding='4' border='0'>")
            for keys, text in hits:
                parts.append("<tr><td width='160' valign='top' "
                             "style='color:#fbbf24; font-weight:bold;'>"
                             f"{keys}</td><td valign='top'>{text}</td></tr>")
            parts.append("</table>")
        if shown == 0:
            parts.append("<p style='color:#fca5a5; margin-top:16px;'>No match. "
                         "Try a shorter word, such as brush, mask or zoom.</p>")
            self.count.setText("No match")
        elif query:
            self.count.setText(f"{shown} entries match")
        else:
            self.count.setText(f"{shown} entries")
        parts.append("</body></html>")
        self.view.setHtml("".join(parts))

    DEFAULT_TAB_INTROS = {
        "image": "Keys on an image tab. Open, save, export, fit, undo and full "
                 "screen keep the same keys where the tab has that job.",
        "audio": "Keys on a sound tab. Open, save, export, fit, undo and full "
                 "screen keep the same keys where the tab has that job.",
        "video": "Keys on a video tab. Open, save, export and full screen keep "
                 "the same keys where the tab has that job.",
        "3d": "Keys on a 3D tab. Open, save, export, fit, undo and full screen "
              "keep the same keys where the tab has that job. The number keys "
              "follow FreeCAD.",
    }
    TAB_TITLES = {"image": "Image tab keys", "audio": "Sound tab keys",
                  "video": "Video tab keys", "3d": "3D tab keys"}
    LIVE_TITLES = ("Image tab keys", "Sound tab keys", "Video tab keys",
                   "3D tab keys", "Change the keys")

    def _sections(self):
        """The guide rows, with the keys in use now instead of the defaults."""
        app = self.app_ref
        builder = getattr(app, "shortcut_entries", None)
        entries = []
        if callable(builder):
            try:
                entries = builder()
            except Exception:
                entries = []
        image_keys = {}
        if entries:
            for entry in entries:
                if "image" in entry["kinds"] and entry["default"]:
                    image_keys.setdefault(entry["default"], entry["key"])
        sections = []
        for title, intro, rows in HELP_SECTIONS:
            if title in self.LIVE_TITLES:
                continue
            new_rows = []
            for keys, text in rows:
                new_rows.append((self._swap_key_label(keys, image_keys),
                                 self._swap_key_words(text, image_keys)))
            sections.append((title, intro, new_rows))
        if entries:
            for kind in ("image", "audio", "video", "3d"):
                rows = []
                for entry in entries:
                    if kind not in entry["kinds"]:
                        continue
                    key = entry["key"] or "No key"
                    desc = "<b>%s</b> &mdash; %s" % (entry["name"],
                                                    entry["menu"])
                    if entry.get("changed"):
                        desc += (" <span style='color:#fbbf24;'>(changed; "
                                 "default %s)</span>"
                                 % (entry.get("default") or "No key"))
                    rows.append((key, desc))
                sections.append((self.TAB_TITLES[kind],
                                 self.DEFAULT_TAB_INTROS[kind], rows))
            quick = next((entry["key"] for entry in entries
                          if entry["name"] == "Keyboard Shortcuts..."), "")
            sections.append((
                "Change the keys",
                "Change any key, save it and put the defaults back.",
                [
                    ("Workstation &gt; Keyboard Shortcuts...",
                     "Opens the key editor. Pick a tab, pick a command, press "
                     "the new keys in the box and choose Apply Key."),
                    (quick or "No key",
                     "Opens the Keyboard Shortcuts window from any tab."),
                    ("Apply Key", "Sets the key for the chosen command. Clear "
                                  "Key gives the command no key."),
                    ("Swap Keys or Replace",
                     "When another command on the tab uses the key, the "
                     "editor offers to swap the two keys or clear the other "
                     "command."),
                    ("Reset This Key / Reset Tab / Reset All",
                     "Puts one key, one tab or every key back to the default."),
                    ("Apply", "Saves your keys in shortcuts.json in the "
                              "OmniPixel config folder. They load at the next "
                              "start."),
                    ("Export... / Import...",
                     "Writes your keys to a file, or reads a file made on "
                     "another computer."),
                ]))
        return sections

    @staticmethod
    def _swap_key_label(label, mapping):
        if not mapping:
            return label
        if label in mapping:
            return mapping[label] or "No key"
        parts = label.split(" / ")
        if len(parts) > 1:
            out = []
            for part in parts:
                if part in mapping:
                    out.append(mapping[part] or "No key")
                else:
                    out.append(part)
            return " / ".join(out)
        return label

    @staticmethod
    def _swap_key_words(text, mapping):
        if not mapping:
            return text
        for old in sorted(mapping, key=len, reverse=True):
            if "+" not in old:
                continue
            new = mapping[old] or "no key"
            if old != new and old in text:
                text = text.replace(old, new)
        return text


class ShortcutEditorDialog(QDialog):
    """Change, save and reset the keyboard shortcuts of every tab."""

    TABS = (("all", "All tabs"), ("image", "Image"), ("audio", "Sound"),
            ("video", "Video"), ("3d", "3D"))

    def __init__(self, app_ref: Any) -> None:
        super().__init__(app_ref)
        self.app_ref = app_ref
        self.setWindowTitle("Keyboard Shortcuts")
        self.setModal(True)
        self.resize(980, 640)
        self.setMinimumSize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        title = QLabel("Keyboard Shortcuts")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)

        sub = QLabel(
            "Change the key of any command in the list. Pick a tab and a "
            "command, press the keys in the box and choose Apply Key. If "
            "another command on the tab uses the key, you can swap the two "
            "keys or clear the other command. Apply saves your keys. Reset "
            "puts the defaults back.")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #a1a1aa;")
        layout.addWidget(sub)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        filters.addWidget(QLabel("Tab:"))
        self.tab_combo = QComboBox()
        for key, label in self.TABS:
            self.tab_combo.addItem(label, key)
        self.tab_combo.setMinimumWidth(130)
        self.tab_combo.currentIndexChanged.connect(self._refresh)
        filters.addWidget(self.tab_combo)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a command, a menu, a tab or a key...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._refresh)
        filters.addWidget(self.search, 1)

        self.changed_only = QCheckBox("Only changed keys")
        self.changed_only.toggled.connect(self._refresh)
        filters.addWidget(self.changed_only)
        layout.addLayout(filters)

        self.results = QTreeWidget()
        self.results.setHeaderLabels(["Command", "Menu", "Tabs", "Key",
                                      "Default"])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.results.setColumnWidth(0, 270)
        self.results.setColumnWidth(1, 150)
        self.results.setColumnWidth(2, 110)
        self.results.setColumnWidth(3, 150)
        self.results.setColumnWidth(4, 150)
        self.results.setStyleSheet(
            "QTreeWidget { background-color: #1f1f23; color: #f4f4f5;"
            " border: 1px solid #3f3f46; border-radius: 6px; }"
            "QTreeWidget::item { padding: 4px; }"
            "QTreeWidget::item:selected { background-color: #2563eb;"
            " color: #ffffff; }"
            "QHeaderView::section { background-color: #27272a;"
            " color: #d4d4d8; border: 0px; padding: 4px; }")
        self.results.itemSelectionChanged.connect(self._selection_changed)
        self.results.itemDoubleClicked.connect(self._begin_edit)
        layout.addWidget(self.results, 1)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(8)
        self.target_label = QLabel("Pick a command above.")
        self.target_label.setStyleSheet("color: #d4d4d8;")
        self.target_label.setMinimumWidth(220)
        edit_row.addWidget(self.target_label, 1)
        edit_row.addWidget(QLabel("New keys:"))
        self.key_edit = QKeySequenceEdit()
        if hasattr(self.key_edit, "setMaximumSequenceLength"):
            self.key_edit.setMaximumSequenceLength(1)
        self.key_edit.setMinimumWidth(190)
        self.key_edit.setEnabled(False)
        self.key_edit.setToolTip(
            "Click the box and press the new keys. Use Clear Key to remove "
            "the key.")
        self.key_edit.keySequenceChanged.connect(self._key_typed)
        self.key_edit.installEventFilter(self)
        edit_row.addWidget(self.key_edit)
        self.apply_key_btn = QPushButton("Apply Key")
        self.apply_key_btn.setObjectName("primary")
        self.apply_key_btn.setEnabled(False)
        self.apply_key_btn.clicked.connect(self._apply_key_clicked)
        edit_row.addWidget(self.apply_key_btn)
        self.clear_key_btn = QPushButton("Clear Key")
        self.clear_key_btn.setEnabled(False)
        self.clear_key_btn.setToolTip("Give this command no key.")
        self.clear_key_btn.clicked.connect(self._clear_key_clicked)
        edit_row.addWidget(self.clear_key_btn)
        self.reset_key_btn = QPushButton("Reset This Key")
        self.reset_key_btn.setEnabled(False)
        self.reset_key_btn.setToolTip(
            "Put this command back on its default key.")
        self.reset_key_btn.clicked.connect(self._reset_key_clicked)
        edit_row.addWidget(self.reset_key_btn)
        layout.addLayout(edit_row)

        info_row = QHBoxLayout()
        self.count_label = QLabel("")
        self.count_label.setStyleSheet("color: #a1a1aa;")
        info_row.addWidget(self.count_label)
        info_row.addStretch()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #a1a1aa;")
        info_row.addWidget(self.status_label)
        layout.addLayout(info_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.reset_tab_btn = QPushButton("Reset Tab")
        self.reset_tab_btn.setToolTip(
            "Put every key of the chosen tab back to its default.")
        self.reset_tab_btn.clicked.connect(self._reset_tab_clicked)
        buttons.addWidget(self.reset_tab_btn)
        self.reset_all_btn = QPushButton("Reset All")
        self.reset_all_btn.setToolTip(
            "Put every key of every tab back to its default.")
        self.reset_all_btn.clicked.connect(self._reset_all_clicked)
        buttons.addWidget(self.reset_all_btn)
        self.export_btn = QPushButton("Export...")
        self.export_btn.setToolTip("Write your keys to a JSON file.")
        self.export_btn.clicked.connect(self._export_clicked)
        buttons.addWidget(self.export_btn)
        self.import_btn = QPushButton("Import...")
        self.import_btn.setToolTip("Read keys from a JSON file.")
        self.import_btn.clicked.connect(self._import_clicked)
        buttons.addWidget(self.import_btn)
        buttons.addStretch()
        close_btn = QPushButton("Cancel")
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(close_btn)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setToolTip("Save these keys and close this window.")
        self.apply_btn.clicked.connect(self._apply_clicked)
        buttons.addWidget(self.apply_btn)
        layout.addLayout(buttons)

        builder = getattr(app_ref, "shortcut_entries", None)
        entries = builder() if callable(builder) else []
        self._order = [entry["id"] for entry in entries]
        self._entries = {entry["id"]: entry for entry in entries}
        self._defaults = {entry["id"]: entry["default"] for entry in entries}
        self._keys = {entry["id"]: entry["key"] for entry in entries}
        self._refresh()
        self.search.setFocus()

    # --- filtering and display -------------------------------------------
    def current_tab(self):
        return self.tab_combo.currentData()

    def set_tab_filter(self, kind):
        index = self.tab_combo.findData(kind)
        if index >= 0:
            self.tab_combo.setCurrentIndex(index)

    def set_search(self, text):
        self.search.setText(text)

    def set_only_changed(self, on):
        self.changed_only.setChecked(bool(on))

    def listed_ids(self):
        out = []
        for index in range(self.results.topLevelItemCount()):
            item = self.results.topLevelItem(index)
            out.append(item.data(0, Qt.ItemDataRole.UserRole))
        return out

    def _set_status(self, text, error=False):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(
            "color: #fca5a5;" if error else "color: #a1a1aa;")

    def _current_id(self):
        item = self.results.currentItem()
        if item is None:
            items = self.results.selectedItems()
            item = items[0] if items else None
        return None if item is None else item.data(0, Qt.ItemDataRole.UserRole)

    def _select_command(self, cmd_id):
        for index in range(self.results.topLevelItemCount()):
            item = self.results.topLevelItem(index)
            if item.data(0, Qt.ItemDataRole.UserRole) == cmd_id:
                self.results.setCurrentItem(item)
                return True
        return False

    def _refresh(self, *_args):
        kind = self.current_tab()
        words = self.search.text().strip().lower().split()
        only = self.changed_only.isChecked()
        keep = self._current_id()
        self.results.blockSignals(True)
        self.results.clear()
        shown = 0
        for cid in self._order:
            meta = self._entries[cid]
            if kind != "all" and kind not in meta["kinds"]:
                continue
            key = self._keys.get(cid, "")
            default = self._defaults.get(cid, "")
            changed = key != default
            if only and not changed:
                continue
            haystack = " ".join((meta["name"], meta["menu"], meta["tabs"],
                                 key or "no key", default or "no key")).lower()
            if words and not all(word in haystack for word in words):
                continue
            item = QTreeWidgetItem([meta["name"], meta["menu"],
                                    meta["tabs"], key or "No key",
                                    default or "No key"])
            item.setData(0, Qt.ItemDataRole.UserRole, cid)
            if changed:
                item.setForeground(3, QBrush(QColor("#fbbf24")))
                item.setToolTip(0, "%s (changed; default %s)"
                                % (meta["name"], default or "No key"))
                item.setToolTip(3, "Changed from %s. Use Reset This Key "
                                   "to go back." % (default or "No key"))
            elif not key:
                item.setForeground(3, QBrush(QColor("#71717a")))
            self.results.addTopLevelItem(item)
            if cid == keep:
                self.results.setCurrentItem(item)
            shown += 1
        self.results.blockSignals(False)
        total = sum(1 for cid in self._order
                    if kind == "all" or kind in self._entries[cid]["kinds"])
        self.count_label.setText(
            "%d of %d commands" % (shown, total) if shown != total
            else "%d commands" % total)
        pending = sum(1 for cid in self._order
                      if self._keys.get(cid, "") != self._defaults.get(cid, ""))
        self.apply_btn.setText("Apply (%d changed)" % pending if pending
                               else "Apply")
        self.reset_tab_btn.setEnabled(kind != "all")
        self._selection_changed()
        if pending:
            self._set_status("%d key(s) changed. Press Apply to save them."
                             % pending)
        else:
            self._set_status("Every key is the default.")

    def _selection_changed(self):
        cid = self._current_id()
        has = cid is not None
        self.key_edit.setEnabled(has)
        self.key_edit.blockSignals(True)
        self.key_edit.setKeySequence(QKeySequence())
        self.key_edit.blockSignals(False)
        self.apply_key_btn.setEnabled(False)
        self.clear_key_btn.setEnabled(has)
        self.reset_key_btn.setEnabled(
            has and self._keys.get(cid) != self._defaults.get(cid))
        if has:
            meta = self._entries[cid]
            shown = self._keys.get(cid) or "No key"
            self.target_label.setText("Command: %s  (%s)  &mdash;  now: %s"
                                      % (meta["name"], meta["menu"], shown))
        else:
            self.target_label.setText("Pick a command above.")

    def _key_typed(self, sequence):
        self.apply_key_btn.setEnabled(
            self._current_id() is not None and not sequence.isEmpty())

    def _begin_edit(self, item, _column=0):
        self.results.setCurrentItem(item)
        self.key_edit.setFocus()

    def eventFilter(self, obj, event):
        # QKeySequenceEdit lets Tab move the focus. Catch Tab so it can be
        # used as a key too.
        if obj is self.key_edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                mods = event.modifiers() & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier)
                combo = int(mods.value) | int(Qt.Key.Key_Tab.value)
                sequence = QKeySequence(combo)
                if not sequence.isEmpty():
                    self.key_edit.setKeySequence(sequence)
                    return True
        return super().eventFilter(obj, event)

    # --- changing keys ---------------------------------------------------
    def _clashing_ids(self, cmd_id, key, keys=None):
        if not key:
            return []
        keys = self._keys if keys is None else keys
        kinds = self._entries[cmd_id]["kinds"]
        found = []
        for other in self._order:
            if other == cmd_id or keys.get(other, "") != key:
                continue
            if any(kind in self._entries[other]["kinds"]
                   for kind in kinds):
                found.append(other)
        return found

    def _can_swap(self, cmd_id, other, old_key):
        if not old_key:
            return False
        trial = dict(self._keys)
        trial[cmd_id] = ""
        return not self._clashing_ids(other, old_key, trial)

    def _ask_conflict(self, cmd_id, key, clash_ids, old_key):
        names = []
        for other in clash_ids:
            meta = self._entries[other]
            names.append("%s (%s)" % (meta["name"], meta["tabs"]))
        box = QMessageBox(self)
        box.setWindowTitle("Key Already In Use")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("%s is already used by %s." % (key, ", ".join(names)))
        box.setInformativeText(
            "Use Swap Keys to give the other command your old key, or "
            "Replace to clear the other key. Cancel keeps the keys as they are.")
        swap_btn = None
        if old_key and self._can_swap(cmd_id, clash_ids[0], old_key):
            swap_btn = box.addButton("Swap Keys",
                                     QMessageBox.ButtonRole.AcceptRole)
        replace_btn = box.addButton("Replace",
                                    QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if swap_btn is not None and clicked is swap_btn:
            return "swap"
        if clicked is replace_btn:
            return "replace"
        return "cancel"

    def set_key(self, cmd_id, key, policy="ask"):
        """Set one command's key in the dialog. policy: ask, swap, replace,
        cancel or skip."""
        if cmd_id not in self._keys:
            return False
        text = str(key or "").strip()
        new_key = QKeySequence(text).toString() if text else ""
        if text and not new_key:
            self._set_status("That key cannot be used. Pick another key.",
                             error=True)
            return False
        old_key = self._keys.get(cmd_id, "")
        if new_key == old_key:
            return True
        clash_ids = self._clashing_ids(cmd_id, new_key)
        if clash_ids:
            if policy == "ask":
                policy = self._ask_conflict(cmd_id, new_key, clash_ids,
                                            old_key)
            if policy in ("cancel", "skip", None):
                return False
            if policy == "replace":
                for other in clash_ids:
                    self._keys[other] = ""
            elif policy == "swap":
                first = clash_ids[0]
                if old_key and self._can_swap(cmd_id, first, old_key):
                    self._keys[first] = old_key
                else:
                    self._keys[first] = ""
                for other in clash_ids[1:]:
                    self._keys[other] = ""
            else:
                return False
        self._keys[cmd_id] = new_key
        self._refresh()
        self._select_command(cmd_id)
        return True

    def _apply_key_clicked(self):
        cid = self._current_id()
        sequence = self.key_edit.keySequence()
        if cid is None or sequence.isEmpty():
            return
        if not self.set_key(cid, sequence.toString(), policy="ask"):
            self._set_status("No key changed.", error=True)
            return
        self.key_edit.setKeySequence(QKeySequence())
        self._selection_changed()

    def _clear_key_clicked(self):
        cid = self._current_id()
        if cid is not None:
            self.set_key(cid, "", policy="ask")

    def _reset_key_clicked(self):
        cid = self._current_id()
        if cid is not None and self.reset_key(cid):
            self._set_status("Key put back on the default.")

    # --- reset, import, export, apply ------------------------------------
    def reset_key(self, cmd_id):
        if cmd_id not in self._keys:
            return False
        self._keys[cmd_id] = self._defaults.get(cmd_id, "")
        self._refresh()
        self._select_command(cmd_id)
        return True

    def reset_tab(self, kind=None):
        kind = self.current_tab() if kind is None else kind
        if kind not in ("image", "audio", "video", "3d"):
            return 0
        count = 0
        for cid in self._order:
            if (kind in self._entries[cid]["kinds"]
                    and self._keys.get(cid) != self._defaults.get(cid)):
                self._keys[cid] = self._defaults[cid]
                count += 1
        self._refresh()
        return count

    def reset_all(self):
        count = 0
        for cid in self._order:
            if self._keys.get(cid) != self._defaults.get(cid):
                self._keys[cid] = self._defaults[cid]
                count += 1
        self._refresh()
        return count

    def _reset_tab_clicked(self):
        kind = self.current_tab()
        if kind == "all":
            self._set_status("Pick a tab first.")
            return
        count = self.reset_tab(kind)
        self._set_status("%d key(s) put back on the default." % count
                         if count else "That tab already uses the default keys.")

    def _reset_all_clicked(self):
        count = self.reset_all()
        self._set_status("%d key(s) put back on the default." % count
                         if count else "Every key is already the default.")

    def export_keys(self, path):
        data = {"version": 1,
                "overrides": {cid: key for cid, key in self._keys.items()
                              if key != self._defaults.get(cid, "")}}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
        return True

    def import_keys(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        raw = data.get("overrides", data) if isinstance(data, dict) else None
        if not isinstance(raw, dict):
            raise ValueError("This file is not a shortcuts file.")
        proposed = dict(self._defaults)
        applied_ids = []
        skipped = 0
        for cid, value in raw.items():
            if cid not in self._keys:
                continue
            if not isinstance(value, str):
                skipped += 1
                continue
            text = value.strip()
            key = QKeySequence(text).toString() if text else ""
            if text and not key:
                skipped += 1
                continue
            if key != self._defaults.get(cid, ""):
                proposed[cid] = key
            applied_ids.append(cid)
        if self._find_clashes(proposed):
            # Keep the safe keys from a file that clashes with itself.
            keys = dict(self._defaults)
            accepted = []
            for cid in applied_ids:
                trial = dict(keys)
                trial[cid] = proposed[cid]
                if self._find_clashes(trial):
                    skipped += 1
                    continue
                keys = trial
                accepted.append(cid)
            proposed = keys
            applied_ids = accepted
        self._keys = proposed
        self._refresh()
        return len(applied_ids), skipped

    def _export_clicked(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Shortcuts", "shortcuts.json",
            "Shortcut File (*.json);;All Files (*)")
        if not path:
            return
        try:
            self.export_keys(path)
            self._set_status("Keys written to %s." % path)
        except Exception as exc:
            self._set_status("Could not write that file: %s" % exc, error=True)

    def _import_clicked(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Shortcuts", "",
            "Shortcut File (*.json);;All Files (*)")
        if not path:
            return
        try:
            applied, skipped = self.import_keys(path)
        except Exception as exc:
            self._set_status("Could not read that file: %s" % exc, error=True)
            return
        self._set_status(
            "Imported %d key(s)%s. Press Apply to save them."
            % (applied, ", %d skipped" % skipped if skipped else ""))

    def _find_clashes(self, keys=None):
        keys = self._keys if keys is None else keys
        clashes = []
        for kind in ("image", "audio", "video", "3d"):
            by_key = {}
            for cid in self._order:
                if kind not in self._entries[cid]["kinds"]:
                    continue
                key = keys.get(cid, "")
                if key:
                    by_key.setdefault(key, []).append(cid)
            for key, ids in by_key.items():
                if len(ids) > 1:
                    clashes.append((kind, key, ids))
        return clashes

    def _active_keys(self):
        getter = getattr(self.app_ref, "shortcut_entries", None)
        if callable(getter):
            try:
                return {entry["id"]: entry["key"] for entry in getter()}
            except Exception:
                pass
        return dict(self._keys)

    def apply_changes(self):
        if self._find_clashes():
            self._set_status(
                "Two commands share a key on the same tab. Fix that first.",
                error=True)
            return False
        keys = {cid: self._keys.get(cid, self._defaults.get(cid, ""))
                for cid in self._order}
        applier = getattr(self.app_ref, "apply_shortcut_keys", None)
        saved = True
        if callable(applier):
            before = self._active_keys()
            saved = applier(keys, save=True)
            if not saved:
                applier(before, save=False)
        if not saved:
            self._set_status(
                "Could not save shortcuts.json. Check the config folder and "
                "try again.", error=True)
            return False
        self.accept()
        return True

    def _apply_clicked(self):
        self.apply_changes()
