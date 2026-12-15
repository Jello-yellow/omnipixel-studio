"""Small self-contained widgets and dialogs.

Each class here needs Qt only. It can be imported and tested without the main
window.
"""

from __future__ import annotations

from typing import Any, Optional

from PyQt6.QtCore import (QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QPainter,
                         QPalette, QPen, QPixmap, QPolygonF)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog,
                             QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QTextBrowser, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)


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
         ("Speed and Memory", "View > Speed and Memory picks Fast, Balanced or Best quality for the preview. On first start the app picks a fit for the computer: Fast on a small one. Fast uses less memory, Best quality uses more. Image maths gets every CPU core. The optional ONNX Runtime package lets a graphics card do the tone, colour and detail steps: it reaches AMD, Intel and NVIDIA cards on Windows 10 and 11. Install it with: pip install onnxruntime-directml. PyTorch is a second card path for NVIDIA and Apple cards."),
        ("Encoding and Rendering", "View > Encoding and Rendering shows what makes the video files and what does the picture work on this computer, and lets you change both. A new install asks every graphics card encoder once, with a very short test file, and keeps the answer. Automatic picks the best card that answered: NVIDIA first, then AMD, then Intel, then Apple. When no card answers, the CPU makes the files. Test Again asks the cards again, for example after a driver update. The picture work choice is the graphics card for big pictures, the graphics card for every picture, or the CPU only. The box named Turn off hardware acceleration sends both the video files and the picture work to the CPU at once, and greys the two choices. Tick it when a graphics card driver causes a fault. The app keeps your choices."),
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
                      "Type a name, a menu or a key.")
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
                     "Type in the box to find one, or use Search Every Tool for "
                     "every menu and button command.")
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
        for title, intro, rows in HELP_SECTIONS:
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
