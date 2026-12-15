"""A pixel font maker for OmniPixel Studio.

Draw letters on a 5 x 7 grid, set the spacing, and write a real TrueType
font file. TrueType is the font type that Windows, macOS, Linux, Word,
Photoshop and a browser all read. The file also works as an OpenType font.

The module does not import the main program.
"""

import os
import struct
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

CELL = 100
ROWS = 7
COLS = 5
UPEM = 1000
ASCENT = 700
DESCENT = 300

_RAW = {
    "A": "01110,10001,10001,11111,10001,10001,10001",
    "B": "11110,10001,10001,11110,10001,10001,11110",
    "C": "01110,10001,10000,10000,10000,10001,01110",
    "D": "11100,10010,10001,10001,10001,10010,11100",
    "E": "11111,10000,10000,11110,10000,10000,11111",
    "F": "11111,10000,10000,11110,10000,10000,10000",
    "G": "01110,10001,10000,10111,10001,10001,01111",
    "H": "10001,10001,10001,11111,10001,10001,10001",
    "I": "01110,00100,00100,00100,00100,00100,01110",
    "J": "00111,00010,00010,00010,00010,10010,01100",
    "K": "10001,10010,10100,11000,10100,10010,10001",
    "L": "10000,10000,10000,10000,10000,10000,11111",
    "M": "10001,11011,10101,10101,10001,10001,10001",
    "N": "10001,11001,10101,10011,10001,10001,10001",
    "O": "01110,10001,10001,10001,10001,10001,01110",
    "P": "11110,10001,10001,11110,10000,10000,10000",
    "Q": "01110,10001,10001,10001,10101,10010,01101",
    "R": "11110,10001,10001,11110,10100,10010,10001",
    "S": "01111,10000,10000,01110,00001,00001,11110",
    "T": "11111,00100,00100,00100,00100,00100,00100",
    "U": "10001,10001,10001,10001,10001,10001,01110",
    "V": "10001,10001,10001,10001,10001,01010,00100",
    "W": "10001,10001,10001,10101,10101,11011,10001",
    "X": "10001,10001,01010,00100,01010,10001,10001",
    "Y": "10001,10001,01010,00100,00100,00100,00100",
    "Z": "11111,00001,00010,00100,01000,10000,11111",
    "0": "01110,10011,10101,10101,10101,11001,01110",
    "1": "00100,01100,00100,00100,00100,00100,01110",
    "2": "01110,10001,00001,00010,00100,01000,11111",
    "3": "11111,00010,00100,00010,00001,10001,01110",
    "4": "00010,00110,01010,10010,11111,00010,00010",
    "5": "11111,10000,11110,00001,00001,10001,01110",
    "6": "00110,01000,10000,11110,10001,10001,01110",
    "7": "11111,00001,00010,00100,01000,01000,01000",
    "8": "01110,10001,10001,01110,10001,10001,01110",
    "9": "01110,10001,10001,01111,00001,00010,01100",
    ".": "00000,00000,00000,00000,00000,01100,01100",
    ",": "00000,00000,00000,00000,01100,01100,01000",
    "!": "00100,00100,00100,00100,00100,00000,00100",
    "?": "01110,10001,00001,00010,00100,00000,00100",
    "-": "00000,00000,00000,11111,00000,00000,00000",
    ":": "00000,01100,01100,00000,01100,01100,00000",
    ";": "00000,01100,01100,00000,01100,01100,00100",
    "'": "00100,00100,00000,00000,00000,00000,00000",
    '"': "01010,01010,00000,00000,00000,00000,00000",
    "/": "00001,00010,00010,00100,01000,01000,10000",
    "+": "00000,00100,00100,11111,00100,00100,00000",
    "=": "00000,00000,11111,00000,11111,00000,00000",
    "(": "00010,00100,01000,01000,01000,00100,00010",
    ")": "01000,00100,00010,00010,00010,00100,01000",
    "*": "00000,01010,00100,11111,00100,01010,00000",
    "#": "01010,01010,11111,01010,11111,01010,01010",
    "%": "11001,11010,00010,00100,01000,01011,10011",
    "&": "01100,10010,10100,01000,10101,10010,01101",
}

LETTERS = [chr(code) for code in range(32, 127)]
WARN_GLYPHS = set(chr(c) for c in (32,))


def blank_glyph():
    return [[0] * COLS for _ in range(ROWS)]


def glyph_from_text(pattern):
    rows = []
    for line in str(pattern).split(","):
        line = line.strip()
        row = [(1 if char == "1" else 0) for char in line[:COLS]]
        row += [0] * (COLS - len(row))
        rows.append(row)
    while len(rows) < ROWS:
        rows.append([0] * COLS)
    return rows[:ROWS]


def default_glyphs():
    glyphs = {}
    for char, pattern in _RAW.items():
        glyphs[char] = glyph_from_text(pattern)
        if char.isalpha():
            glyphs[char.lower()] = glyph_from_text(pattern)
    for char in LETTERS:
        glyphs.setdefault(char, blank_glyph())
    return glyphs


def glyph_image(glyph, scale=24, ink=(250, 250, 250), bg=(24, 24, 27)):
    width, height = COLS * scale + 4, ROWS * scale + 4
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    for row in range(ROWS):
        for col in range(COLS):
            if glyph[row][col]:
                x, y = 2 + col * scale, 2 + row * scale
                draw.rectangle((x, y, x + scale - 1, y + scale - 1), fill=ink)
    return img


# ---------------------------------------------------------------------------
# TrueType writer
# ---------------------------------------------------------------------------


def _checksum(data):
    pad = data + b"\0" * ((4 - len(data) % 4) % 4)
    return sum(struct.unpack(">%dI" % (len(pad) // 4), pad)) & 0xFFFFFFFF


def _runs(glyph):
    """Every horizontal run of pixels becomes one rectangle contour."""
    contours = []
    for row in range(ROWS):
        col = 0
        while col < COLS:
            if not glyph[row][col]:
                col += 1
                continue
            start = col
            while col < COLS and glyph[row][col]:
                col += 1
            x0 = start * CELL
            x1 = col * CELL
            y0 = (ROWS - 1 - row) * CELL
            y1 = (ROWS - row) * CELL
            contours.append([(x0, y0), (x0, y1), (x1, y1), (x1, y0)])
    return contours


def _glyph_entry(glyph):
    contours = _runs(glyph)
    if not contours:
        return b"", 0, 0, 0, 0, 0, 0
    points = [point for contour in contours for point in contour]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    ends = []
    count = -1
    for contour in contours:
        count += len(contour)
        ends.append(count)
    # TrueType stores the difference from one point to the next.
    deltas_x, deltas_y = [], []
    last_x = last_y = 0
    for x, y in points:
        deltas_x.append(x - last_x)
        deltas_y.append(y - last_y)
        last_x, last_y = x, y
    body = struct.pack(">hhhhh", len(contours), x_min, y_min, x_max, y_max)
    body += struct.pack(">%dH" % len(ends), *ends)
    body += struct.pack(">H", 0)  # no instructions
    body += bytes([0x01] * len(points))  # every point is on the curve
    body += struct.pack(">%dh" % len(points), *deltas_x)
    body += struct.pack(">%dh" % len(points), *deltas_y)
    return (body, len(points), len(contours), x_min, x_max, y_min, y_max)


def ttf_bytes(glyphs, family="OmniPixel", advance=6, version="1.0"):
    """Build a TrueType font. Returns the bytes of a .ttf file."""
    family = (str(family or "OmniPixel").strip() or "OmniPixel")[:60]
    spacing = max(COLS + 1, min(12, int(advance)))
    advance_units = spacing * CELL
    chars = LETTERS
    # Glyph 0 is .notdef: a hollow box, so missing words show a box.
    notdef = [[0] * COLS for _ in range(ROWS)]
    for row in (0, ROWS - 1):
        for col in range(COLS):
            notdef[row][col] = 1
    for row in range(ROWS):
        notdef[row][0] = 1
        notdef[row][COLS - 1] = 1
    order = [(".notdef", notdef)] + [
        (char, glyphs.get(char) or blank_glyph()) for char in chars]
    glyf = bytearray()
    loca_offsets = []
    metrics = []
    max_points = 0
    max_contours = 0
    x_max = 0
    for _char, glyph in order:
        loca_offsets.append(len(glyf))
        entry, points, contours, _xmin, xmax, _ymin, _ymax = _glyph_entry(glyph)
        glyf += entry
        if len(glyf) % 2:
            glyf += b"\0"  # keep every glyph on a 2-byte boundary
        max_points = max(max_points, points)
        max_contours = max(max_contours, contours)
        x_max = max(x_max, xmax)
        metrics.append((advance_units, 0))
    loca_offsets.append(len(glyf))
    num_glyphs = len(order)

    # loca uses the short form: every offset is even and fits 16 bits.
    loca = struct.pack(">%dH" % len(loca_offsets),
                       *[offset // 2 for offset in loca_offsets])

    head = struct.pack(
        ">IIIIHHqqhhhhHHhhh",
        0x00010000, 0x00010000, 0, 0x5F0F3CF5, 0x0003, UPEM,
        0, 0, 0, 0, x_max, ASCENT, 0, 8, 2, 0, 0)

    hhea = struct.pack(
        ">IhhhHhhhhhhhhhhhH",
        0x00010000, ASCENT, -DESCENT, 0, advance_units,
        0, 0, max(0, x_max - advance_units), 1, 0, 0,
        0, 0, 0, 0, 0, num_glyphs)

    maxp = struct.pack(
        ">I14H", 0x00010000, num_glyphs, max_points, max_contours, 0, 0,
        2, 0, 0, 0, 0, 0, 0, 0, 0)

    hmtx = b"".join(struct.pack(">Hh", width, lsb) for width, lsb in metrics)

    # cmap, format 4: one segment for the printable ASCII range.
    first, last = chars[0], chars[-1]
    seg_count = 2
    seg_x2 = seg_count * 2
    search_range = 2 * (2 ** int(np.floor(np.log2(seg_count))))
    entry_selector = int(np.log2(seg_count))
    range_shift = seg_x2 - search_range
    end_codes = [ord(last), 0xFFFF]
    start_codes = [ord(first), 0xFFFF]
    deltas = [(1 - ord(first)) & 0xFFFF, 1]
    ranges = [0, 0]
    sub = struct.pack(">HHHHHHH", 4, 0, 0, seg_x2, search_range,
                      entry_selector, range_shift)
    sub += struct.pack(">%dH" % seg_count, *end_codes)
    sub += struct.pack(">H", 0)
    sub += struct.pack(">%dH" % seg_count, *start_codes)
    sub += struct.pack(">%dH" % seg_count, *deltas)
    sub += struct.pack(">%dH" % seg_count, *ranges)
    sub = sub[:2] + struct.pack(">H", len(sub)) + sub[4:]
    cmap = struct.pack(">HHHHI", 0, 1, 3, 1, 12) + sub

    name_strings = [family, "Regular", family + " Regular",
                    family.replace(" ", "") + "-Regular"]
    records = b""
    blob = b""
    for name_id, text in zip((1, 2, 4, 6), name_strings):
        data = text.encode("utf-16-be")
        records += struct.pack(">HHHHHH", 3, 1, 0x0409, name_id, len(data),
                               len(blob))
        blob += data
    name = struct.pack(">HHH", 0, 4, 6 + len(records)) + records + blob

    post = struct.pack(">IihhIIIII", 0x00030000, 0, -75, 50, 0,
                       0, 0, 0, 0)

    os2 = b"".join([
        struct.pack(">HhHHH", 4, advance_units // 2, 400, 5, 0),
        struct.pack(">hhhhhhhhhh", 650, 600, 0, 75, 650, 600, 0, 350, 50, 250),
        struct.pack(">h", 0),
        bytes([2, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
        struct.pack(">IIII", 1, 0, 0, 0),
        b"OMNI",
        struct.pack(">HHH", 0x0040, ord(first), ord(last)),
        struct.pack(">hhh", ASCENT, -DESCENT, 0),
        struct.pack(">HH", ASCENT, DESCENT),
        struct.pack(">II", 1, 0),
        struct.pack(">hh", 500, 700),
        struct.pack(">HHH", 0, 32, 1),
    ])

    tables = {"OS/2": os2, "cmap": cmap, "glyf": bytes(glyf), "head": head,
              "hhea": hhea, "hmtx": hmtx, "loca": loca, "maxp": maxp,
              "name": name, "post": post}
    tags = sorted(tables)
    count = len(tags)
    search = 16 * (2 ** int(np.floor(np.log2(count))))
    header = struct.pack(">IHHHH", 0x00010000, count, search,
                         int(np.log2(count)), count * 16 - search)
    offset = len(header) + 16 * count
    directory = b""
    body = b""
    head_offset = 0
    for tag in tags:
        data = tables[tag]
        if tag == "head":
            head_offset = offset
        directory += struct.pack(">4sIII", tag.encode("ascii"),
                                 _checksum(data), offset, len(data))
        body += data + b"\0" * ((4 - len(data) % 4) % 4)
        offset += len(data) + ((4 - len(data) % 4) % 4)
    font = bytearray(header + directory + body)
    adjustment = (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF
    struct.pack_into(">I", font, head_offset + 8, adjustment)
    return bytes(font)


def save_font(path, glyphs, family, advance):
    data = ttf_bytes(glyphs, family, advance)
    with open(path, "wb") as handle:
        handle.write(data)
    # Read it back with the same engine that other programs use.
    probe = ImageFont.truetype(path, 48)
    box = probe.getbbox("A")
    if not box or box[2] <= box[0]:
        raise RuntimeError("The font file was written but it has no A shape.")
    return len(data)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QImage, QPixmap  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget, QGridLayout,
)


def _to_pixmap(img):
    data = img.convert("RGBA").tobytes("raw", "RGBA")
    qimage = QImage(data, img.width, img.height, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimage.copy())


class FontMakerDialog(QDialog):
    """Draw one letter at a time on a 5 x 7 grid, then save a font."""

    def __init__(self, parent=None, start_char="A"):
        super().__init__(parent)
        self.setWindowTitle("Font Maker")
        self.setMinimumWidth(560)
        self.glyphs = default_glyphs()
        self.char = start_char if start_char in self.glyphs else "A"
        self.cells = {}
        root = QVBoxLayout(self)
        note = QLabel(
            "Draw each letter on the grid. Lowercase letters use the same "
            "shape as the capital letters. Save the font as a TTF file, which "
            "Windows, Word, Photoshop and browsers all read.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        top = QHBoxLayout()
        self.combo_char = QComboBox()
        for char in LETTERS:
            label = "space" if char == " " else char
            self.combo_char.addItem(label, char)
        self.combo_char.setCurrentText(self.char)
        self.combo_char.currentIndexChanged.connect(self._switch_char)
        top.addWidget(QLabel("Letter:"))
        top.addWidget(self.combo_char)
        self.edit_family = QLineEdit("OmniPixel")
        top.addWidget(QLabel("Font name:"))
        top.addWidget(self.edit_family, stretch=1)
        root.addLayout(top)

        middle = QHBoxLayout()
        grid_holder = QWidget()
        grid = QGridLayout(grid_holder)
        grid.setSpacing(2)
        for row in range(ROWS):
            for col in range(COLS):
                button = QPushButton()
                button.setCheckable(True)
                button.setFixedSize(30, 30)
                button.setStyleSheet(
                    "QPushButton { background: #27272a; border: 1px solid "
                    "#3f3f46; border-radius: 3px; }"
                    "QPushButton:checked { background: #f4f4f5; }")
                button.clicked.connect(self._cell_changed)
                grid.addWidget(button, row, col)
                self.cells[(row, col)] = button
        middle.addWidget(grid_holder)
        side = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setMinimumSize(180, 120)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #141417; border: 1px solid #3f3f46;")
        side.addWidget(QLabel("Preview"))
        side.addWidget(self.preview)
        self.combo_sample = QComboBox()
        self.combo_sample.addItems(["OMNIPIXEL", "Hello 2026!",
                                    "MAKE A FONT", "ABCDEFGHIJKLM"])
        self.combo_sample.currentIndexChanged.connect(self._refresh)
        side.addWidget(self.combo_sample)
        middle.addLayout(side)
        root.addLayout(middle)

        tools = QHBoxLayout()
        b_clear = QPushButton("Clear")
        b_clear.clicked.connect(self._clear)
        b_fill = QPushButton("Fill")
        b_fill.clicked.connect(self._fill)
        b_copy = QPushButton("Copy from A")
        b_copy.clicked.connect(self._copy_a)
        b_reset = QPushButton("Reset all letters")
        b_reset.clicked.connect(self._reset)
        for button in (b_clear, b_fill, b_copy, b_reset):
            tools.addWidget(button)
        tools.addStretch(1)
        root.addLayout(tools)

        form = QFormLayout()
        self.spin_advance = QSpinBox()
        self.spin_advance.setRange(COLS + 1, 12)
        self.spin_advance.setValue(6)
        self.spin_advance.setToolTip(
            "How wide one letter is, in grid squares. 6 leaves one square "
            "between letters.")
        self.spin_advance.valueChanged.connect(self._refresh)
        form.addRow("Letter width (squares):", self.spin_advance)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close)
        save = QPushButton("Save Font...")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self._save)
        root.addWidget(buttons)
        self._load_char()
        self._refresh()

    # --- glyph editing -------------------------------------------------
    def _load_char(self):
        glyph = self.glyphs.get(self.char) or blank_glyph()
        for row in range(ROWS):
            for col in range(COLS):
                button = self.cells[(row, col)]
                button.blockSignals(True)
                button.setChecked(bool(glyph[row][col]))
                button.blockSignals(False)

    def _store(self):
        glyph = [[1 if self.cells[(row, col)].isChecked() else 0
                  for col in range(COLS)] for row in range(ROWS)]
        self.glyphs[self.char] = glyph
        if self.char.isalpha():
            self.glyphs[self.char.lower()] = glyph

    def _switch_char(self):
        self._store()
        self.char = self.combo_char.currentData()
        self._load_char()
        self._refresh()

    def _cell_changed(self):
        self._store()
        self._refresh()

    def _clear(self):
        for button in self.cells.values():
            button.setChecked(False)
        self._cell_changed()

    def _fill(self):
        for button in self.cells.values():
            button.setChecked(True)
        self._cell_changed()

    def _copy_a(self):
        glyph = self.glyphs.get("A") or blank_glyph()
        for row in range(ROWS):
            for col in range(COLS):
                self.cells[(row, col)].setChecked(bool(glyph[row][col]))
        self._cell_changed()

    def _reset(self):
        self._store()
        self.glyphs = default_glyphs()
        self._load_char()
        self._refresh()

    # --- preview and save ---------------------------------------------
    def _refresh(self):
        self._store()
        sample = self.combo_sample.currentText()
        scale = 12
        width = max(10, (len(sample) * int(self.spin_advance.value())) * scale)
        width = min(640, width + 8)
        img = Image.new("RGB", (width, ROWS * scale + 8), (20, 20, 23))
        draw = ImageDraw.Draw(img)
        x = 4
        for char in sample:
            glyph = self.glyphs.get(char) or self.glyphs.get(char.upper())
            if glyph is None:
                x += int(self.spin_advance.value()) * scale
                continue
            for row in range(ROWS):
                for col in range(COLS):
                    if glyph[row][col]:
                        px = x + col * scale
                        py = 4 + row * scale
                        draw.rectangle((px, py, px + scale - 1,
                                        py + scale - 1), fill=(244, 244, 245))
            x += int(self.spin_advance.value()) * scale
        self.preview.setPixmap(_to_pixmap(img))

    def _save(self):
        self._store()
        family = self.edit_family.text().strip() or "OmniPixel"
        start = os.path.join(os.path.expanduser("~"), family.replace(" ", "") + ".ttf")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Font", start, "TrueType Font (*.ttf)")
        if not path:
            return
        if not path.lower().endswith(".ttf"):
            path += ".ttf"
        try:
            size = save_font(path, self.glyphs, family,
                             int(self.spin_advance.value()))
        except Exception as exc:
            QMessageBox.critical(self, "Font Maker",
                                 "The font was not written:\n%s" % exc)
            return
        QMessageBox.information(
            self, "Font Maker",
            "Font saved:\n%s\n\n%d bytes. Click it in Explorer and choose "
            "Install to use it in other programs." % (path, size))
        self.path = path
        self.accept()
