"""QR code and barcode maker for OmniPixel Studio.

Makes a QR code from a link or text, and EAN-13, EAN-8, UPC-A, Code 128 and
Code 39 barcodes. The tools return plain RGBA arrays, so the main program
owns the tab, the history and the export.

This module does not import the main program.
"""

import numpy as np
from PIL import Image, ImageDraw

import segno
from barcode import get_barcode_class
from barcode.errors import BarcodeError

import omp_create_image as create_image
from omp_create_image import ColourButton, _ToolWindow

from PyQt6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QSpinBox

# ---------------------------------------------------------------------------
# Choices shown in the window
# ---------------------------------------------------------------------------

CODE_KINDS = ("QR code", "EAN-13", "EAN-8", "UPC-A", "Code 128", "Code 39")

QR_SIZE_CHOICES = (
    ("256 x 256", 256),
    ("512 x 512", 512),
    ("1024 x 1024", 1024),
    ("2048 x 2048", 2048),
)

QR_ERROR_LEVELS = (
    ("Low (7% damage)", "l"),
    ("Medium (15% damage)", "m"),
    ("Quartile (25% damage)", "q"),
    ("High (30% damage)", "h"),
)

# The label and the hint of the data box for each kind of code.
_KIND_HINTS = {
    "QR code": ("Text or link", "https://example.com or any text"),
    "EAN-13": ("Number (12 or 13 digits)", "590123412345"),
    "EAN-8": ("Number (7 or 8 digits)", "9638507"),
    "UPC-A": ("Number (11 or 12 digits)", "03600029145"),
    "Code 128": ("Text or numbers", "ORDER-2026-001"),
    "Code 39": ("Letters, digits, space and - . $ / + %", "HELLO 123"),
}

# Barcode kind -> (python-barcode class, digits before the check digit).
_NUMERIC_FORMATS = {
    "EAN-13": ("ean13", 12),
    "EAN-8": ("ean8", 7),
    "UPC-A": ("upca", 11),
}

# ---------------------------------------------------------------------------
# QR codes
# ---------------------------------------------------------------------------


def qr_matrix(text, error="m"):
    """The modules of a QR code as a 2-D array. 1 is a dark dot, 0 light."""
    text = str(text or "")
    if not text.strip():
        raise ValueError("Type a link or some text for the QR code.")
    try:
        qr = segno.make(text, error=str(error or "m"), boost_error=False)
    except Exception as exc:
        raise ValueError("This text cannot go in a QR code: %s" % exc) from exc
    rows = [list(row) for row in qr.matrix_iter(scale=1, border=0)]
    return np.array(rows, dtype=np.uint8)


def render_qr(text, size=512, fg=(0, 0, 0), bg=(255, 255, 255),
              error="m", margin=4):
    """Make a QR code picture of ``size`` x ``size`` pixels.

    ``margin`` is the clear edge, in modules. 4 modules is the usual quiet
    zone that a phone camera needs.
    """
    matrix = qr_matrix(text, error)
    size = max(64, int(size))
    margin = max(0, int(margin))
    fg = create_image.rgb(fg, (0, 0, 0))
    bg = create_image.rgb(bg, (255, 255, 255))
    modules = int(matrix.shape[0]) + margin * 2
    box = max(1, size // modules)
    full = modules * box
    picture = Image.new("RGB", (full, full), bg)
    draw = ImageDraw.Draw(picture)
    for row_index in range(matrix.shape[0]):
        row = matrix[row_index]
        for col_index in range(matrix.shape[1]):
            if row[col_index]:
                left = (col_index + margin) * box
                top = (row_index + margin) * box
                draw.rectangle((left, top, left + box - 1, top + box - 1),
                               fill=fg)
    if full != size:
        picture = picture.resize((size, size), Image.NEAREST)
    return create_image.to_rgba_float(picture)


# ---------------------------------------------------------------------------
# Barcodes
# ---------------------------------------------------------------------------


def _check_digit(digits):
    """The EAN / UPC check digit for the digits before it."""
    total = 0
    for index, char in enumerate(reversed(str(digits))):
        total += int(char) * (3 if index % 2 == 0 else 1)
    return str((10 - total % 10) % 10)


def _clean_number(text, kind):
    """Digits only, with the spaces and dashes taken out."""
    number = str(text or "").replace(" ", "").replace("-", "")
    if not number:
        raise ValueError("Type the number for the %s barcode." % kind)
    if not number.isdigit():
        raise ValueError("%s uses digits only." % kind)
    return number


def barcode_bits(kind, data):
    """Return (bits, shown text) for one barcode.

    ``bits`` is a string of 0 and 1, where 1 is a bar. The quiet zones are
    added by the picture maker, not here.
    """
    raw = str(data or "").strip()
    if not raw:
        raise ValueError("Type the number or the text for the barcode.")
    if kind in _NUMERIC_FORMATS:
        class_name, body_len = _NUMERIC_FORMATS[kind]
        number = _clean_number(raw, kind)
        if len(number) == body_len + 1:
            wanted = _check_digit(number[:-1])
            if number[-1] != wanted:
                raise ValueError(
                    "The last digit of this %s number should be %s, not %s."
                    % (kind, wanted, number[-1]))
        elif len(number) != body_len:
            raise ValueError(
                "%s needs %d digits, or %d with the check digit."
                % (kind, body_len, body_len + 1))
        obj = get_barcode_class(class_name)(number)
        return "".join(obj.build()), str(obj.get_fullcode())
    if kind == "Code 128":
        try:
            obj = get_barcode_class("code128")(raw)
        except BarcodeError as exc:
            raise ValueError("Code 128 cannot hold this text: %s" % exc) \
                from exc
        return "".join(obj.build()), raw
    if kind == "Code 39":
        value = raw.upper()
        try:
            obj = get_barcode_class("code39")(value, add_checksum=False)
        except BarcodeError as exc:
            raise ValueError(
                "Code 39 accepts A to Z, 0 to 9, space and - . $ / + %% only."
            ) from exc
        return "".join(obj.build()), value
    raise ValueError("Unknown barcode type: %s" % kind)


def render_barcode(kind, data, width=900, bar_height=140,
                   fg=(0, 0, 0), bg=(255, 255, 255), show_text=True):
    """Make a barcode picture with a clear edge and the number below."""
    bits, shown = barcode_bits(kind, data)
    fg = create_image.rgb(fg, (0, 0, 0))
    bg = create_image.rgb(bg, (255, 255, 255))
    width = max(120, int(width))
    bar_height = max(20, int(bar_height))
    quiet = 10
    total_modules = len(bits) + quiet * 2
    width = max(width, total_modules)
    module = width // total_modules
    bar_width = len(bits) * module
    bar_left = (width - bar_width) // 2
    pad_top = max(8, bar_height // 8)
    pad_bottom = max(8, bar_height // 8)
    gap = max(4, bar_height // 16)
    text = str(shown) if show_text else ""
    text_px = max(12, int(bar_height * 0.22))
    text_height = text_px + 6 if text else 0
    height = (pad_top + bar_height + pad_bottom +
              (gap + text_height if text else 0))
    picture = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(picture)
    for index, bit in enumerate(bits):
        if bit == "1":
            left = bar_left + index * module
            draw.rectangle(
                (left, pad_top, left + module - 1, pad_top + bar_height - 1),
                fill=fg)
    if text:
        # Make the words fit across the picture, but keep them readable.
        while True:
            font = create_image.load_font("consola.ttf", text_px)
            box = draw.textbbox((0, 0), text, font=font)
            if box[2] - box[0] <= width - 16 or text_px <= 8:
                break
            text_px -= 1
        text_width = box[2] - box[0]
        text_left = (width - text_width) // 2 - box[0]
        text_top = pad_top + bar_height + gap - box[1]
        draw.text((text_left, text_top), text, font=font, fill=fg)
    return create_image.to_rgba_float(picture)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------


class CodeMakerDialog(_ToolWindow):
    """Make a QR code or a barcode and open it in a new picture tab."""

    def __init__(self, parent=None):
        super().__init__(
            "QR Code and Barcode Maker",
            "Make a QR code from a link or text, or a barcode from a number "
            "or a text. The code opens in a new picture tab.", parent,
            "Make the Code")
        self.combo_kind = self.add("Make", QComboBox())
        self.combo_kind.addItems(CODE_KINDS)
        self.edit_data = self.add("Text or link", QLineEdit())
        self.edit_data.setPlaceholderText("https://example.com or any text")
        self.combo_size = self.add("Size", QComboBox())
        for label, px in QR_SIZE_CHOICES:
            self.combo_size.addItem(label, px)
        self.combo_size.setCurrentIndex(1)
        self.combo_error = self.add("Error correction", QComboBox())
        for label, key in QR_ERROR_LEVELS:
            self.combo_error.addItem(label, key)
        self.combo_error.setCurrentIndex(1)
        self.combo_error.setToolTip(
            "A higher level lets the code still scan when part of it is "
            "covered or damaged.")
        self.spin_width = self.add("Width (px)", QSpinBox())
        self.spin_width.setRange(200, 4000)
        self.spin_width.setValue(900)
        self.spin_height = self.add("Bar height (px)", QSpinBox())
        self.spin_height.setRange(30, 600)
        self.spin_height.setValue(140)
        self.btn_fg = self.add("Code colour", ColourButton((0, 0, 0)))
        self.btn_bg = self.add("Background", ColourButton((255, 255, 255)))
        self.check_text = self.add("", QCheckBox(
            "Print the number or text under the bars"))
        self.check_text.setChecked(True)
        self.combo_kind.currentTextChanged.connect(self._kind_changed)
        self._kind_changed(self.combo_kind.currentText())

    def _kind_changed(self, kind):
        is_qr = kind == "QR code"
        label, hint = _KIND_HINTS.get(kind, _KIND_HINTS["QR code"])
        field_label = self.form.labelForField(self.edit_data)
        if field_label is not None:
            field_label.setText(label)
        self.edit_data.setPlaceholderText(hint)
        colour_label = self.form.labelForField(self.btn_fg)
        if colour_label is not None:
            colour_label.setText("Code colour" if is_qr else "Bars")
        for widget, shown in ((self.combo_size, is_qr),
                              (self.combo_error, is_qr),
                              (self.spin_width, not is_qr),
                              (self.spin_height, not is_qr),
                              (self.check_text, not is_qr)):
            self._show_row(widget, shown)

    def _show_row(self, widget, shown):
        if hasattr(self.form, "setRowVisible"):
            self.form.setRowVisible(widget, shown)
            return
        label = self.form.labelForField(widget)
        if label is not None:
            label.setVisible(shown)
        widget.setVisible(shown)

    def values(self):
        return {
            "kind": self.combo_kind.currentText(),
            "data": self.edit_data.text().strip(),
            "size": int(self.combo_size.currentData()),
            "error": self.combo_error.currentData(),
            "width": int(self.spin_width.value()),
            "bar_height": int(self.spin_height.value()),
            "fg": self.btn_fg.value(),
            "bg": self.btn_bg.value(),
            "show_text": bool(self.check_text.isChecked()),
        }
