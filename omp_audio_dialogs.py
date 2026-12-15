"""Windows for the sound tools of OmniPixel Studio.

SessionDialog keeps tracks and clips and opens the mix in a sound tab.
PublishAudioDialog writes an audiobook or a podcast episode with tags,
chapters, a cover and a feed.

The module does not import the main program.
"""

import os
import shutil
from datetime import datetime
from email.utils import format_datetime

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

import omp_audio_formats as audio_formats

AUDIO_FILTER = ("Sound files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac "
                "*.aiff *.wma *.mp4 *.mov *.mkv *.webm *.mod *.xm *.it);;"
                "All Files (*)")


CLIP_COLOURS = ["#2563eb", "#0891b2", "#16a34a", "#ca8a04", "#dc2626",
                "#9333ea", "#db2777", "#475569"]


class SessionTimeline(QWidget):
    """The clips drawn on a time line. Drag one to move it in time."""

    clip_changed = pyqtSignal(int, float, float, float)  # row, start, length, offset
    LEFT = 128
    RULER = 22
    ROW = 40
    SNAP = 0.05
    EDGE = 7.0
    MIN = 0.05

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tracks = []
        self.selected = None
        self._drag = None
        self.setMinimumHeight(self.RULER + self.ROW * 2 + 10)
        self.setMouseTracking(True)
        self.setToolTip("Drag a clip left or right to move it in time")

    def set_data(self, tracks):
        self.tracks = list(tracks or [])
        self.update()

    def span_seconds(self):
        end = 1.0
        for track in self.tracks:
            for clip in track.get("clips", []):
                end = max(end, clip["start"] + max(0.2, clip["length"]))
        return max(8.0, end + 1.0)

    def row_height(self):
        count = max(1, len(self.tracks))
        return max(24.0, (self.height() - self.RULER - 6) / float(count))

    def _clip_rects(self):
        width = max(10, self.width() - self.LEFT - 8)
        span = self._drag["span"] if self._drag else self.span_seconds()
        rects = []
        row_h = self.row_height()
        for index, track in enumerate(self.tracks):
            y = self.RULER + 3 + index * row_h
            for clip in track.get("clips", []):
                x = self.LEFT + clip["start"] / span * width
                w = max(6.0, clip["length"] / span * width)
                rects.append((clip["row"], QRectF(x, y + 2, w, row_h - 6)))
        return rects

    def _clip_by_row(self, row):
        for track in self.tracks:
            for clip in track.get("clips", []):
                if clip["row"] == row:
                    return clip
        return None

    def _hit(self, point):
        """The clip under the point and the part of it: left, right or body."""
        for row, rect in self._clip_rects():
            if not rect.contains(point):
                continue
            if rect.width() > self.EDGE * 3:
                edge = self.EDGE
            else:
                # A cut clip can get narrow: keep its edges reachable.
                edge = max(2.0, rect.width() / 3.0)
            if point.x() <= rect.left() + edge:
                return row, "left"
            if point.x() >= rect.right() - edge:
                return row, "right"
            return row, "move"
        return None, None

    def _hover_row(self, point):
        return self._hit(point)[0]

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#18181b"))
        width = max(10, self.width() - self.LEFT - 8)
        span = self._drag["span"] if self._drag else self.span_seconds()
        pixels = width / span
        row_h = self.row_height()
        painter.fillRect(QRectF(0, 0, self.width(), self.RULER),
                         QColor("#27272a"))
        step = 1.0
        for choice in (0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300):
            step = choice
            if step * pixels >= 56:
                break
        mark = 0.0
        while mark <= span + 0.001:
            x = self.LEFT + mark * pixels
            painter.setPen(QPen(QColor("#52525b"), 1))
            painter.drawLine(int(x), 0, int(x), int(self.height()))
            painter.setPen(QColor("#d4d4d8"))
            text = ("%d:%04.1f" % (int(mark // 60), mark - int(mark // 60) * 60)
                    if span >= 60 else "%.1f s" % mark)
            painter.drawText(QRectF(x + 3, 2, 90, self.RULER - 4),
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, text)
            mark += step
        for index, track in enumerate(self.tracks):
            y = self.RULER + 3 + index * row_h
            if index % 2:
                painter.fillRect(QRectF(0, y - 2, self.width(), row_h),
                                 QColor("#1d1d21"))
            painter.setPen(QColor("#a1a1aa"))
            painter.drawText(QRectF(4, y, self.LEFT - 10, row_h - 4),
                             Qt.AlignmentFlag.AlignVCenter |
                             Qt.AlignmentFlag.AlignLeft, track.get("name", ""))
        for row, rect in self._clip_rects():
            clip = self._clip_by_row(row)
            if clip is None:
                continue
            colour = QColor(CLIP_COLOURS[clip.get("track", 0) % len(CLIP_COLOURS)])
            if clip.get("mute"):
                colour.setAlpha(90)
            painter.setPen(QPen(QColor("#f4f4f5") if row == self.selected
                                else colour.darker(140), 2))
            painter.setBrush(colour)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            if rect.width() > 18:
                painter.setPen(QPen(QColor(255, 255, 255, 150), 1))
                painter.drawLine(int(rect.left() + 4), int(rect.top() + 6),
                                 int(rect.left() + 4), int(rect.bottom() - 6))
                painter.drawLine(int(rect.right() - 4), int(rect.top() + 6),
                                 int(rect.right() - 4), int(rect.bottom() - 6))
            if rect.width() > 24:
                painter.setPen(QColor("#ffffff"))
                painter.drawText(rect.adjusted(8, 0, -6, 0),
                                 Qt.AlignmentFlag.AlignVCenter |
                                 Qt.AlignmentFlag.AlignLeft, clip.get("label", ""))
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row, part = self._hit(event.position())
            if row is not None:
                clip = self._clip_by_row(row)
                self.selected = row
                self._drag = {"row": row, "x": event.position().x(),
                              "part": part, "clip": clip,
                              "start": clip["start"],
                              "length": clip["length"],
                              "offset": clip.get("offset", 0.0),
                              "span": self.span_seconds()}
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.update()
                return
            self.selected = None
            self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag and event.buttons() & Qt.MouseButton.LeftButton:
            width = max(10, self.width() - self.LEFT - 8)
            span = max(0.1, self._drag["span"])
            delta = (event.position().x() - self._drag["x"]) / width * span
            self._apply_drag(delta)
            self.update()
            return
        _row, part = self._hit(event.position())
        if part in ("left", "right"):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif part == "move":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def _apply_drag(self, delta):
        """Move, trim from the left, or trim from the right."""
        drag = self._drag
        start, length = drag["start"], drag["length"]
        offset = drag["offset"]
        source = max(self.MIN, float(drag["clip"].get("source_length") or length))
        snap = self.SNAP
        if drag["part"] == "left":
            end = start + length
            lowest = max(0.0, start - offset)
            new_start = start + delta
            new_start = round(new_start / snap) * snap
            new_start = max(lowest, min(new_start, end - self.MIN))
            new_start = max(0.0, new_start)
            drag["clip"]["start"] = new_start
            drag["clip"]["length"] = max(self.MIN, end - new_start)
            drag["clip"]["offset"] = max(0.0, offset + (new_start - start))
        elif drag["part"] == "right":
            longest = max(self.MIN, source - offset)
            new_length = length + delta
            new_length = round(new_length / snap) * snap
            new_length = max(self.MIN, min(new_length, longest))
            drag["clip"]["length"] = new_length
        else:
            new_start = start + delta
            new_start = round(new_start / snap) * snap
            drag["clip"]["start"] = max(0.0, new_start)

    def mouseReleaseEvent(self, event):
        if self._drag and event.button() == Qt.MouseButton.LeftButton:
            drag = self._drag
            clip = drag["clip"]
            changed = (abs(clip["start"] - drag["start"]) > 0.001 or
                       abs(clip["length"] - drag["length"]) > 0.001)
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.update()
            if changed:
                self.clip_changed.emit(drag["row"], clip["start"],
                                       clip["length"],
                                       clip.get("offset", 0.0))
        super().mouseReleaseEvent(event)


class SessionDialog(QDialog):
    """Tracks and clips, and the mix they make."""

    def __init__(self, parent=None, loader=None):
        super().__init__(parent)
        self.setWindowTitle("Audio Session")
        self.resize(940, 820)
        self.loader = loader
        self.session = audio_formats.AudioSession(44100)
        self.session.add_track("Track 1")
        self.sound = None
        self.rate = 44100
        self._durations = {}
        self._track_names = {}
        root = QVBoxLayout(self)
        note = QLabel(
            "A session holds tracks, and each track holds clips of sound "
            "files. The level and the place of each one are kept in the "
            "project file. Open the mix in a sound tab when it is ready.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        time_box = QGroupBox("TIME LINE")
        time_layout = QVBoxLayout(time_box)
        self.timeline = SessionTimeline()
        self.timeline.clip_changed.connect(self._clip_changed)
        time_layout.addWidget(self.timeline)
        hint = QLabel("Drag a clip left or right to move it. The start time in "
                      "the clip table follows the drag.")
        hint.setStyleSheet("color: #a1a1aa;")
        time_layout.addWidget(hint)
        root.addWidget(time_box)

        tracks_box = QGroupBox("TRACKS")
        tracks_layout = QVBoxLayout(tracks_box)
        self.table_tracks = QTableWidget(0, 4)
        self.table_tracks.setHorizontalHeaderLabels(
            ["Name", "Level %", "Pan %", "Mute"])
        self.table_tracks.horizontalHeader().setStretchLastSection(True)
        self.table_tracks.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_tracks.setColumnWidth(0, 220)
        self.table_tracks.setColumnWidth(1, 80)
        self.table_tracks.setColumnWidth(2, 80)
        self.table_tracks.setColumnWidth(3, 60)
        self.table_tracks.itemChanged.connect(self._track_item_changed)
        tracks_layout.addWidget(self.table_tracks)
        buttons = QHBoxLayout()
        for label, slot in (("Add Track", self._add_track),
                            ("Remove Track", self._remove_track)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        tracks_layout.addLayout(buttons)
        root.addWidget(tracks_box, 1)

        clips_box = QGroupBox("CLIPS OF THE PICKED TRACK")
        clips_layout = QVBoxLayout(clips_box)
        self.table_clips = QTableWidget(0, 5)
        self.table_clips.setHorizontalHeaderLabels(
            ["Track", "File", "Start s", "Length s", "Gain %"])
        self.table_clips.horizontalHeader().setStretchLastSection(True)
        self.table_clips.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_clips.setColumnWidth(0, 110)
        self.table_clips.setColumnWidth(1, 300)
        self.table_clips.setColumnWidth(2, 70)
        self.table_clips.setColumnWidth(3, 80)
        self.table_clips.setColumnWidth(4, 70)
        self.table_clips.itemChanged.connect(self._refresh_timeline)
        clips_layout.addWidget(self.table_clips)
        clip_buttons = QHBoxLayout()
        for label, slot in (("Add Clip...", self._add_clip),
                            ("Remove Clip", self._remove_clip),
                            ("Export Stems...", self._export_stems)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            clip_buttons.addWidget(button)
        clip_buttons.addStretch(1)
        clips_layout.addLayout(clip_buttons)
        root.addWidget(clips_box, 1)

        project = QHBoxLayout()
        for label, slot in (("Open Project...", self._open_project),
                            ("Save Project...", self._save_project)):
            button = QPushButton(label)
            button.clicked.connect(slot)
            project.addWidget(button)
        project.addStretch(1)
        root.addLayout(project)

        box = QDialogButtonBox()
        box.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        mix = box.addButton("Open the Mix", QDialogButtonBox.ButtonRole.AcceptRole)
        mix.setObjectName("primary")
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        root.addWidget(box)
        self._fill()

    # --- tables ---------------------------------------------------------
    def _add_track(self, name=""):
        if not name:
            name = "Track %d" % (self.table_tracks.rowCount() + 1)
        used = {self.table_tracks.item(row, 0).text()
                for row in range(self.table_tracks.rowCount())
                if self.table_tracks.item(row, 0)}
        base = name
        count = 2
        while name in used:
            name = "%s %d" % (base, count)
            count += 1
        row = self.table_tracks.rowCount()
        self.table_tracks.insertRow(row)
        self.table_tracks.setItem(row, 0, QTableWidgetItem(name))
        self.table_tracks.setItem(row, 1, QTableWidgetItem("100"))
        self.table_tracks.setItem(row, 2, QTableWidgetItem("0"))
        mute = QTableWidgetItem("")
        mute.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        mute.setCheckState(Qt.CheckState.Unchecked)
        self.table_tracks.setItem(row, 3, mute)
        self._track_names[row] = name
        self._fill_clips()
        self._refresh_timeline()
        return name

    def _remove_track(self):
        row = self.table_tracks.currentRow()
        if row < 0:
            row = self.table_tracks.rowCount() - 1
        if row < 0:
            return
        removed = self.table_tracks.item(row, 0).text()
        self.table_tracks.removeRow(row)
        for index in range(self.table_clips.rowCount() - 1, -1, -1):
            if self.table_clips.item(index, 0).text() == removed:
                self.table_clips.removeRow(index)
        self._fill_clips()
        self._track_names = {
            index: (self.table_tracks.item(index, 0).text()
                    if self.table_tracks.item(index, 0) else "")
            for index in range(self.table_tracks.rowCount())}
        self._refresh_timeline()

    def _current_track(self):
        row = self.table_tracks.currentRow()
        if row < 0 and self.table_tracks.rowCount():
            row = 0
        if row < 0:
            return ""
        return self.table_tracks.item(row, 0).text()

    def _add_clip(self):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Add a clip", "",
                                              AUDIO_FILTER)
        if not path:
            return
        name = self._current_track()
        if not name:
            name = self._add_track()
        row = self.table_clips.rowCount()
        self.table_clips.insertRow(row)
        track_item = QTableWidgetItem(name)
        track_item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                            Qt.ItemFlag.ItemIsSelectable)
        track_item.setData(Qt.ItemDataRole.UserRole, path)
        file_item = QTableWidgetItem(os.path.basename(path))
        file_item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                           Qt.ItemFlag.ItemIsSelectable)
        file_item.setData(Qt.ItemDataRole.UserRole, path)
        file_item.setToolTip(path)
        self.table_clips.setItem(row, 0, track_item)
        self.table_clips.setItem(row, 1, file_item)
        start = 0.0
        for index in range(self.table_clips.rowCount()):
            if index == row:
                continue
            if self.table_clips.item(index, 0).text() != name:
                continue
            try:
                start = max(start, float(self.table_clips.item(index, 2).text()))
            except (TypeError, ValueError):
                continue
        self.table_clips.setItem(row, 2, QTableWidgetItem("%.2f" % start))
        length = ""
        if self.loader is not None:
            length = "%.2f" % self._clip_length(file_item)
        length_item = QTableWidgetItem(length)
        length_item.setData(Qt.ItemDataRole.UserRole, 0.0)
        self.table_clips.setItem(row, 3, length_item)
        self.table_clips.setItem(row, 4, QTableWidgetItem("100"))
        self._refresh_timeline()

    def _remove_clip(self):
        row = self.table_clips.currentRow()
        if row < 0:
            row = self.table_clips.rowCount() - 1
        if row >= 0:
            self.table_clips.removeRow(row)
            self._refresh_timeline()

    def _fill_clips(self):
        """Drop clip rows that lost their track."""
        names = {self.table_tracks.item(row, 0).text()
                 for row in range(self.table_tracks.rowCount())}
        for index in range(self.table_clips.rowCount() - 1, -1, -1):
            if self.table_clips.item(index, 0).text() not in names:
                self.table_clips.removeRow(index)

    def _fill(self):
        self.table_tracks.blockSignals(True)
        self.table_clips.blockSignals(True)
        self._track_names = {}
        self.table_tracks.setRowCount(0)
        self.table_clips.setRowCount(0)
        for track in self.session.tracks:
            row = self.table_tracks.rowCount()
            self.table_tracks.insertRow(row)
            self.table_tracks.setItem(row, 0, QTableWidgetItem(track.name))
            self.table_tracks.setItem(row, 1,
                                      QTableWidgetItem("%d" % round(track.gain * 100)))
            self.table_tracks.setItem(row, 2,
                                      QTableWidgetItem("%d" % round(track.pan * 100)))
            mute = QTableWidgetItem("")
            mute.setFlags(Qt.ItemFlag.ItemIsUserCheckable |
                          Qt.ItemFlag.ItemIsEnabled)
            mute.setCheckState(Qt.CheckState.Checked if track.mute
                               else Qt.CheckState.Unchecked)
            self.table_tracks.setItem(row, 3, mute)
            self._track_names[row] = track.name
            for clip in track.clips:
                index = self.table_clips.rowCount()
                self.table_clips.insertRow(index)
                track_item = QTableWidgetItem(track.name)
                track_item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                                    Qt.ItemFlag.ItemIsSelectable)
                track_item.setData(Qt.ItemDataRole.UserRole, clip.source)
                file_item = QTableWidgetItem(os.path.basename(clip.source))
                file_item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                                   Qt.ItemFlag.ItemIsSelectable)
                file_item.setData(Qt.ItemDataRole.UserRole, clip.source)
                file_item.setToolTip(clip.source)
                self.table_clips.setItem(index, 0, track_item)
                self.table_clips.setItem(index, 1, file_item)
                self.table_clips.setItem(index, 2,
                                         QTableWidgetItem("%.2f" % clip.start))
                length_item = QTableWidgetItem(
                    "" if clip.length is None else "%.2f" % clip.length)
                length_item.setData(Qt.ItemDataRole.UserRole, clip.offset)
                self.table_clips.setItem(index, 3, length_item)
                self.table_clips.setItem(index, 4,
                                         QTableWidgetItem("%d" % round(clip.gain * 100)))
        self.table_tracks.blockSignals(False)
        self.table_clips.blockSignals(False)
        self._refresh_timeline()

    # --- the time line --------------------------------------------------
    def _track_item_changed(self, item):
        if item is None:
            return
        if item.column() == 0:
            self._rename_track(item)
        elif item.column() == 3:
            self._refresh_timeline()

    def _rename_track(self, item):
        """A track changed its name: its clips go with it."""
        row = item.row()
        old = self._track_names.get(row, "")
        name = item.text().strip() or old or "Track"
        used = {(self.table_tracks.item(index, 0).text()
                 if self.table_tracks.item(index, 0) else "")
                for index in range(self.table_tracks.rowCount())
                if index != row}
        base = name
        count = 2
        while name in used:
            name = "%s %d" % (base, count)
            count += 1
        self.table_tracks.blockSignals(True)
        if item.text() != name:
            item.setText(name)
        self.table_tracks.blockSignals(False)
        self._track_names[row] = name
        if old and old != name:
            self.table_clips.blockSignals(True)
            for index in range(self.table_clips.rowCount()):
                clip_item = self.table_clips.item(index, 0)
                if clip_item is not None and clip_item.text() == old:
                    clip_item.setText(name)
            self.table_clips.blockSignals(False)
        self._refresh_timeline()

    def _clip_length(self, file_item):
        """The length of a clip's sound file, or three seconds when unknown."""
        path = None
        if file_item is not None:
            path = (file_item.data(Qt.ItemDataRole.UserRole) or
                    file_item.toolTip())
        if not path:
            return 3.0
        if path in self._durations:
            return self._durations[path]
        length = 3.0
        if self.loader is not None:
            try:
                data, rate = self.loader(path)
                length = max(0.2, len(data) / float(rate))
            except Exception:
                length = 3.0
        self._durations[path] = length
        return length

    def _refresh_timeline(self, *_args):
        """Draw the table as clips on the time line."""
        if not hasattr(self, "timeline"):
            return
        names = []
        muted = []
        for row in range(self.table_tracks.rowCount()):
            item = self.table_tracks.item(row, 0)
            names.append((item.text() if item else "") or "Track")
            mute_item = self.table_tracks.item(row, 3)
            muted.append(bool(mute_item and
                              mute_item.checkState() == Qt.CheckState.Checked))
        tracks = [{"name": name, "clips": []} for name in names]
        by_name = {name: index for index, name in enumerate(names)}
        for row in range(self.table_clips.rowCount()):
            track_item = self.table_clips.item(row, 0)
            file_item = self.table_clips.item(row, 1)
            if not track_item or not file_item:
                continue
            index = by_name.get(track_item.text())
            if index is None:
                continue
            try:
                start = max(0.0, float(self.table_clips.item(row, 2).text()))
            except (TypeError, ValueError, AttributeError):
                start = 0.0
            length_item = self.table_clips.item(row, 3)
            text = length_item.text().strip() if length_item else ""
            offset = 0.0
            if length_item is not None:
                try:
                    offset = max(0.0, float(
                        length_item.data(Qt.ItemDataRole.UserRole) or 0.0))
                except (TypeError, ValueError):
                    offset = 0.0
            source_length = self._clip_length(file_item)
            if text:
                try:
                    length = max(self.timeline.MIN, float(text))
                except ValueError:
                    length = max(self.timeline.MIN, source_length - offset)
            else:
                length = max(self.timeline.MIN, source_length - offset)
            tracks[index]["clips"].append({
                "row": row, "start": start, "length": length,
                "offset": offset, "source_length": source_length,
                "label": file_item.text(), "track": index,
                "mute": muted[index],
            })
        self.timeline.set_data(tracks)

    def _clip_changed(self, row, start, length, offset):
        """A clip was dragged: write its new place and length into the table."""
        start_item = self.table_clips.item(row, 2)
        length_item = self.table_clips.item(row, 3)
        if start_item is None or length_item is None:
            return
        self.table_clips.blockSignals(True)
        start_item.setText("%.2f" % max(0.0, float(start)))
        length_item.setText("%.2f" % max(self.timeline.MIN, float(length)))
        length_item.setData(Qt.ItemDataRole.UserRole, max(0.0, float(offset)))
        self.table_clips.blockSignals(False)
        self._refresh_timeline()

    def _session_from_tables(self):
        tracks = []
        for row in range(self.table_tracks.rowCount()):
            name = (self.table_tracks.item(row, 0).text().strip()
                    if self.table_tracks.item(row, 0) else "") or "Track"
            try:
                gain = float(self.table_tracks.item(row, 1).text()) / 100.0
            except (TypeError, ValueError, AttributeError):
                gain = 1.0
            try:
                pan = float(self.table_tracks.item(row, 2).text()) / 100.0
            except (TypeError, ValueError, AttributeError):
                pan = 0.0
            mute_item = self.table_tracks.item(row, 3)
            mute = bool(mute_item and mute_item.checkState() == Qt.CheckState.Checked)
            tracks.append(audio_formats.AudioTrack(name, gain, pan, mute))
        by_name = {track.name: track for track in tracks}
        for row in range(self.table_clips.rowCount()):
            track_item = self.table_clips.item(row, 0)
            file_item = self.table_clips.item(row, 1)
            if not track_item or not file_item:
                continue
            track = by_name.get(track_item.text()) or (tracks[0] if tracks else None)
            if track is None:
                continue
            source = file_item.data(Qt.ItemDataRole.UserRole) or file_item.toolTip()
            if not source:
                continue
            try:
                start = max(0.0, float(self.table_clips.item(row, 2).text()))
            except (TypeError, ValueError, AttributeError):
                start = 0.0
            length = None
            text = self.table_clips.item(row, 3).text().strip() \
                if self.table_clips.item(row, 3) else ""
            if text:
                try:
                    length = max(0.0, float(text))
                except ValueError:
                    length = None
            try:
                gain = float(self.table_clips.item(row, 4).text()) / 100.0
            except (TypeError, ValueError, AttributeError):
                gain = 1.0
            offset = 0.0
            length_item = self.table_clips.item(row, 3)
            if length_item is not None:
                try:
                    offset = max(0.0, float(
                        length_item.data(Qt.ItemDataRole.UserRole) or 0.0))
                except (TypeError, ValueError):
                    offset = 0.0
            track.clips.append(audio_formats.AudioClip(
                source, start, offset, length, gain))
        return audio_formats.AudioSession(self.session.rate, tracks)

    # --- actions --------------------------------------------------------
    def _export_stems(self):
        folder = QFileDialog.getExistingDirectory(self, "Where to put the stems", "")
        if not folder:
            return
        try:
            session = self._session_from_tables()
            paths = session.stems(folder, self.loader)
        except Exception as exc:
            QMessageBox.critical(self, "Export stems",
                                 "The stems were not written:\n%s" % exc)
            return
        QMessageBox.information(
            self, "Export stems",
            "Wrote %d file(s) to:\n%s" % (len(paths), folder))

    def _open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open an audio session", "",
            "Audio session (*.ompa);;All Files (*)")
        if not path:
            return
        try:
            self.session = audio_formats.AudioSession.load(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open a session",
                                 "The session was not read:\n%s" % exc)
            return
        self._fill()

    def _save_project(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the session",
            os.path.join(os.path.expanduser("~"), "omnipixel_session.ompa"),
            "Audio session (*.ompa)")
        if not path:
            return
        if not path.lower().endswith(".ompa"):
            path += ".ompa"
        try:
            self._session_from_tables().save(path)
        except Exception as exc:
            QMessageBox.critical(self, "Save a session",
                                 "The session was not written:\n%s" % exc)

    def accept(self):
        try:
            self.session = self._session_from_tables()
            if not any(track.clips for track in self.session.tracks):
                QMessageBox.information(self, "Audio Session",
                                        "Add at least one clip first.")
                return
            self.sound, self.rate = self.session.render(self.loader)
        except Exception as exc:
            QMessageBox.critical(self, "Audio Session", str(exc))
            return
        super().accept()


def _seconds(text):
    """Seconds from a number or from a time like 1:23.5."""
    text = str(text or "").strip()
    if not text:
        return 0.0
    if ":" in text:
        parts = text.split(":")
        try:
            value = 0.0
            for part in parts:
                value = value * 60.0 + float(part)
            return max(0.0, value)
        except ValueError:
            return 0.0
    try:
        return max(0.0, float(text))
    except ValueError:
        return 0.0


def _clock(seconds):
    seconds = max(0.0, float(seconds))
    return "%d:%05.2f" % (int(seconds // 60), seconds - int(seconds // 60) * 60)


class PublishAudioDialog(QDialog):
    """Tags, chapters, a cover and a feed for one sound."""

    FORMATS = [("M4B audiobook", ".m4b", "m4b"),
               ("MP3", ".mp3", "mp3"),
               ("M4A (AAC)", ".m4a", "m4a"),
               ("FLAC (lossless)", ".flac", "flac")]

    def __init__(self, parent=None, playhead=0.0, chapters=None, title=""):
        super().__init__(parent)
        self.setWindowTitle("Publish a Podcast or an Audiobook")
        self.resize(720, 620)
        self.playhead = max(0.0, float(playhead))
        root = QVBoxLayout(self)
        note = QLabel(
            "Write the sound with its tags and chapters. An M4B file keeps "
            "the chapters and plays in audiobook apps. A podcast feed is a "
            "small XML file that points at the episode and its cover.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a1a1aa;")
        root.addWidget(note)

        form = QFormLayout()
        self.edit_title = QLineEdit(title or "Episode 1")
        self.edit_artist = QLineEdit("")
        self.edit_album = QLineEdit("")
        self.edit_comment = QLineEdit("")
        form.addRow("Title:", self.edit_title)
        form.addRow("Author or artist:", self.edit_artist)
        form.addRow("Album or show:", self.edit_album)
        form.addRow("Description:", self.edit_comment)
        self.combo_format = QComboBox()
        for label, _ext, _kind in self.FORMATS:
            self.combo_format.addItem(label)
        self.combo_format.currentTextChanged.connect(self._format_changed)
        form.addRow("File type:", self.combo_format)
        self.combo_bitrate = QComboBox()
        self.combo_bitrate.addItems(["128k", "160k", "192k", "256k", "320k"])
        self.combo_bitrate.setCurrentText("192k")
        form.addRow("Quality:", self.combo_bitrate)
        cover_row = QHBoxLayout()
        self.edit_cover = QLineEdit("")
        browse_cover = QPushButton("Choose...")
        browse_cover.clicked.connect(self._choose_cover)
        cover_row.addWidget(self.edit_cover, 1)
        cover_row.addWidget(browse_cover)
        form.addRow("Cover picture:", cover_row)
        out_row = QHBoxLayout()
        self.edit_path = QLineEdit("")
        browse_out = QPushButton("Choose...")
        browse_out.clicked.connect(self._choose_output)
        out_row.addWidget(self.edit_path, 1)
        out_row.addWidget(browse_out)
        form.addRow("Write the sound to:", out_row)
        root.addLayout(form)

        chapters_box = QGroupBox("CHAPTERS")
        chapters_layout = QVBoxLayout(chapters_box)
        self.table_chapters = QTableWidget(0, 2)
        self.table_chapters.setHorizontalHeaderLabels(["Time", "Title"])
        self.table_chapters.horizontalHeader().setStretchLastSection(True)
        self.table_chapters.setColumnWidth(0, 110)
        chapters_layout.addWidget(self.table_chapters)
        chapter_row = QHBoxLayout()
        self.edit_chapter = QLineEdit("")
        self.edit_chapter.setPlaceholderText("Chapter title")
        add_here = QPushButton("Add at the Playhead")
        add_here.clicked.connect(self._add_here)
        add_row = QPushButton("Add")
        add_row.clicked.connect(self._add_chapter)
        remove = QPushButton("Remove")
        remove.clicked.connect(self._remove_chapter)
        chapter_row.addWidget(self.edit_chapter, 1)
        chapter_row.addWidget(add_here)
        chapter_row.addWidget(add_row)
        chapter_row.addWidget(remove)
        chapters_layout.addLayout(chapter_row)
        root.addWidget(chapters_box, 1)

        feed_box = QGroupBox("PODCAST FEED")
        feed_layout = QFormLayout(feed_box)
        self.check_rss = QCheckBox("Also write an RSS feed for the episode")
        feed_layout.addRow("", self.check_rss)
        self.edit_feed_title = QLineEdit("My Podcast")
        self.edit_feed_link = QLineEdit("")
        self.edit_feed_author = QLineEdit("")
        self.edit_feed_cover = QLineEdit("")
        feed_path_row = QHBoxLayout()
        self.edit_feed_path = QLineEdit("")
        browse_feed = QPushButton("Choose...")
        browse_feed.clicked.connect(self._choose_feed)
        feed_path_row.addWidget(self.edit_feed_path, 1)
        feed_path_row.addWidget(browse_feed)
        feed_layout.addRow("Show title:", self.edit_feed_title)
        feed_layout.addRow("Show link:", self.edit_feed_link)
        feed_layout.addRow("Show author:", self.edit_feed_author)
        feed_layout.addRow("Cover address:", self.edit_feed_cover)
        feed_layout.addRow("Feed file:", feed_path_row)
        root.addWidget(feed_box)

        box = QDialogButtonBox()
        box.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        write = box.addButton("Write", QDialogButtonBox.ButtonRole.AcceptRole)
        write.setObjectName("primary")
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        root.addWidget(box)
        for start, name in chapters or []:
            self._add_row(float(start), str(name))
        self._format_changed(self.combo_format.currentText())

    # --- chapters -------------------------------------------------------
    def _add_row(self, start, name):
        row = self.table_chapters.rowCount()
        self.table_chapters.insertRow(row)
        self.table_chapters.setItem(row, 0, QTableWidgetItem(_clock(start)))
        self.table_chapters.setItem(row, 1, QTableWidgetItem(str(name)))

    def _add_chapter(self):
        name = self.edit_chapter.text().strip()
        if not name:
            return
        count = self.table_chapters.rowCount()
        start = 0.0
        if count:
            start = _seconds(self.table_chapters.item(count - 1, 0).text()) + 30.0
        self._add_row(start, name)
        self.edit_chapter.setText("")

    def _add_here(self):
        name = self.edit_chapter.text().strip() or "Chapter %d" % (
            self.table_chapters.rowCount() + 1)
        self._add_row(self.playhead, name)
        self.edit_chapter.setText("")

    def _remove_chapter(self):
        row = self.table_chapters.currentRow()
        if row < 0:
            row = self.table_chapters.rowCount() - 1
        if row >= 0:
            self.table_chapters.removeRow(row)

    def chapters(self):
        out = []
        for row in range(self.table_chapters.rowCount()):
            time_item = self.table_chapters.item(row, 0)
            name_item = self.table_chapters.item(row, 1)
            start = _seconds(time_item.text() if time_item else "")
            name = (name_item.text().strip() if name_item else "") or \
                "Chapter %d" % (row + 1)
            out.append((start, name))
        out.sort(key=lambda item: item[0])
        return out

    # --- files ----------------------------------------------------------
    def _format_changed(self, _text=""):
        ext = self.FORMATS[max(0, self.combo_format.currentIndex())][1]
        current = self.edit_path.text().strip()
        desired = os.path.splitext(os.path.expanduser("~/publish/" +
                                                      (self.edit_title.text()
                                                       or "episode")))[0] + ext
        if not current or os.path.splitext(current)[1].lower() != ext:
            self.edit_path.setText(desired)
        if not self.edit_feed_path.text().strip():
            self.edit_feed_path.setText(os.path.splitext(desired)[0] + ".xml")

    def _choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a cover picture", "",
            "Pictures (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)")
        if path:
            self.edit_cover.setText(path)

    def _choose_output(self):
        ext = self.FORMATS[max(0, self.combo_format.currentIndex())][1]
        path, _ = QFileDialog.getSaveFileName(
            self, "Write the sound", self.edit_path.text(),
            "Sound (*%s)" % ext)
        if path:
            self.edit_path.setText(path)

    def _choose_feed(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Write the podcast feed", self.edit_feed_path.text(),
            "RSS feed (*.xml)")
        if path:
            self.edit_feed_path.setText(path)

    def values(self):
        format_label, ext, kind = self.FORMATS[
            max(0, self.combo_format.currentIndex())]
        return {
            "title": self.edit_title.text().strip() or "Episode 1",
            "artist": self.edit_artist.text().strip(),
            "album": self.edit_album.text().strip(),
            "description": self.edit_comment.text().strip(),
            "cover": self.edit_cover.text().strip(),
            "format": format_label,
            "kind": kind,
            "ext": ext,
            "bitrate": self.combo_bitrate.currentText(),
            "path": self.edit_path.text().strip(),
            "chapters": self.chapters(),
            "rss": self.check_rss.isChecked(),
            "feed_title": self.edit_feed_title.text().strip() or "My Podcast",
            "feed_link": self.edit_feed_link.text().strip(),
            "feed_author": self.edit_feed_author.text().strip(),
            "feed_cover": self.edit_feed_cover.text().strip(),
            "feed_path": self.edit_feed_path.text().strip(),
        }

    def accept(self):
        values = self.values()
        if not values["path"]:
            QMessageBox.information(self, "Publish",
                                    "Choose where to write the sound.")
            return
        if values["rss"] and not values["feed_path"]:
            QMessageBox.information(self, "Publish",
                                    "Choose where to write the RSS feed.")
            return
        super().accept()
