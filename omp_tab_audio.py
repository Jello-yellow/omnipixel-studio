"""Audio tab: waveform editor, transport and effects."""

from omp_core.runtime import bind_live_globals, use_live_globals

bind_live_globals(globals())

from omp_core.widgets import FlowLayout  # noqa: E402


class AudioEditor(QWidget):
    """A whole sound studio in one tab: wave view, transport, tools and effects."""

    def __init__(self, app_ref=None):
        super().__init__()
        self.app = app_ref
        self.tracks = [self._blank_track("Track 1")]
        self.active = 0
        self.rate = 44100
        self.name = "Audio"
        self.linked_video = ""
        self.sel = (0, 0)
        self.channel_mode = "both"
        self.sel_tracks = []
        self._group_serial = 0
        self.playhead = 0
        self.view_start = 0
        self.view_span = 44100 * 5
        self.view_gain = 1.0
        self.undo_stack = []
        self.redo_stack = []
        self.dirty = False
        self.loop = False
        self.volume = 80
        self.export_bitrate = "192k"
        self._save_bit_depth = 16
        self._save_kind = None
        self.chapters = []
        self._player = None
        self._out = None
        self._output_devices = []
        self._play_origin = 0
        self._play_end = 0
        self._looping = False
        self._pending_seek = None
        self._play_grace = 0
        self._temp_dir = None
        self._play_file = None
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._needs_audio = []
        # The sound tools must not make the picture workspace any wider.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._build_ui()

    # --- tracks ----------------------------------------------------------
    # A tab holds one or more tracks. The tools work on the active track,
    # and the wave view draws every track as its own row. All tracks in a
    # tab share one sample rate, so the rows line up in time.
    MAX_TRACKS = 12

    def _blank_track(self, name):
        return {"name": name or "Track", "data": None, "path": None,
                "undo": [], "redo": [], "mute": False, "solo": False,
                "level": 100}

    def _track(self):
        """The track that the tools change."""
        if not self.tracks:
            self.tracks = [self._blank_track("Track 1")]
        self.active = max(0, min(int(getattr(self, "active", 0)),
                                 len(self.tracks) - 1))
        return self.tracks[self.active]

    @property
    def data(self):
        return self._track()["data"]

    @data.setter
    def data(self, value):
        self._track()["data"] = value

    @property
    def path(self):
        return self._track()["path"]

    @path.setter
    def path(self, value):
        self._track()["path"] = value

    @property
    def undo_stack(self):
        return self._track()["undo"]

    @undo_stack.setter
    def undo_stack(self, value):
        self._track()["undo"] = list(value)

    @property
    def redo_stack(self):
        return self._track()["redo"]

    @redo_stack.setter
    def redo_stack(self, value):
        self._track()["redo"] = list(value)

    def _has_sound(self):
        """True when at least one track holds samples."""
        return any(track["data"] is not None and len(track["data"])
                   for track in self.tracks)

    def timeline_frames(self):
        """The length of the longest track, in samples."""
        total = 0
        for track in self.tracks:
            if track["data"] is not None:
                total = max(total, int(len(track["data"])))
        return total

    # --- building --------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.btn_open = QPushButton("Open Sound...")
        self.btn_open.setToolTip("Open a sound file, or a video file to take its sound")
        self.btn_open.clicked.connect(lambda: self.open_file())
        self.btn_record = QPushButton("Record...")
        self.btn_record.setToolTip("Record from the microphone and put the take in this sound")
        self.btn_record.clicked.connect(self.open_record_dialog)
        self.btn_save = QPushButton("Save As...")
        self.btn_save.setToolTip("Write the whole sound to a file")
        self.btn_save.clicked.connect(self.save_as)
        self.btn_export = QPushButton("Export Selection...")
        self.btn_export.setToolTip("Write only the selected part to a file")
        self.btn_export.clicked.connect(self.export_selection)
        self.btn_studio = QPushButton("Music Studio...")
        self.btn_studio.setToolTip(
            "Open the Music Studio and put the sample in a new sound tab")
        self.btn_studio.clicked.connect(self.open_music_studio)
        self.btn_session = QPushButton("Session...")
        self.btn_session.setToolTip(
            "Open a session of tracks and clips, or open the mix in a tab")
        self.btn_session.clicked.connect(self.open_session)
        self.btn_publish = QPushButton("Publish...")
        self.btn_publish.setToolTip(
            "Write an audiobook or a podcast episode with tags, chapters and a feed")
        self.btn_publish.clicked.connect(self.publish_audio)
        self.btn_play = QPushButton("Play")
        self.btn_play.setToolTip("Play the sound (Space)")
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setToolTip("Stop the sound and keep the playhead") 
        self.btn_stop.clicked.connect(self.stop)
        self.chk_loop = QCheckBox("Loop Selection")
        self.chk_loop.setToolTip("Play the selected part again and again")
        self.chk_loop.toggled.connect(self._set_loop)
        self.slider_rate = QSlider(Qt.Orientation.Horizontal)
        self.slider_rate.setRange(25, 200)
        self.slider_rate.setSingleStep(5)
        self.slider_rate.setPageStep(25)
        self.slider_rate.setValue(100)
        self.slider_rate.setFixedWidth(110)
        self.slider_rate.setToolTip("Play faster or slower without changing the "
                                    "pitch. 100 is normal speed.")
        self.slider_rate.valueChanged.connect(self._set_playback_rate)
        self.lbl_rate = QLabel("1.00x")
        self.lbl_rate.setStyleSheet("color: #a1a1aa; font-family: Consolas;")
        self.lbl_rate.setMinimumWidth(42)
        self.lbl_rate.setToolTip("The speed the slider sets")
        self.slider_volume = QSlider(Qt.Orientation.Horizontal)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(self.volume)
        self.slider_volume.setFixedWidth(110)
        self.slider_volume.setToolTip("Playback volume")
        self.slider_volume.valueChanged.connect(self._set_volume)
        self.lbl_clock = QLabel("0:00.00 / 0:00.00")
        self.lbl_clock.setStyleSheet("color: #a1a1aa; font-family: Consolas;")
        self.lbl_clock.setMinimumWidth(150)
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.setToolTip("Undo the last sound change (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo = QPushButton("Redo")
        self.btn_redo.setToolTip("Redo the last undone change")
        self.btn_redo.clicked.connect(self.redo)
        for widget in (self.btn_open, self.btn_record, self.btn_save, self.btn_export):
            top.addWidget(widget)
        top.addSpacing(8)
        for widget in (self.btn_studio, self.btn_session, self.btn_publish,
                       self.btn_play, self.btn_stop, self.chk_loop):
            top.addWidget(widget)
        top.addWidget(QLabel("Speed:"))
        top.addWidget(self.slider_rate)
        top.addWidget(self.lbl_rate)
        top.addWidget(QLabel("Vol:"))
        top.addWidget(self.slider_volume)
        top.addWidget(self.lbl_clock)
        top.addStretch(1)
        top.addWidget(self.btn_undo)
        top.addWidget(self.btn_redo)
        root.addLayout(top)

        output_row = QHBoxLayout()
        output_row.setSpacing(4)
        output_row.addWidget(QLabel("Listen through:"))
        self.combo_output = QComboBox()
        self.combo_output.setMinimumWidth(190)
        self.combo_output.setMaximumWidth(300)
        self.combo_output.setToolTip(
            "Pick the speakers or headphones for playback. The list is read "
            "again each time an audio tab opens.")
        self.refresh_output_devices()
        self.combo_output.currentIndexChanged.connect(self._output_changed)
        output_row.addWidget(self.combo_output)
        output_row.addStretch(1)
        root.addLayout(output_row)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(4)
        self.btn_all = QPushButton("Select All")
        self.btn_all.clicked.connect(self.select_all)
        self.btn_none = QPushButton("Clear Selection")
        self.btn_none.clicked.connect(self.clear_selection)
        self.btn_cut = QPushButton("Cut")
        self.btn_cut.setToolTip("Take the selection out and keep it (Ctrl+X)")
        self.btn_cut.clicked.connect(self.cut)
        self.btn_copy = QPushButton("Copy")
        self.btn_copy.clicked.connect(self.copy)
        self.btn_paste = QPushButton("Paste")
        self.btn_paste.setToolTip("Put the copied sound at the playhead (Ctrl+V)")
        self.btn_paste.clicked.connect(self.paste)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Remove the selected sound (Delete)")
        self.btn_delete.clicked.connect(self.delete_selection)
        self.btn_trim = QPushButton("Trim to Selection")
        self.btn_trim.clicked.connect(self.trim_to_selection)
        self.btn_zero = QPushButton("Silence")
        self.btn_zero.setToolTip("Make the selected sound quiet")
        self.btn_zero.clicked.connect(self.silence)
        self.btn_loud = QPushButton("Normalize")
        self.btn_loud.setToolTip("Make the loudest peak near the top without clipping")
        self.btn_loud.clicked.connect(self.normalize)
        self.btn_reverse = QPushButton("Reverse")
        self.btn_reverse.clicked.connect(self.reverse)
        self.btn_invert = QPushButton("Invert Phase")
        self.btn_invert.setToolTip("Turn the wave upside down")
        self.btn_invert.clicked.connect(self.invert)
        for widget in (self.btn_all, self.btn_none):
            edit_row.addWidget(widget)
        edit_row.addSpacing(8)
        for widget in (self.btn_cut, self.btn_copy, self.btn_paste, self.btn_delete):
            edit_row.addWidget(widget)
        edit_row.addSpacing(8)
        for widget in (self.btn_trim, self.btn_zero, self.btn_loud,
                       self.btn_reverse, self.btn_invert):
            edit_row.addWidget(widget)
        edit_row.addStretch(1)
        root.addLayout(edit_row)

        body = QHBoxLayout()
        body.setSpacing(6)
        self.tool_panel = self._build_tool_panel()
        body.addWidget(self.tool_panel)

        center = QVBoxLayout()
        center.setSpacing(3)
        center.addWidget(self._build_track_panel())
        self.wave = AudioWaveform(self)
        center.addWidget(self.wave, stretch=1)
        self.scroll_wave = QScrollBar(Qt.Orientation.Horizontal)
        self.scroll_wave.setToolTip("Move the view along the whole sound")
        self.scroll_wave.valueChanged.connect(self._scroll_wave_moved)
        center.addWidget(self.scroll_wave)
        self.lbl_hint = QLabel("Drag on the wave to select part of the sound. "
                               "Click to move the playhead. Wheel to zoom.")
        self.lbl_hint.setStyleSheet("color: #71717a; font-size: 11px;")
        center.addWidget(self.lbl_hint)
        self.status = QLabel("Open a sound file to start.")
        self.status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        center.addWidget(self.status)
        body.addLayout(center, stretch=1)

        self.effect_panel = self._build_effect_panel()
        body.addWidget(self.effect_panel)
        root.addLayout(body, stretch=1)
        self._needs_audio += [self.btn_save, self.btn_export, self.btn_publish,
                              self.btn_play, self.btn_stop,
                              self.btn_cut, self.btn_copy, self.btn_paste, self.btn_delete,
                              self.btn_trim, self.btn_zero, self.btn_loud,
                              self.btn_reverse, self.btn_invert]
        self._fill_tracks()
        self._sync_buttons()

    def _build_track_panel(self):
        """The track buttons: new, add, copy, remove, move, mix and stems."""
        box = QGroupBox("TRACKS")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(3)
        box.setToolTip(
            "Click a track in the wave to work on its sound. Right-click a "
            "track to rename it, set its level, mute it or solo it. "
            "Highlight several tracks and right click to remove them together.")

        row = QHBoxLayout()
        row.setSpacing(4)
        self.btn_track_new = QPushButton("New Track")
        self.btn_track_new.setToolTip(
            "Add an empty track, ready for a recording or a paste")
        self.btn_track_new.clicked.connect(self.new_track)
        self.btn_track_add = QPushButton("Add Files...")
        self.btn_track_add.setToolTip(
            "Add one or more sound files to this tab, one track for each")
        self.btn_track_add.clicked.connect(self.add_tracks_from_files)
        self.btn_track_copy = QPushButton("Duplicate")
        self.btn_track_copy.setToolTip("Add a copy of the active track")
        self.btn_track_copy.clicked.connect(self.duplicate_track)
        self.btn_track_del = QPushButton("Remove")
        self.btn_track_del.setToolTip("Take the active track out of the tab")
        self.btn_track_del.clicked.connect(self.remove_track)
        self.btn_track_up = QPushButton("Up")
        self.btn_track_up.setToolTip("Move the active track up the list")
        self.btn_track_up.clicked.connect(lambda: self.move_track(-1))
        self.btn_track_down = QPushButton("Down")
        self.btn_track_down.setToolTip("Move the active track down the list")
        self.btn_track_down.clicked.connect(lambda: self.move_track(1))
        self.btn_track_mix = QPushButton("Mix Down")
        self.btn_track_mix.setToolTip(
            "Add every track that is on together as one new track")
        self.btn_track_mix.clicked.connect(self.mix_down)
        self.btn_track_stems = QPushButton("Export Stems...")
        self.btn_track_stems.setToolTip("Write one WAV file for each track")
        self.btn_track_stems.clicked.connect(self.export_stems)
        self._track_buttons = [self.btn_track_new, self.btn_track_add,
                               self.btn_track_copy, self.btn_track_del,
                               self.btn_track_up, self.btn_track_down,
                               self.btn_track_mix, self.btn_track_stems]
        rows = FlowLayout()
        outer.addLayout(rows)
        for widget in self._track_buttons:
            rows.addWidget(widget)
        return box

    def _build_tool_panel(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(196)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(2, 2, 2, 2)
        column.setSpacing(6)

        selection = QGroupBox("SELECTION")
        sel_box = QVBoxLayout(selection)
        btn_all = QPushButton("Select All")
        btn_all.clicked.connect(self.select_all)
        btn_none = QPushButton("Clear Selection")
        btn_none.clicked.connect(self.clear_selection)
        btn_start = QPushButton("Playhead to Start")
        btn_start.clicked.connect(lambda: self.set_playhead(0))
        btn_end = QPushButton("Playhead to End")
        btn_end.clicked.connect(lambda: self.set_playhead(self._frames() - 1))
        for widget in (btn_all, btn_none, btn_start, btn_end):
            sel_box.addWidget(widget)
        sel_box.addWidget(QLabel("Select the time:\n"))
        self.spin_seconds = QDoubleSpinBox()
        self.spin_seconds.setRange(0.01, 3600.0)
        self.spin_seconds.setDecimals(2)
        self.spin_seconds.setValue(1.0)
        self.spin_seconds.setSuffix(" s")
        self.spin_seconds.setToolTip("Length of a timed selection or fade")
        btn_span = QPushButton("Select This Length")
        btn_span.setToolTip("Select the length above, starting at the playhead")
        btn_span.clicked.connect(self.select_seconds)
        sel_box.addWidget(self.spin_seconds)
        sel_box.addWidget(btn_span)
        column.addWidget(selection)

        edit = QGroupBox("EDIT")
        edit_box = QVBoxLayout(edit)
        self.btn_insert = QPushButton("Insert 1 s Silence")
        self.btn_insert.clicked.connect(self.insert_silence)
        self.btn_mono = QPushButton("Downmix to Mono")
        self.btn_mono.clicked.connect(self.downmix_mono)
        self.btn_stereo = QPushButton("Make Stereo")
        self.btn_stereo.setToolTip("Copy a mono sound to the left and right channels")
        self.btn_stereo.clicked.connect(self.make_stereo)
        for widget in (self.btn_insert, self.btn_mono, self.btn_stereo):
            edit_box.addWidget(widget)
        edit_box.addWidget(QLabel("Edit channel:"))
        self.channel_buttons = {}
        chan_row = QHBoxLayout()
        chan_row.setSpacing(3)
        for label, mode in (("Both", "both"), ("Left", "left"),
                            ("Right", "right")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setToolTip({
                "both": "Edit the left and right channels together",
                "left": "Edit only the left channel",
                "right": "Edit only the right channel",
            }[mode])
            button.clicked.connect(
                lambda _checked=False, wanted=mode:
                self.set_channel_mode(wanted))
            chan_row.addWidget(button)
            self.channel_buttons[mode] = button
        edit_box.addLayout(chan_row)
        column.addWidget(edit)

        view = QGroupBox("VIEW")
        view_box = QVBoxLayout(view)
        btn_zin = QPushButton("Zoom In")
        btn_zin.clicked.connect(lambda: self.zoom_by(1 / 1.6))
        btn_zout = QPushButton("Zoom Out")
        btn_zout.clicked.connect(lambda: self.zoom_by(1.6))
        btn_fit = QPushButton("Fit the Whole Sound")
        btn_fit.clicked.connect(self.fit_view)
        self.lbl_gain = QLabel("Wave size: 100%")
        self.slider_gain = QSlider(Qt.Orientation.Horizontal)
        self.slider_gain.setRange(20, 400)
        self.slider_gain.setValue(100)
        self.slider_gain.setToolTip("Make the wave taller or shorter on screen")
        self.slider_gain.valueChanged.connect(self._set_view_gain)
        for widget in (btn_zin, btn_zout, btn_fit, self.lbl_gain, self.slider_gain):
            view_box.addWidget(widget)
        column.addWidget(view)
        column.addStretch(1)
        scroll.setWidget(holder)
        return scroll

    def _build_effect_panel(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(310)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(2, 2, 2, 2)
        column.setSpacing(6)

        level = QGroupBox("LEVEL && FADES")
        level_box = QVBoxLayout(level)
        self.spin_gain = QDoubleSpinBox()
        self.spin_gain.setRange(-36.0, 36.0)
        self.spin_gain.setDecimals(1)
        self.spin_gain.setSuffix(" dB")
        self.spin_gain.setValue(3.0)
        self.spin_gain.setToolTip("Add or take away loudness")
        btn_gain = QPushButton("Apply Gain")
        btn_gain.clicked.connect(self.apply_gain)
        row = QHBoxLayout()
        row.addWidget(self.spin_gain)
        row.addWidget(btn_gain)
        level_box.addLayout(row)
        self.spin_fade = QDoubleSpinBox()
        self.spin_fade.setRange(0.01, 60.0)
        self.spin_fade.setDecimals(2)
        self.spin_fade.setValue(1.0)
        self.spin_fade.setSuffix(" s")
        self.spin_fade.setToolTip("Length of a fade in or a fade out")
        level_box.addWidget(self.spin_fade)
        fade_row = QHBoxLayout()
        self.btn_fade_in = QPushButton("Fade In")
        self.btn_fade_in.clicked.connect(self.fade_in)
        self.btn_fade_out = QPushButton("Fade Out")
        self.btn_fade_out.clicked.connect(self.fade_out)
        fade_row.addWidget(self.btn_fade_in)
        fade_row.addWidget(self.btn_fade_out)
        level_box.addLayout(fade_row)
        self.spin_loudness = QDoubleSpinBox()
        self.spin_loudness.setRange(-30.0, -5.0)
        self.spin_loudness.setDecimals(1)
        self.spin_loudness.setValue(-14.0)
        self.spin_loudness.setSuffix(" LUFS")
        self.spin_loudness.setToolTip("The loudness YouTube and TikTok expect: about -14 LUFS")
        btn_loudness = QPushButton("Normalize")
        btn_loudness.setToolTip("Bring the sound to this loudness, then stop the peak from clipping")
        btn_loudness.clicked.connect(self.apply_loudness)
        row = QHBoxLayout()
        row.addWidget(self.spin_loudness)
        row.addWidget(btn_loudness)
        level_box.addLayout(row)
        self.lbl_loudness = QLabel("Loudness: press Measure")
        self.lbl_loudness.setStyleSheet("color: #a1a1aa;")
        self.lbl_loudness.setWordWrap(True)
        level_box.addWidget(self.lbl_loudness)
        column.addWidget(level)

        filters = QGroupBox("FILTERS && TONE")
        filter_box = QVBoxLayout(filters)
        self.spin_low = QDoubleSpinBox()
        self.spin_low.setRange(20.0, 20000.0)
        self.spin_low.setDecimals(0)
        self.spin_low.setSingleStep(100.0)
        self.spin_low.setValue(3000.0)
        self.spin_low.setSuffix(" Hz")
        self.spin_low.setToolTip("Low-pass: keep the low notes, cut the high ones")
        btn_low = QPushButton("Low-pass")
        btn_low.clicked.connect(self.low_pass)
        row = QHBoxLayout()
        row.addWidget(self.spin_low)
        row.addWidget(btn_low)
        filter_box.addLayout(row)
        self.spin_high = QDoubleSpinBox()
        self.spin_high.setRange(20.0, 20000.0)
        self.spin_high.setDecimals(0)
        self.spin_high.setSingleStep(10.0)
        self.spin_high.setValue(80.0)
        self.spin_high.setSuffix(" Hz")
        self.spin_high.setToolTip("High-pass: cut the rumble, keep the rest")
        btn_high = QPushButton("High-pass")
        btn_high.clicked.connect(self.high_pass)
        row = QHBoxLayout()
        row.addWidget(self.spin_high)
        row.addWidget(btn_high)
        filter_box.addLayout(row)
        self.spin_bass = QDoubleSpinBox()
        self.spin_bass.setRange(-24.0, 24.0)
        self.spin_bass.setDecimals(1)
        self.spin_bass.setSuffix(" dB")
        self.spin_bass.setValue(3.0)
        self.spin_bass.setToolTip("Bass amount")
        btn_bass = QPushButton("Bass")
        btn_bass.clicked.connect(self.bass)
        row = QHBoxLayout()
        row.addWidget(self.spin_bass)
        row.addWidget(btn_bass)
        filter_box.addLayout(row)
        self.spin_treble = QDoubleSpinBox()
        self.spin_treble.setRange(-24.0, 24.0)
        self.spin_treble.setDecimals(1)
        self.spin_treble.setSuffix(" dB")
        self.spin_treble.setValue(3.0)
        self.spin_treble.setToolTip("Treble amount")
        btn_treble = QPushButton("Treble")
        btn_treble.clicked.connect(self.treble)
        row = QHBoxLayout()
        row.addWidget(self.spin_treble)
        row.addWidget(btn_treble)
        filter_box.addLayout(row)
        column.addWidget(filters)

        dynamics = QGroupBox("DYNAMICS && SPACE")
        dyn_box = QVBoxLayout(dynamics)
        self.spin_gate = QDoubleSpinBox()
        self.spin_gate.setRange(-80.0, 0.0)
        self.spin_gate.setDecimals(0)
        self.spin_gate.setSuffix(" dB")
        self.spin_gate.setValue(-45.0)
        self.spin_gate.setToolTip("Quiet parts under this level become silent")
        btn_gate = QPushButton("Noise Gate")
        btn_gate.clicked.connect(self.noise_gate)
        row = QHBoxLayout()
        row.addWidget(self.spin_gate)
        row.addWidget(btn_gate)
        dyn_box.addLayout(row)
        self.spin_threshold = QDoubleSpinBox()
        self.spin_threshold.setRange(-60.0, 0.0)
        self.spin_threshold.setDecimals(0)
        self.spin_threshold.setSuffix(" dB")
        self.spin_threshold.setValue(-24.0)
        self.spin_threshold.setToolTip("Compressor: the level where it starts to work")
        self.spin_ratio = QDoubleSpinBox()
        self.spin_ratio.setRange(1.0, 20.0)
        self.spin_ratio.setDecimals(1)
        self.spin_ratio.setValue(4.0)
        self.spin_ratio.setToolTip("Compressor: how hard it holds the loud parts")
        row = QHBoxLayout()
        row.addWidget(self.spin_threshold)
        row.addWidget(self.spin_ratio)
        self.btn_compress = QPushButton("Compress")
        self.btn_compress.clicked.connect(self.compress)
        row.addWidget(self.btn_compress)
        dyn_box.addLayout(row)
        self.spin_delay = QDoubleSpinBox()
        self.spin_delay.setRange(30.0, 2000.0)
        self.spin_delay.setDecimals(0)
        self.spin_delay.setSingleStep(10.0)
        self.spin_delay.setSuffix(" ms")
        self.spin_delay.setValue(320.0)
        self.spin_delay.setToolTip("Echo: the time between the repeats")
        self.spin_feedback = QDoubleSpinBox()
        self.spin_feedback.setRange(0.0, 90.0)
        self.spin_feedback.setDecimals(0)
        self.spin_feedback.setSuffix(" %")
        self.spin_feedback.setValue(35.0)
        self.spin_feedback.setToolTip("Echo: how much of each repeat comes back")
        self.btn_echo = QPushButton("Echo")
        self.btn_echo.clicked.connect(self.echo)
        row = QHBoxLayout()
        row.addWidget(self.spin_delay)
        row.addWidget(self.spin_feedback)
        row.addWidget(self.btn_echo)
        dyn_box.addLayout(row)
        self.spin_reverb = QDoubleSpinBox()
        self.spin_reverb.setRange(0.0, 100.0)
        self.spin_reverb.setDecimals(0)
        self.spin_reverb.setSuffix(" %")
        self.spin_reverb.setValue(25.0)
        self.spin_reverb.setToolTip("Reverb mix")
        self.btn_reverb = QPushButton("Reverb")
        self.btn_reverb.clicked.connect(self.reverb)
        row = QHBoxLayout()
        row.addWidget(self.spin_reverb)
        row.addWidget(self.btn_reverb)
        dyn_box.addLayout(row)
        column.addWidget(dynamics)

        creator = QGroupBox("CREATOR TOOLS")
        creator_box = QVBoxLayout(creator)
        btn_music = QPushButton("Music Bed...")
        btn_music.setToolTip("Put music under this sound and duck it when the voice is loud")
        btn_music.clicked.connect(self.open_music_bed)
        btn_mix = QPushButton("Mix Tracks...")
        btn_mix.setToolTip("Mix several sounds with a level for each one")
        btn_mix.clicked.connect(self.open_mix_tracks)
        btn_measure = QPushButton("Measure Loudness")
        btn_measure.clicked.connect(self.measure_current_loudness)
        btn_clean = QPushButton("Clean Up Voice")
        btn_clean.setToolTip(
            "One pass for a voice: cut rumble, close the noise gate, "
            "compress the loud parts and set the level to about -14 LUFS")
        btn_clean.clicked.connect(self.clean_voice)
        btn_effects = QPushButton("Sound Effects...")
        btn_effects.setToolTip(
            "Whooshes, clicks, pops, risers and chimes that need no extra files")
        btn_effects.clicked.connect(self.open_sound_effects)
        for widget in (btn_music, btn_mix, btn_measure, btn_clean, btn_effects):
            creator_box.addWidget(widget)
        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("Export quality:"))
        self.combo_quality = QComboBox()
        for label, value in (("128 kb/s", "128k"), ("192 kb/s", "192k"),
                             ("256 kb/s", "256k"), ("320 kb/s", "320k")):
            self.combo_quality.addItem(label, value)
        self.combo_quality.setCurrentIndex(1)
        self.combo_quality.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_quality.setMinimumContentsLength(4)
        self.combo_quality.setToolTip("Bit rate for MP3, OGG and M4A exports")
        self.combo_quality.currentIndexChanged.connect(self._set_bitrate)
        quality_row.addWidget(self.combo_quality, 1)
        creator_box.addLayout(quality_row)
        column.addWidget(creator)

        speed = QGroupBox("SPEED")
        speed_box = QVBoxLayout(speed)
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.25, 4.0)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setSingleStep(0.05)
        self.spin_speed.setValue(1.25)
        self.spin_speed.setSuffix(" x")
        self.spin_speed.setToolTip("Changes the length and the pitch together")
        self.btn_speed = QPushButton("Change Speed")
        self.btn_speed.clicked.connect(self.change_speed)
        row = QHBoxLayout()
        row.addWidget(self.spin_speed)
        row.addWidget(self.btn_speed)
        speed_box.addLayout(row)
        column.addWidget(speed)

        match = QGroupBox("KEY && TEMPO MATCH")
        match_box = QVBoxLayout(match)
        self.btn_analyse = QPushButton("Analyse Sound")
        self.btn_analyse.setToolTip(
            "Find the key, the tempo and the chord of each bar of this track")
        self.btn_analyse.clicked.connect(self.analyse_sound)
        match_box.addWidget(self.btn_analyse)
        self.lbl_analyse = QLabel("Key: —   Tempo: —   Chords: —")
        self.lbl_analyse.setStyleSheet("color: #a1a1aa;")
        self.lbl_analyse.setWordWrap(True)
        match_box.addWidget(self.lbl_analyse)
        row = QHBoxLayout()
        self.spin_tempo = QSpinBox()
        self.spin_tempo.setRange(40, 240)
        self.spin_tempo.setValue(120)
        self.spin_tempo.setSuffix(" BPM")
        self.spin_tempo.setToolTip("The tempo this sound should match")
        self.btn_tempo_match = QPushButton("Stretch to Tempo")
        self.btn_tempo_match.setToolTip(
            "Make the sound faster or slower to match this tempo, and keep "
            "the pitch")
        self.btn_tempo_match.clicked.connect(
            lambda: self.stretch_to_tempo())
        row.addWidget(self.spin_tempo)
        row.addWidget(self.btn_tempo_match)
        match_box.addLayout(row)
        row = QHBoxLayout()
        self.combo_target_key = QComboBox()
        self.combo_target_key.addItems(NOTE_NAMES)
        self.combo_target_key.setToolTip("The key this sound should match")
        self.btn_key_match = QPushButton("Pitch to Key")
        self.btn_key_match.setToolTip(
            "Move the sound up or down to this key, and keep the length")
        self.btn_key_match.clicked.connect(lambda: self.pitch_to_key())
        row.addWidget(self.combo_target_key)
        row.addWidget(self.btn_key_match)
        match_box.addLayout(row)
        column.addWidget(match)

        analyzer = QGroupBox("ANALYZER")
        an_box = QVBoxLayout(analyzer)
        self.spectrum = AudioSpectrum()
        an_box.addWidget(self.spectrum)
        self.lbl_levels = QLabel("Peak: —   RMS: —")
        self.lbl_levels.setStyleSheet("color: #a1a1aa;")
        an_box.addWidget(self.lbl_levels)
        column.addWidget(analyzer)

        self.info = {}
        clip = QGroupBox("CLIP INFO")
        clip_box = QFormLayout(clip)
        for key, label in (("file", "File"), ("rate", "Sample rate"),
                           ("channels", "Channels"), ("length", "Length"),
                           ("part", "Selected")):
            value = QLabel("—")
            value.setWordWrap(True)
            value.setStyleSheet("color: #d4d4d8;")
            self.info[key] = value
            clip_box.addRow(label + ":", value)
        column.addWidget(clip)
        column.addStretch(1)
        scroll.setWidget(holder)
        self._needs_audio += [w for w in holder.findChildren(QPushButton)
                              if w not in self._needs_audio]
        return scroll

    # --- the tracks ------------------------------------------------------
    def _fill_tracks(self):
        """Keep the track buttons and the wave in step with the tracks."""
        self._sync_track_buttons()
        if hasattr(self, "wave"):
            self.wave.update()

    def _sync_track_buttons(self):
        buttons = getattr(self, "_track_buttons", None)
        if not buttons:
            return
        track = self._track()
        only_one = len(self.tracks) <= 1
        self.btn_track_copy.setEnabled(track["data"] is not None)
        self.btn_track_del.setEnabled(not only_one)
        self.btn_track_up.setEnabled(not only_one and self.active > 0)
        self.btn_track_down.setEnabled(not only_one and
                                       self.active < len(self.tracks) - 1)
        self.btn_track_mix.setEnabled(len(self.tracks) > 1)
        self.btn_track_stems.setEnabled(self._has_sound())

    def _next_track_name(self):
        used = {track["name"] for track in self.tracks}
        number = 1
        while "Track %d" % number in used:
            number += 1
        return "Track %d" % number

    def add_track(self, data=None, rate=None, path=None, name=None,
                  select=True):
        """Add a track with its own sound. Returns the index of the track."""
        if len(self.tracks) >= self.MAX_TRACKS:
            self._say(f"A tab keeps {self.MAX_TRACKS} tracks.")
            return None
        if data is not None:
            data = np.asarray(data, dtype=np.float32)
            if data.ndim == 1:
                data = data[:, None]
            if data.ndim > 2:
                data = data.reshape(data.shape[0], -1)
            rate = int(rate or self.rate)
            if not self._has_sound():
                self.rate = max(1000, int(rate))
            elif rate != self.rate:
                data = resample_audio_data(data, rate, self.rate)
            data = np.ascontiguousarray(data, dtype=np.float32)
        track = self._blank_track(name or (os.path.basename(path) if path
                                           else self._next_track_name()))
        track["data"] = data
        track["path"] = path
        self.tracks.append(track)
        if select:
            self.set_active(len(self.tracks) - 1)
        else:
            self._fill_tracks()
        self.mark_dirty(True)
        return len(self.tracks) - 1

    def set_active(self, index):
        """Work on another track in this tab."""
        if not self.tracks:
            return
        index = max(0, min(int(index), len(self.tracks) - 1))
        changed = index != self.active
        if changed:
            self.stop()
        self.active = index
        self.sel = (0, 0)
        if changed:
            self.channel_mode = "both"
            self.sel_tracks = []
        self.clamp_sel()
        self.clamp_view()
        self._fill_tracks()
        self.refresh()
        track = self.tracks[index]
        if changed:
            length = (fmt_clock(len(track["data"]) / self.rate)
                      if track["data"] is not None else "no sound yet")
            self._say(f"Track {track['name']}: {length}.")

    def new_track(self):
        """Add an empty track, ready for a recording or a paste."""
        index = self.add_track(None, None, None, None, select=True)
        if index is None:
            return None
        self._say("Empty track %d is ready. Record into it, or paste a sound."
                  % (index + 1))
        return index

    def add_tracks_from_files(self):
        """Add one or more sound files to this tab, one track for each."""
        paths, _ = QFileDialog.getOpenFileNames(self, "Add tracks", "",
                                                AUDIO_OPEN_FILTER)
        if not paths:
            return []
        added = []
        for path in paths:
            try:
                data, rate = read_any_audio(path)
            except Exception as exc:
                QMessageBox.critical(
                    self, "Add tracks",
                    f"Could not read {os.path.basename(path)}:\n{exc}")
                continue
            index = self.add_track(data, rate, path,
                                   os.path.basename(path), select=False)
            if index is not None:
                added.append(index)
        if added:
            self.set_active(added[-1])
            self._say(f"Added {len(added)} track(s). Drag on a lane to work "
                      "on that track.")
        return added

    def duplicate_track(self):
        """Add a copy of the active track."""
        track = self._track()
        if track["data"] is None:
            self._say("Put a sound in this track first.")
            return None
        index = self.add_track(track["data"].copy(), None, None,
                              track["name"] + " copy")
        if index is None:
            return None
        self._say("Copied the track. Both tracks hold the same sound.")
        return index

    def remove_track(self, index=None, confirm=True):
        """Take a track out of the tab."""
        if len(self.tracks) <= 1:
            self._say("A tab keeps at least one track. Use Cut or Delete "
                      "to take the sound away.")
            return False
        index = self.active if index is None else int(index)
        if not 0 <= index < len(self.tracks):
            return False
        if confirm:
            answer = QMessageBox.question(
                self, "Remove the track",
                "Remove the track %s and its sound from this tab?"
                % self.tracks[index]["name"],
                QMessageBox.StandardButton.Yes |
                QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.stop()
        gone = self.tracks.pop(index)
        self.active = max(0, min(index, len(self.tracks) - 1))
        self.sel_tracks = []
        self.sel = (0, 0)
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self._fill_tracks()
        self.refresh(f"Removed the track {gone['name']}.")
        return True

    def remove_selected_tracks(self, confirm=True):
        """Take every highlighted track out of the tab."""
        return self.remove_tracks(self.selected_track_indexes(), confirm=confirm)

    def remove_tracks(self, indexes=None, confirm=True):
        """Take several tracks out of the tab as one step."""
        if len(self.tracks) <= 1:
            self._say("A tab keeps at least one track. Use Cut or Delete "
                      "to take the sound away.")
            return False
        chosen = []
        for index in indexes or []:
            try:
                number = int(index)
            except (TypeError, ValueError):
                continue
            if 0 <= number < len(self.tracks) and number not in chosen:
                chosen.append(number)
        chosen.sort()
        if not chosen:
            return False
        all_gone = len(chosen) >= len(self.tracks)
        if confirm:
            if len(chosen) == 1:
                message = ("Remove the track %s and its sound from this tab?"
                           % self.tracks[chosen[0]]["name"])
            elif all_gone:
                message = ("Remove all %d tracks and their sound from this "
                           "tab? The tab keeps one empty track." % len(chosen))
            else:
                names = "\n".join(str(self.tracks[index]["name"])
                                  for index in chosen)
                message = ("Remove these %d tracks and their sound from this "
                           "tab?\n\n%s" % (len(chosen), names))
            answer = QMessageBox.question(
                self, "Remove the selected tracks", message,
                QMessageBox.StandardButton.Yes |
                QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.stop()
        names = [self.tracks[index]["name"] for index in chosen]
        for index in reversed(chosen):
            self.tracks.pop(index)
        if not self.tracks:
            self.tracks = [self._blank_track("Track 1")]
            self.active = 0
        else:
            self.active = max(0, min(chosen[0], len(self.tracks) - 1))
        self.sel_tracks = []
        self.sel = (0, 0)
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self._fill_tracks()
        if all_gone:
            self.refresh("Removed all %d tracks. The tab keeps one empty track."
                         % len(names))
        elif len(names) == 1:
            self.refresh(f"Removed the track {names[0]}.")
        else:
            self.refresh(f"Removed {len(names)} tracks.")
        return True

    def move_track(self, delta):
        """Move the active track up or down the list."""
        index = self.active
        target = max(0, min(len(self.tracks) - 1, index + int(delta)))
        if target == index:
            return False
        track = self.tracks.pop(index)
        self.tracks.insert(target, track)
        self.active = target
        self.sel_tracks = []
        self.mark_dirty(True)
        self._fill_tracks()
        if hasattr(self, "wave"):
            self.wave.update()
        self._say(f"{track['name']} is now track {target + 1}.")
        return True

    def _audible_tracks(self):
        """The tracks that the play and the mix use."""
        with_sound = [track for track in self.tracks
                      if track["data"] is not None and len(track["data"])]
        solo = [track for track in with_sound if track["solo"]]
        if solo:
            return solo
        return [track for track in with_sound if not track["mute"]]

    def mix_audible(self, begin=None, end=None):
        """The sound of every track that is on, added together."""
        return mix_audio_tracks(self.tracks, begin, end)

    def mix_down(self):
        """Add the tracks that are on together as one new track."""
        tracks = self._audible_tracks()
        if len(tracks) < 2:
            self._say("Turn on two or more tracks before a mix down.")
            return None
        mix = self.mix_audible()
        if mix is None:
            self._say("There is no sound to mix.")
            return None
        index = self.add_track(mix, None, None, "Mix")
        if index is None:
            return None
        self._say(f"Mixed {len(tracks)} tracks into a new track with the "
                  "level of each one.")
        return index

    def export_stems(self, folder=None):
        """Write one WAV file for each track. Returns the paths."""
        tracks = [track for track in self.tracks
                  if track["data"] is not None and len(track["data"])]
        if not tracks:
            self._say("There is no sound to write.")
            return []
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, "Where to put the stems", os.path.expanduser("~"))
        if not folder:
            return []
        paths = []
        try:
            os.makedirs(folder, exist_ok=True)
            for index, track in enumerate(tracks):
                safe = "".join(ch if ch.isalnum() or ch in " -_" else "_"
                               for ch in str(track["name"] or
                                             "Track")).strip()
                path = os.path.join(folder, "%02d_%s.wav" % (
                    index + 1, safe or "Track"))
                write_wav(path, track["data"], self.rate, bit_depth=24)
                paths.append(path)
        except Exception as exc:
            QMessageBox.critical(self, "Export stems",
                                 f"The stems were not written:\n{exc}")
            return []
        self._say(f"Wrote {len(paths)} stem(s) to {folder}.")
        return paths

    def _track_index(self, index=None):
        """A track row that exists, or None."""
        index = self.active if index is None else int(index)
        if not 0 <= index < len(self.tracks):
            return None
        return index

    def rename_track(self, index=None, name=None):
        """Give a track a new name."""
        index = self._track_index(index)
        if index is None:
            return None
        track = self.tracks[index]
        if name is None:
            name, ok = QInputDialog.getText(
                self, "Rename the track", "Track name:",
                text=str(track["name"]))
            if not ok:
                return None
        name = str(name).strip() or "Track %d" % (index + 1)
        track["name"] = name
        self.mark_dirty(True)
        self._fill_tracks()
        self._say(f"The track is now {name}.")
        return name

    def set_track_level(self, index=None, level=None):
        """Set how loud a track is in the mix, in percent from 0 to 150."""
        index = self._track_index(index)
        if index is None:
            return None
        track = self.tracks[index]
        if level is None:
            level, ok = QInputDialog.getInt(
                self, "Track level", "Level % for %s:" % track["name"],
                int(track["level"]), 0, 150, 5)
            if not ok:
                return None
        track["level"] = max(0, min(150, int(level)))
        self.mark_dirty(True)
        self._fill_tracks()
        self._say("%s is at %d %% in the mix." % (track["name"], track["level"]))
        return track["level"]

    def toggle_track_mute(self, index=None):
        """Keep a track out of the play and the mix, or put it back."""
        index = self._track_index(index)
        if index is None:
            return False
        track = self.tracks[index]
        track["mute"] = not track["mute"]
        self.mark_dirty(True)
        self._fill_tracks()
        self._say(f"{track['name']} is {'muted' if track['mute'] else 'on'}.")
        return track["mute"]

    def toggle_track_solo(self, index=None):
        """Play one track alone, or stop the solo."""
        index = self._track_index(index)
        if index is None:
            return False
        track = self.tracks[index]
        track["solo"] = not track["solo"]
        self.mark_dirty(True)
        self._fill_tracks()
        self._say(f"{track['name']} is {'solo' if track['solo'] else 'no longer solo'}.")
        return track["solo"]

    # --- small helpers ---------------------------------------------------
    def _frames(self):
        return 0 if self.data is None else int(len(self.data))

    def export_sound(self):
        """The sound to write or publish: the mix when there are several tracks."""
        if len(self.tracks) > 1:
            mix = self.mix_audible()
            if mix is not None:
                return mix
        return self.data

    def _say(self, text):
        self.status.setText(text)

    def _notify_name(self):
        if self.app is not None:
            self.app._doc_name = self.name
            try:
                self.app._sync_tab_name()
            except Exception:
                pass

    def mark_dirty(self, dirty):
        self.dirty = bool(dirty)
        if self.app is not None:
            self.app._dirty = self.dirty
            try:
                self.app._update_title()
            except Exception:
                pass

    def _sync_buttons(self):
        ready = self.data is not None and self._frames() > 0
        for widget in getattr(self, "_needs_audio", []):
            widget.setEnabled(ready)
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(bool(self.undo_stack))
            self.btn_redo.setEnabled(bool(self.redo_stack))
        self._sync_track_buttons()
        self._sync_channel_buttons()

    def _sync_channel_buttons(self):
        """The channel buttons work only on a stereo sound."""
        buttons = getattr(self, "channel_buttons", None)
        if not buttons:
            return
        data = self.data
        stereo = data is not None and data.ndim == 2 and data.shape[1] >= 2
        if not stereo:
            self.channel_mode = "both"
        mode = getattr(self, "channel_mode", "both") if stereo else "both"
        for name, button in buttons.items():
            button.setEnabled(stereo)
            button.setChecked(name == mode)

    def clamp_view(self):
        total = self.timeline_frames()
        if total <= 0:
            self.view_start, self.view_span = 0, 1
            return
        span = int(max(64, min(int(self.view_span), total)))
        start = int(max(0, min(int(self.view_start), total - span)))
        self.view_start, self.view_span = start, span

    def clamp_sel(self):
        total = self._frames()
        begin = int(max(0, min(total, int(self.sel[0]))))
        end = int(max(0, min(total, int(self.sel[1]))))
        self.sel = (min(begin, end), max(begin, end))
        end_of_time = max(0, self.timeline_frames() - 1)
        self.playhead = int(max(0, min(end_of_time, int(self.playhead))))

    def sync_info(self):
        total = self._frames()
        seconds = total / float(self.rate) if self.rate else 0.0
        timeline = self.timeline_frames() / float(self.rate) if self.rate else 0.0
        position = self.playhead / float(self.rate) if self.rate else 0.0
        self.lbl_clock.setText(f"{fmt_clock(position)} / {fmt_clock(timeline)}")
        data = self.data
        channels = (data.shape[1] if data is not None and data.ndim == 2
                    else (1 if data is not None else 0))
        if channels < 2:
            self.channel_mode = "both"
        mode = getattr(self, "channel_mode", "both")
        begin, end = self.sel
        channel_text = ("the sound" if channels < 2 else
                        {"left": "the left channel",
                         "right": "the right channel"}.get(mode, "both channels"))
        picked_count = len(self.selected_track_indexes())
        many = picked_count > 1
        if end > begin:
            part = f"{fmt_clock(begin / self.rate)} to {fmt_clock(end / self.rate)}"
            if many:
                self.lbl_hint.setText(
                    f"Selected {fmt_clock((end - begin) / self.rate)} ({part}) "
                    f"on {picked_count} tracks. Edits use {channel_text}.")
            else:
                self.lbl_hint.setText(
                    f"Selected {fmt_clock((end - begin) / self.rate)} "
                    f"({part}) on {channel_text}. Effects use the selection.")
        else:
            if many:
                whole = "%d highlighted tracks on %s" % (picked_count,
                                                           channel_text)
            elif channels < 2:
                whole = "the whole sound"
            elif mode in ("left", "right"):
                whole = "the whole %s channel" % mode
            else:
                whole = "the whole track on both channels"
            self.lbl_hint.setText(f"No selection: effects use {whole}. "
                                  "Drag down across rows to highlight several "
                                  "tracks.")
        self.info["file"].setText(os.path.basename(self.path) if self.path else "Not saved")
        self.info["rate"].setText(f"{self.rate:,} Hz" if total else "—")
        self.info["channels"].setText("Mono" if channels == 1 else
                                      (f"Stereo ({channels} channels)" if channels else "—"))
        self.info["length"].setText(fmt_clock(seconds) if total else "—")
        self.info["part"].setText(fmt_clock((end - begin) / self.rate) if end > begin else "—")
        self.lbl_gain.setText(f"Wave size: {int(self.view_gain * 100)}%")
        if self.data is not None and total:
            peak = float(np.max(np.abs(self.data)))
            rms = float(np.sqrt(np.mean(np.square(self.data, dtype=np.float32))))
            self.lbl_levels.setText(
                f"Peak: {20 * np.log10(peak + 1e-9):.1f} dB   "
                f"RMS: {20 * np.log10(rms + 1e-9):.1f} dB")
            block = self.data[self.view_start:self.view_start + self.view_span]
            self.spectrum.set_audio(block, self.rate)
        else:
            self.lbl_levels.setText("Peak: —   RMS: —")
            self.spectrum.set_audio(None, self.rate)
        self._sync_buttons()
        self._sync_scroll()
        if hasattr(self, "wave"):
            self.wave.update()

    def refresh(self, message=None):
        self.clamp_sel()
        self.clamp_view()
        self.sync_info()
        if message:
            self._say(message)

    # --- view ------------------------------------------------------------
    def zoom_by(self, factor):
        header = self.wave.header_width()
        self.zoom_at(header + self.wave.wave_width() / 2.0, factor)

    def zoom_at(self, x, factor):
        if not self.timeline_frames():
            return
        total = self.timeline_frames()
        header = self.wave.header_width()
        width = max(1.0, self.wave.width() - header)
        ratio = max(0.0, min(1.0, (float(x) - header) / width))
        sample = self.view_start + ratio * self.view_span
        span = int(max(64, min(total, self.view_span * factor)))
        self.view_span = span
        self.view_start = int(sample - ratio * span)
        self.clamp_view()
        self.sync_info()

    def fit_view(self):
        total = self.timeline_frames()
        self.view_start = 0
        self.view_span = max(64, total)
        self.sync_info()

    def _sync_scroll(self):
        """Put the wave view on the scroll bar under the wave."""
        bar = getattr(self, "scroll_wave", None)
        if bar is None:
            return
        total = self.timeline_frames()
        span = max(1, int(self.view_span))
        room = max(0, total - span)
        bar.blockSignals(True)
        bar.setRange(0, room)
        bar.setPageStep(max(1, min(span, total or 1)))
        bar.setSingleStep(max(1, span // 20))
        bar.setValue(int(max(0, min(room, int(self.view_start)))))
        bar.setEnabled(total > 0 and room > 0)
        bar.blockSignals(False)

    def _scroll_wave_moved(self, value):
        """Move the wave view to the place the scroll bar shows."""
        if self.data is None:
            return
        self.view_start = int(value)
        self.clamp_view()
        self.wave.update()
        self.sync_info()

    def _set_view_gain(self, value):
        self.view_gain = max(0.2, value / 100.0)
        self.lbl_gain.setText(f"Wave size: {int(value)}%")
        self.wave.update()

    # --- selection and playhead -----------------------------------------
    def set_playhead(self, sample, select=True):
        end_of_time = max(0, self.timeline_frames() - 1)
        sample = int(max(0, min(end_of_time, int(sample))))
        self.playhead = sample
        if select:
            self.set_selection(sample, sample)
        if self._is_playing() and self._play_origin <= sample < self._play_end:
            self._player.setPosition(int((sample - self._play_origin) /
                                         float(self.rate) * 1000))
        self.sync_info()

    def set_selection(self, begin, end):
        total = self._frames()
        begin = int(max(0, min(total, int(begin))))
        end = int(max(0, min(total, int(end))))
        self.sel = (min(begin, end), max(begin, end))
        self.sync_info()

    def select_all(self):
        if not self.timeline_frames():
            return
        self.sel = (0, self.timeline_frames())
        if len(self.tracks) > 1:
            self.sel_tracks = list(range(len(self.tracks)))
        else:
            self.sel_tracks = []
        self.sync_info()
        if len(self.tracks) > 1:
            self._say("The whole sound is selected on all %d tracks."
                      % len(self.tracks))
        else:
            self._say("The whole sound is selected.")

    def clear_selection(self):
        self.sel = (0, 0)
        self.sel_tracks = []
        self.sync_info()
        self._say("Selection cleared. Effects now change the whole sound.")

    def select_seconds(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        begin = self.playhead
        end = min(self._frames(), begin + int(self.rate * self.spin_seconds.value()))
        self.set_selection(begin, end)
        self._say(f"Selected {fmt_clock((end - begin) / self.rate)} from the playhead.")

    # --- files -----------------------------------------------------------
    def open_file(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open a Sound", "",
                                                  AUDIO_OPEN_FILTER)
        if not path:
            return False
        try:
            data, rate = read_any_audio(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open Sound",
                                 f"Could not read this sound file:\n{exc}")
            return False
        self.load_data(data, rate, path, os.path.basename(path))
        return True

    def open_record_dialog(self):
        """Record a take and put it in this sound."""
        rate = self.rate if self.data is not None else 44100
        dialog = RecordDialog(self, rate=rate)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.take is None:
            return
        samples, take_rate = dialog.take
        self.insert_recording(samples, take_rate, name=dialog.take_name())

    def open_music_studio(self):
        """Open the Music Studio. The sample opens in a new sound tab."""
        app = self.app
        if app is None or not hasattr(app, "open_music_studio"):
            self._say("The Music Studio needs the main window.")
            return
        app.open_music_studio()

    def open_session(self):
        """Open the session of tracks and clips."""
        app = self.app
        if app is None or not hasattr(app, "open_audio_session"):
            self._say("The session needs the main window.")
            return
        app.open_audio_session()

    def publish_audio(self):
        """Write an audiobook or a podcast episode."""
        sound = self.export_sound()
        if sound is None:
            self._say("Open a sound file first.")
            return
        dialog = audio_dialogs.PublishAudioDialog(
            self, playhead=self.playhead / float(self.rate),
            chapters=self.chapters,
            title=os.path.splitext(self.name or "Episode")[0])
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        tags = {"title": values["title"], "artist": values["artist"],
                "album": values["album"], "comment": values["description"]}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for target in (values["path"],
                           values["feed_path"] if values["rss"] else ""):
                folder = os.path.dirname(target)
                if folder:
                    os.makedirs(folder, exist_ok=True)
            audio_formats.export_audio(
                values["path"], sound, self.rate, kind=values["kind"],
                bit_depth=24, bitrate=values["bitrate"], tags=tags,
                cover=values["cover"] or None,
                chapters=values["chapters"] or None,
                ffmpeg=find_ffmpeg(), title=values["title"])
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Publish",
                                 f"The sound was not written:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self.chapters = values["chapters"]
        if values["rss"]:
            try:
                self._write_podcast_feed(values)
            except Exception as exc:
                QMessageBox.critical(self, "Publish",
                                     f"The feed was not written:\n{exc}")
                return
        self._say(f"Wrote {os.path.basename(values['path'])} — "
                  f"{values['format']}.")

    def _write_podcast_feed(self, values):
        """Write the RSS feed and put the cover beside it."""
        from datetime import datetime
        from email.utils import format_datetime
        folder = os.path.dirname(values["feed_path"]) or "."
        os.makedirs(folder, exist_ok=True)
        cover_url = values["feed_cover"]
        cover = values["cover"]
        if cover and os.path.isfile(cover):
            copied = os.path.join(folder, "cover" +
                                  os.path.splitext(cover)[1].lower())
            shutil.copyfile(cover, copied)
            cover_url = cover_url or os.path.basename(copied)
        name = os.path.basename(values["path"])
        link = values["feed_link"].rstrip("/")
        url = (link + "/" + name) if link else name
        mime = ("audio/mp4" if values["ext"] in (".m4b", ".m4a")
                else "audio/mpeg")
        episode = {
            "title": values["title"],
            "description": values["description"],
            "url": url,
            "bytes": os.path.getsize(values["path"]),
            "mime": mime,
            "date": format_datetime(datetime.now().astimezone()),
            "seconds": len(sound) / float(self.rate),
        }
        feed = {
            "title": values["feed_title"],
            "link": values["feed_link"],
            "description": values["description"],
            "author": values["feed_author"] or values["artist"],
            "cover_url": cover_url,
        }
        audio_formats.write_podcast_rss(values["feed_path"], feed, [episode])

    def insert_recording(self, samples, rate, name="Recording"):
        """Put a recorded take into this sound at the playhead.

        Stereo takes stay stereo. A take with another sample rate is stretched
        to this sound's rate. A selection is replaced, as a paste does.
        """
        data = np.asarray(samples, dtype=np.float32)
        if data.ndim == 1:
            data = data[:, None]
        if data.ndim > 2:
            data = data.reshape(data.shape[0], -1)
        if not data.size:
            self._say("Nothing was recorded.")
            return 0
        rate = max(1000, int(rate))
        if self.data is None:
            self.load_data(data, rate, None, name)
            self.mark_dirty(True)
            self.undo_stack = []
            self.redo_stack = []
            self._sync_buttons()
            self._say(f"{name} in this tab: {fmt_clock(data.shape[0] / rate)} "
                      f"at {rate:,} Hz, {data.shape[1]} channel(s).")
            return data.shape[0]
        if rate != self.rate:
            data = resample_audio_data(data, rate, self.rate)
        current_channels = self.data.shape[1] if self.data.ndim == 2 else 1
        if data.shape[1] == 1 and current_channels > 1:
            data = np.repeat(data, current_channels, axis=1)
        elif data.shape[1] > current_channels:
            data = data[:, :current_channels]
        begin, end = self._insert_span()
        self._begin_change()
        merged = np.concatenate([self.data[:begin], data, self.data[end:]], axis=0)
        self.sel = (begin, begin + len(data))
        self.playhead = begin + len(data)
        self._commit(merged, f"Put {fmt_clock(len(data) / self.rate)} of recorded sound "
                             f"at {fmt_clock(begin / self.rate)}.")
        return len(data)

    def load_data(self, data, rate, path=None, name=None, linked_video=""):
        self.stop()
        rate = max(1, int(rate))
        data = np.asarray(data, dtype=np.float32)
        if data.ndim == 1:
            data = data[:, None]
        track = self._track()
        others = [other for other in self.tracks if other is not track
                  and other["data"] is not None and len(other["data"])]
        if rate != self.rate:
            if others:
                data = resample_audio_data(data, rate, self.rate)
            else:
                self.rate = rate
        track["data"] = np.ascontiguousarray(data, dtype=np.float32)
        track["path"] = path
        track["undo"] = []
        track["redo"] = []
        track["name"] = (name or (os.path.basename(path) if path else "")
                         or track["name"])
        if len(self.tracks) <= 1:
            self.name = name or (os.path.basename(path) if path else "Audio")
        self.linked_video = str(linked_video or "")
        self.sel = (0, 0)
        self.channel_mode = "both"
        self.sel_tracks = []
        self.playhead = 0
        self.view_start = 0
        self.view_span = max(64, min(self._frames(), self.rate * 10))
        self.mark_dirty(False)
        self._notify_name()
        self._fill_tracks()
        self.refresh(f"Opened {os.path.basename(path) if path else self.name}: "
                     f"{fmt_clock(self._frames() / self.rate)} at {self.rate:,} Hz.")
        self._push_linked()

    def clear_all(self):
        self.stop()
        self.tracks = [self._blank_track("Track 1")]
        self.active = 0
        self.name = "Audio"
        self.linked_video = ""
        self.sel = (0, 0)
        self.channel_mode = "both"
        self.sel_tracks = []
        self.playhead = 0
        self.view_start = 0
        self.view_span = self.rate * 5
        self.undo_stack = []
        self.redo_stack = []
        self.mark_dirty(False)
        self._fill_tracks()
        self.status.setText("Open a sound file to start.")
        self.sync_info()

    def _suggest_name(self):
        root = os.path.splitext(self.name or "Audio")[0] or "Audio"
        return root + "_edited.wav"

    def _ask_save_path(self, title):
        filters = ";;".join(f"{label} (*{ext})"
                            for label, ext in audio_formats.AUDIO_SAVE_TYPES)
        path, chosen = QFileDialog.getSaveFileName(self, title, self._suggest_name(), filters)
        if not path:
            return None
        info = audio_formats.AUDIO_EXPORTS.get(chosen)
        if not info:
            info = next(iter(audio_formats.AUDIO_EXPORTS.values()))
        ext, kind, depth = info
        self._save_kind = kind
        self._save_bit_depth = depth
        if os.path.splitext(path)[1].lower() != ext:
            path = os.path.splitext(path)[0] + ext
        return path

    def _write_to(self, path, data, label):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_audio_file(path, data, self.rate,
                              bit_depth=getattr(self, "_save_bit_depth", 16),
                              bitrate=getattr(self, "export_bitrate", "192k"),
                              kind=getattr(self, "_save_kind", None))
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Save Sound", f"Could not write the file:\n{exc}")
            return False
        QApplication.restoreOverrideCursor()
        self._say(f"Wrote {os.path.basename(path)} — {label}.")
        return True

    def save_as(self):
        sound = self.export_sound()
        if sound is None:
            self._say("Open a sound file first.")
            return
        path = self._ask_save_path("Save the Sound")
        if not path or not self._write_to(
                path, sound, fmt_clock(len(sound) / self.rate)):
            return
        self.path = path
        self.name = os.path.basename(path)
        self.mark_dirty(False)
        self._notify_name()
        self.sync_info()

    def export_selection(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        begin, end = self._target()
        if end <= begin:
            self._say("There is no sound to write.")
            return
        path = self._ask_save_path("Export the Selection")
        if not path:
            return
        self._write_to(path, self.data[begin:end],
                       fmt_clock((end - begin) / self.rate))

    # --- playback --------------------------------------------------------
    def refresh_output_devices(self):
        """Read the speakers and headphones again when an audio tab opens."""
        combo = getattr(self, "combo_output", None)
        if combo is None:
            return
        wanted = ""
        if self.app is not None:
            wanted = str(getattr(self.app, "audio_output_id", "") or "")
        if not wanted:
            wanted = create_audio.preferred_audio_output()
        self._output_devices = create_audio.fill_audio_output_combo(
            combo, wanted)
        if self._out is not None:
            create_audio.apply_audio_output(
                self._out, str(combo.currentData() or ""))

    def _output_changed(self, _index=None):
        """Send sound playback to the picked speakers or headphones."""
        device_id = str(self.combo_output.currentData() or "")
        create_audio.remember_audio_output(device_id)
        if self.app is not None and hasattr(self.app, "_remember_audio_output"):
            try:
                self.app._remember_audio_output(device_id)
            except Exception:
                pass
        if self._out is not None:
            create_audio.apply_audio_output(self._out, device_id)
        name = self.combo_output.currentText() or "System default"
        self._say(f"Playback will use {name}.")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_output_devices()

    def _ensure_player(self):
        if self._player is not None:
            return self._player
        try:
            from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
            player = QMediaPlayer(self)
            output = QAudioOutput(self)
            create_audio.apply_audio_output(
                output, str(self.combo_output.currentData() or ""))
            player.setAudioOutput(output)
            player.positionChanged.connect(self._on_position)
            player.mediaStatusChanged.connect(self._on_media_status)
            self._player, self._out = player, output
        except Exception:
            self._player = False
        return self._player

    def _is_playing(self):
        player = self._player
        if not player or player is False:
            return self._timer.isActive()
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            return player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:
            return False

    def _play_range(self):
        if self.sel[1] > self.sel[0]:
            return int(self.sel[0]), int(self.sel[1])
        if len(self.tracks) > 1:
            return 0, max(1, self.timeline_frames())
        return self._target()

    def _write_play_file(self, begin, end):
        if self._temp_dir is None:
            self._temp_dir = tempfile.mkdtemp(prefix="omnipixel_play_")
        path = os.path.join(self._temp_dir, "play.wav")
        sound = None
        if len(self.tracks) > 1:
            sound = self.mix_audible(begin, end)
        if sound is None and self.data is not None:
            sound = self.data[begin:end]
        if sound is None:
            sound = np.zeros((max(1, end - begin), 1), np.float32)
        write_wav(path, sound, self.rate)
        return path

    def toggle_play(self):
        if self._is_playing():
            self.pause()
        else:
            self.play()

    def play(self):
        if not self.timeline_frames():
            self._say("Open a sound file first.")
            return
        begin, end = self._play_range()
        if end - begin < 1:
            return
        self._play_origin, self._play_end = begin, end
        if self.playhead < begin or self.playhead >= end:
            self.playhead = begin
        player = self._ensure_player()
        if player is False or player is None:
            self._timer.start()
            self.btn_play.setText("Pause")
            self._say("Playing without sound: the sound player is not ready.")
            return
        try:
            player.stop()
            path = self._write_play_file(begin, end)
            player.setSource(QUrl.fromLocalFile(path))
            player.setPlaybackRate(self.playback_speed())
            self._pending_seek = int((self.playhead - begin) / float(self.rate) * 1000)
            player.setPosition(self._pending_seek)
            self._out.setVolume(max(0.0, min(1.0, self.volume / 100.0)))
            player.play()
            self._timer.start()
            # The player can need a moment to move from loading to playing.
            self._play_grace = 25
            self.btn_play.setText("Pause")
            self._say(f"Playing {fmt_clock((end - begin) / self.rate)} of sound.")
        except Exception as exc:
            self._say(f"The sound player did not start: {exc}")

    def pause(self):
        self._play_grace = 0
        self._timer.stop()
        if self._player and self._player is not False:
            self._player.pause()
        self.btn_play.setText("Play")
        self._say("Paused. Press Play or Space to go on.")

    def stop(self):
        self._play_grace = 0
        self._timer.stop()
        if self._player and self._player is not False:
            try:
                self._player.stop()
            except Exception:
                pass
        self.btn_play.setText("Play")
        if self.data is not None:
            self.sync_info()

    def _tick(self):
        player = self._player
        if not player or player is False:
            step = int(self.rate * 0.04 * self.playback_speed())
            self.playhead += max(1, step)
            if self.playhead >= self._play_end:
                if self.loop and self._play_end > self._play_origin:
                    self.playhead = self._play_origin
                else:
                    self.playhead = max(0, self._play_end - 1)
                    self.stop()
            self.sync_info()
            return
        if not self._is_playing():
            if self._play_grace > 0:
                self._play_grace -= 1
                return
            # A player that is still loading or buffering is not stopped. The
            # button must not say Play while the sound is on its way.
            if self._media_is_waiting():
                return
            self._timer.stop()
            self.btn_play.setText("Play")

    def _media_is_waiting(self):
        """True while the player loads or buffers the sound."""
        player = self._player
        if not player or player is False:
            return False
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            status = player.mediaStatus()
            return status in (QMediaPlayer.MediaStatus.LoadingMedia,
                              QMediaPlayer.MediaStatus.LoadedMedia,
                              QMediaPlayer.MediaStatus.BufferingMedia,
                              QMediaPlayer.MediaStatus.BufferedMedia,
                              QMediaPlayer.MediaStatus.StalledMedia)
        except Exception:
            return False

    def _on_position(self, milliseconds):
        if not self._play_end:
            return
        self._looping = True
        try:
            frame = self._play_origin + int(milliseconds / 1000.0 * self.rate)
            if self.loop and frame >= self._play_end - 1:
                self._player.setPosition(0)
                frame = self._play_origin
            self.playhead = int(max(0, min(self.timeline_frames() - 1,
                                           frame)))
            self.sync_info()
        finally:
            self._looping = False

    def _on_media_status(self, status):
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            if status == QMediaPlayer.MediaStatus.LoadedMedia and self._pending_seek is not None:
                self._player.setPosition(int(self._pending_seek))
                self._player.setPlaybackRate(self.playback_speed())
                self._pending_seek = None
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                if self.loop:
                    self._player.setPosition(0)
                    self._player.play()
                else:
                    self.stop()
        except Exception:
            pass

    def _set_loop(self, checked):
        self.loop = bool(checked)

    def _set_volume(self, value):
        self.volume = int(value)
        if self._out is not None:
            self._out.setVolume(max(0.0, min(1.0, self.volume / 100.0)))

    def playback_speed(self):
        """The speed set on the slider: 0.25x to 2x, where 1.0x is normal."""
        value = self.slider_rate.value() if hasattr(self, "slider_rate") else 100
        return max(0.25, min(2.0, float(value) / 100.0))

    def _set_playback_rate(self, _value=None):
        speed = self.playback_speed()
        if hasattr(self, "lbl_rate"):
            self.lbl_rate.setText(f"{speed:.2f}x")
        if self._player and self._player is not False:
            try:
                self._player.setPlaybackRate(speed)
            except Exception:
                pass

    # --- editing ---------------------------------------------------------
    def handle_key(self, event):
        key = event.key()
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not self.timeline_frames():
            return False
        if key == Qt.Key.Key_Space:
            self.toggle_play()
        elif key == Qt.Key.Key_Delete:
            self.delete_selection()
        elif key == Qt.Key.Key_Home:
            self.set_playhead(0)
        elif key == Qt.Key.Key_End:
            self.set_playhead(self._frames() - 1)
        elif key == Qt.Key.Key_Left:
            self.set_playhead(self.playhead - int(self.rate * (0.001 if shift else 0.1)))
        elif key == Qt.Key.Key_Right:
            self.set_playhead(self.playhead + int(self.rate * (0.001 if shift else 0.1)))
        elif control and key == Qt.Key.Key_A:
            self.select_all()
        elif control and key == Qt.Key.Key_C:
            self.copy()
        elif control and key == Qt.Key.Key_X:
            self.cut()
        elif control and key == Qt.Key.Key_V:
            self.paste()
        elif control and key == Qt.Key.Key_Z:
            self.undo() if not shift else self.redo()
        elif control and key == Qt.Key.Key_Y:
            self.redo()
        else:
            return False
        return True

    def keyPressEvent(self, event):
        if not self.handle_key(event):
            super().keyPressEvent(event)

    def _target(self):
        total = self._frames()
        begin, end = self.sel
        if end > begin:
            return int(begin), int(end)
        return 0, total

    def _insert_span(self):
        """Where new sound goes: over the selection, or at the cursor."""
        begin, end = self.sel
        if end > begin:
            return int(begin), int(end)
        point = int(max(0, min(self._frames(), self.playhead)))
        return point, point

    def selected_channels_for(self, data):
        """The channel numbers that edits change in one sound."""
        if data is None or data.ndim < 2 or data.shape[1] < 1:
            return []
        channels = int(data.shape[1])
        if channels < 2:
            return [0]
        mode = getattr(self, "channel_mode", "both")
        if mode == "left":
            return [0]
        if mode == "right":
            return [1]
        return list(range(channels))

    def selected_channels(self):
        return self.selected_channels_for(self.data)

    def selected_track_indexes(self):
        """The highlighted tracks, in row order."""
        valid = []
        for index in getattr(self, "sel_tracks", []) or []:
            try:
                number = int(index)
            except (TypeError, ValueError):
                continue
            if 0 <= number < len(self.tracks) and number not in valid:
                valid.append(number)
        if not valid:
            if self.tracks and 0 <= self.active < len(self.tracks):
                return [self.active]
            return []
        return sorted(valid)

    def selected_tracks(self):
        """The highlighted tracks; the active track alone when none are picked."""
        return [self.tracks[index] for index in self.selected_track_indexes()]

    def set_track_selection(self, indexes):
        """Highlight several tracks at once. The active track is one alone."""
        clean = []
        for index in indexes or []:
            try:
                number = int(index)
            except (TypeError, ValueError):
                continue
            if 0 <= number < len(self.tracks) and number not in clean:
                clean.append(number)
        clean.sort()
        if len(clean) == 1 and clean[0] == self.active:
            self.sel_tracks = []
        else:
            self.sel_tracks = clean
        self.sync_info()
        return self.selected_track_indexes()

    def highlight_all_tracks(self):
        """Highlight every track for the same time range."""
        if len(self.tracks) > 1:
            self.sel_tracks = list(range(len(self.tracks)))
        else:
            self.sel_tracks = []
        self.sync_info()
        picked = self.selected_track_indexes()
        self._say("Highlighted %d tracks." % len(picked))
        return picked

    def set_channel_mode(self, mode):
        """Pick the channel that edits change: both, left or right."""
        mode = str(mode or "both").lower()
        if mode not in ("both", "left", "right"):
            mode = "both"
        data = self.data
        stereo = data is not None and data.ndim == 2 and data.shape[1] >= 2
        if not stereo:
            mode = "both"
        if mode == getattr(self, "channel_mode", "both"):
            self._sync_channel_buttons()
            return mode
        self.channel_mode = mode
        self.sync_info()
        if hasattr(self, "wave"):
            self.wave.update()
        return mode

    def _begin_change(self):
        self.undo_stack.append((self.data, self.sel))
        if len(self.undo_stack) > 60:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _commit(self, data, message):
        self.data = np.ascontiguousarray(np.clip(data, -1.0, 1.0), dtype=np.float32)
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self.refresh(message)
        self._sync_buttons()
        self._push_linked()

    def _commit_tracks(self, changes, message):
        """Save new data for several tracks as one shared undo step."""
        old = [(track, track.get("data")) for track, _data in changes]
        new = [(track, np.ascontiguousarray(np.clip(data, -1.0, 1.0),
                                             dtype=np.float32))
               for track, data in changes]
        self._group_serial = getattr(self, "_group_serial", 0) + 1
        entry = {"group": self._group_serial, "restore": old,
                 "redo": new, "sel": tuple(self.sel)}
        for track, data in new:
            track["data"] = data
            track.pop("_peaks", None)
            stack = track.setdefault("undo", [])
            stack.append(entry)
            if len(stack) > 60:
                stack.pop(0)
            track["redo"] = []
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self.refresh(message)
        self._sync_buttons()
        self._push_linked()

    def _apply_group(self, entry, undo=True):
        """Undo or redo one edit that changed several tracks."""
        forward = entry.get("restore") or []
        backward = entry.get("redo") or []
        source_key = "undo" if undo else "redo"
        target_key = "redo" if undo else "undo"
        inverse = {"group": entry.get("group"), "restore": backward,
                   "redo": forward, "sel": entry.get("sel")}
        for track, data in forward:
            track["data"] = (np.ascontiguousarray(data, dtype=np.float32)
                             if data is not None else None)
            track.pop("_peaks", None)
            stack = track.setdefault(source_key, [])
            position = None
            for index in range(len(stack) - 1, -1, -1):
                item = stack[index]
                if (isinstance(item, dict)
                        and item.get("group") == entry.get("group")):
                    position = index
                    break
            if position is not None:
                if undo:
                    del stack[position:]
                else:
                    del stack[position]
            if undo:
                track[target_key] = [inverse]
            else:
                target = track.setdefault(target_key, [])
                target.append(inverse)
                if len(target) > 60:
                    target.pop(0)
        self.sel = tuple(entry.get("sel") or (0, 0))
        self.clamp_sel()
        self.clamp_view()
        self.mark_dirty(True)
        self.refresh("Undo." if undo else "Redo.")
        self._sync_buttons()
        self._push_linked()

    def _push_linked(self):
        """Send the edited sound to the video row that plays it."""
        sound = self.export_sound()
        if not self.linked_video or self.app is None or sound is None:
            return False
        try:
            self.app._push_linked_sound(self.linked_video, sound, self.rate,
                                        self.name)
        except Exception:
            return False
        return True

    def _changed_part(self, data, begin, end, func):
        """Run one effect on one track over a time range."""
        source = data[begin:end].copy()
        channels = data.shape[1]
        chosen = self.selected_channels_for(data)
        single = 0 < len(chosen) < channels
        if single:
            part = func(source[:, chosen].copy())
            part = np.asarray(part, dtype=np.float32)
            if part.ndim == 1:
                part = part[:, None]
            if part.shape != source[:, chosen].shape:
                # The effect changes the length or the channel count, so
                # the whole track must change to stay in step.
                single = False
                part = func(source)
        else:
            part = func(source)
        new = np.asarray(part, dtype=np.float32)
        if new.ndim == 1:
            new = new[:, None]
        if single:
            merged_part = source.copy()
            merged_part[:, chosen] = new
            new = merged_part
        before, after = data[:begin], data[end:]
        if new.shape[1] != channels:
            # A channel-changing effect (Downmix Mono or Make Stereo) also
            # changes the rest of the track, so every part joins cleanly.
            if new.shape[1] == 1:
                before = before.mean(axis=1, keepdims=True)
                after = after.mean(axis=1, keepdims=True)
            else:
                before = np.repeat(before, new.shape[1], axis=1)
                after = np.repeat(after, new.shape[1], axis=1)
        merged = np.concatenate([before, new, after], axis=0)
        return merged, single, chosen

    def _effect(self, func, message):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        tracks = self.selected_tracks()
        if len(tracks) <= 1:
            begin, end = self._target()
            if end - begin < 1:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                merged, single, chosen = self._changed_part(
                    self.data, begin, end, func)
            except Exception as exc:
                QApplication.restoreOverrideCursor()
                self._say(f"The sound change did not run: {exc}")
                return
            QApplication.restoreOverrideCursor()
            self._begin_change()
            if single:
                words = ("left channel" if chosen == [0] else
                         "right channel" if chosen == [1] else
                         "chosen channels")
                message = "%s (%s only)" % (message, words)
            self._commit(merged, message)
            return
        # Several tracks are highlighted: change each one over the same
        # time range, as one undo step.
        changes = []
        single_words = ""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for track in tracks:
                data = track.get("data")
                if data is None or len(data) == 0:
                    continue
                if self.sel[1] > self.sel[0]:
                    begin, end = int(self.sel[0]), int(self.sel[1])
                else:
                    begin, end = 0, len(data)
                begin = max(0, min(len(data), begin))
                end = max(begin, min(len(data), end))
                if end - begin < 1:
                    continue
                merged, single, chosen = self._changed_part(
                    data, begin, end, func)
                changes.append((track, merged))
                if single:
                    single_words = ("left channel" if chosen == [0] else
                                    "right channel" if chosen == [1] else
                                    "chosen channels")
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The sound change did not run: {exc}")
            return
        QApplication.restoreOverrideCursor()
        if not changes:
            self._say("There is no sound in the selected part.")
            return
        if single_words:
            message = "%s (%s only)" % (message, single_words)
        if len(changes) > 1:
            message = "%s Changed %d highlighted tracks." % (message,
                                                              len(changes))
        self._commit_tracks(changes, message)

    def undo(self):
        if not self.undo_stack:
            self._say("Nothing to undo in this sound.")
            return
        entry = self.undo_stack.pop()
        if isinstance(entry, dict) and "restore" in entry:
            self._apply_group(entry, undo=True)
            return
        self.redo_stack.append((self.data, self.sel))
        self.data, self.sel = entry
        self.clamp_sel()
        self.mark_dirty(True)
        self.refresh("Undo.")
        self._sync_buttons()

    def redo(self):
        if not self.redo_stack:
            self._say("Nothing to redo in this sound.")
            return
        entry = self.redo_stack.pop()
        if isinstance(entry, dict) and "restore" in entry:
            self._apply_group(entry, undo=False)
            return
        self.undo_stack.append((self.data, self.sel))
        self.data, self.sel = entry
        self.clamp_sel()
        self.mark_dirty(True)
        self.refresh("Redo.")
        self._sync_buttons()

    def copy(self):
        if self.data is None:
            return
        begin, end = self._target()
        _AUDIO_CLIP["data"] = self.data[begin:end].copy()
        _AUDIO_CLIP["rate"] = self.rate
        length = (end - begin) / self.rate
        self._say(f"Copied {fmt_clock(length)} of sound." if end > begin else
                  "Copied the whole sound.")

    def cut(self):
        if self.data is None or self.sel[1] <= self.sel[0]:
            self._say("Select part of the sound before you cut.")
            return
        self.copy()
        self.delete_selection()

    @staticmethod
    def _fit_clip(clip, channels):
        clip = np.asarray(clip, dtype=np.float32)
        if clip.ndim == 1:
            clip = clip[:, None]
        if clip.shape[1] != channels:
            if clip.shape[1] == 1:
                clip = np.repeat(clip, channels, axis=1)
            elif channels == 1:
                clip = clip[:, :1]
            elif clip.shape[1] < channels:
                pad = np.zeros((len(clip), channels - clip.shape[1]),
                               dtype=np.float32)
                clip = np.concatenate([clip, pad], axis=1)
            else:
                clip = clip[:, :channels]
        return np.ascontiguousarray(clip, dtype=np.float32)

    def paste(self):
        clip = _AUDIO_CLIP.get("data")
        if clip is None or self.data is None:
            self._say("Copy part of a sound before you paste.")
            return
        if _AUDIO_CLIP.get("rate") != self.rate:
            self._say("That copy has a different sample rate, so it cannot be pasted here.")
            return
        clip = np.asarray(clip, dtype=np.float32)
        if clip.ndim == 1:
            clip = clip[:, None]
        begin, end = self._insert_span()
        where = ("over the selection" if end > begin
                 else f"at {fmt_clock(begin / self.rate)}")
        tracks = self.selected_tracks()
        if len(tracks) > 1:
            changes = []
            single_words = ""
            old_sel = self.sel
            for track in tracks:
                data = track.get("data")
                if data is None or len(data) == 0:
                    continue
                tclip = self._fit_clip(clip, data.shape[1])
                if old_sel[1] > old_sel[0]:
                    b, e = int(old_sel[0]), int(old_sel[1])
                else:
                    b = e = int(self.playhead)
                b = max(0, min(len(data), b))
                e = max(b, min(len(data), e))
                chosen = self.selected_channels_for(data)
                single = (0 < len(chosen) < data.shape[1] and e > b
                          and len(tclip) == e - b)
                if single:
                    merged = data.copy()
                    merged[b:e, chosen] = tclip[:, chosen]
                    single_words = ("left channel" if chosen == [0] else
                                    "right channel" if chosen == [1] else
                                    "chosen channels")
                else:
                    merged = np.concatenate([data[:b], tclip, data[e:]],
                                            axis=0)
                changes.append((track, merged))
            if not changes:
                self._say("There is no sound in the selected part.")
                return
            message = (f"Pasted {fmt_clock(len(clip) / self.rate)} of sound "
                       f"{where}.")
            if single_words:
                message += " (%s only)" % single_words
            message += " Changed %d highlighted tracks." % len(changes)
            self.sel = (begin, begin + len(clip))
            self.playhead = begin + len(clip)
            self._commit_tracks(changes, message)
            return
        channels = self.data.shape[1]
        clip = self._fit_clip(clip, channels)
        chosen = self.selected_channels()
        single = (0 < len(chosen) < channels and end > begin
                  and len(clip) == end - begin)
        self._begin_change()
        if single:
            merged = self.data.copy()
            merged[begin:end, chosen] = clip[:, chosen]
        else:
            merged = np.concatenate([self.data[:begin], clip, self.data[end:]], axis=0)
        self.sel = (begin, begin + len(clip))
        self.playhead = begin + len(clip)
        message = f"Pasted {fmt_clock(len(clip) / self.rate)} of sound {where}."
        if single:
            message += " (%s only)" % ("left channel" if chosen == [0]
                                       else "right channel")
        self._commit(merged, message)

    def delete_selection(self):
        if self.data is None:
            return
        tracks = self.selected_tracks()
        if len(tracks) > 1:
            if self.sel[1] <= self.sel[0]:
                self._say("Select part of the sound to delete.")
                return
            changes = []
            keep_begin = None
            for track in tracks:
                data = track.get("data")
                if data is None or len(data) == 0:
                    continue
                b = max(0, min(len(data), int(self.sel[0])))
                e = max(b, min(len(data), int(self.sel[1])))
                if e - b < 1 or e - b >= len(data):
                    continue
                chosen = self.selected_channels_for(data)
                if 0 < len(chosen) < data.shape[1]:
                    merged = data.copy()
                    merged[b:e, chosen] = 0.0
                else:
                    merged = np.concatenate([data[:b], data[e:]], axis=0)
                if keep_begin is None:
                    keep_begin = b
                changes.append((track, merged))
            if not changes:
                self._say("Select part of the sound to delete.")
                return
            begin = int(keep_begin if keep_begin is not None else self.sel[0])
            span = max(1, int(self.sel[1]) - int(self.sel[0]))
            self.sel = (begin, begin)
            self.playhead = max(0, begin - 1)
            message = (f"Deleted {fmt_clock(span / self.rate)} of sound "
                       f"from {len(changes)} highlighted tracks.")
            self._commit_tracks(changes, message)
            return
        begin, end = self._target()
        if end <= begin or end - begin >= self._frames():
            self._say("Select part of the sound to delete.")
            return
        chosen = self.selected_channels()
        if 0 < len(chosen) < self.data.shape[1]:
            # One channel only: clear its part and keep the two channels in
            # time with each other, so the track keeps its length.
            self._effect(lambda part: np.zeros_like(part),
                         f"Deleted {fmt_clock((end - begin) / self.rate)} of sound")
            return
        self._begin_change()
        merged = np.concatenate([self.data[:begin], self.data[end:]], axis=0)
        self.sel = (begin, begin)
        self.playhead = min(begin, max(0, len(merged) - 1))
        self._commit(merged, f"Deleted {fmt_clock((end - begin) / self.rate)} of sound.")

    def trim_to_selection(self):
        if self.data is None or self.sel[1] <= self.sel[0]:
            self._say("Select the part you want to keep.")
            return
        begin, end = self.sel
        tracks = self.selected_tracks()
        if len(tracks) > 1:
            changes = []
            for track in tracks:
                data = track.get("data")
                if data is None or len(data) == 0:
                    continue
                b = max(0, min(len(data), int(begin)))
                e = max(b, min(len(data), int(end)))
                if e - b < 1:
                    continue
                changes.append((track, data[b:e].copy()))
            if not changes:
                self._say("Select the part you want to keep.")
                return
            self.sel = (0, max(len(d) for _t, d in changes))
            self.playhead = 0
            self._commit_tracks(
                changes,
                "Kept only the selected part on %d highlighted tracks."
                % len(changes))
            return
        self._begin_change()
        self.sel = (0, end - begin)
        self.playhead = 0
        self._commit(self.data[begin:end], "Kept only the selected part.")

    def silence(self):
        begin, end = self._target()
        self._effect(lambda part: np.zeros_like(part),
                     f"Silenced {fmt_clock((end - begin) / self.rate)} of sound.")

    def normalize(self):
        self._effect(audio_normalize, "Normalized the sound.")

    def reverse(self):
        self._effect(lambda part: part[::-1].copy(), "Reversed the sound.")

    def invert(self):
        self._effect(lambda part: -part, "Inverted the phase.")

    def insert_silence(self):
        if self.data is None:
            self._say("Open a sound file first.")
            return
        frames = max(1, int(self.rate))
        at = int(self.playhead)
        tracks = self.selected_tracks()
        if len(tracks) > 1:
            changes = []
            for track in tracks:
                data = track.get("data")
                if data is None:
                    continue
                b = max(0, min(len(data), at))
                gap = np.zeros((frames, data.shape[1]), dtype=np.float32)
                merged = np.concatenate([data[:b], gap, data[b:]], axis=0)
                changes.append((track, merged))
            if not changes:
                self._say("Open a sound file first.")
                return
            self.sel = (at, at + frames)
            self.playhead = at + frames
            self._commit_tracks(
                changes,
                "Put 1 second of silence at the playhead on %d highlighted "
                "tracks." % len(changes))
            return
        gap = np.zeros((frames, self.data.shape[1]), dtype=np.float32)
        self._begin_change()
        merged = np.concatenate([self.data[:at], gap, self.data[at:]], axis=0)
        self.sel = (at, at + len(gap))
        self.playhead = at + len(gap)
        self._commit(merged, "Put 1 second of silence at the playhead.")

    def downmix_mono(self):
        self.set_channel_mode("both")
        self._effect(lambda part: part.mean(axis=1, keepdims=True).astype(np.float32),
                     "Downmixed the sound to one channel.")

    def make_stereo(self):
        def widen(part):
            if part.shape[1] >= 2:
                return part
            return np.repeat(part, 2, axis=1)
        self._effect(widen, "Copied the sound to two channels.")

    def apply_gain(self):
        self._effect(lambda part: audio_gain(part, self.spin_gain.value()),
                     f"Applied {self.spin_gain.value():+.1f} dB of gain.")

    def apply_gain_db(self, db):
        """Apply a gain in decibels, for a level set on the video timeline."""
        if self.data is None or not len(self.data):
            return False
        try:
            db = float(db)
        except (TypeError, ValueError):
            return False
        self._begin_change()
        self._commit(self.data * (10.0 ** (db / 20.0)),
                     f"Level from the video row: {db:+.1f} dB.")
        return True

    def fade_in(self):
        seconds = self.spin_fade.value()
        self._effect(lambda part: audio_fade(part, self.rate, seconds, True),
                     f"Faded in over {seconds:.2f} s.")

    def fade_out(self):
        seconds = self.spin_fade.value()
        self._effect(lambda part: audio_fade(part, self.rate, seconds, False),
                     f"Faded out over {seconds:.2f} s.")

    def low_pass(self):
        cutoff = self.spin_low.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate, _lowpass_curve(cutoff)),
                     f"Kept the notes under {cutoff:.0f} Hz.")

    def high_pass(self):
        cutoff = self.spin_high.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate, _highpass_curve(cutoff)),
                     f"Kept the notes over {cutoff:.0f} Hz.")

    def bass(self):
        amount = self.spin_bass.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate,
                                                  _shelf_curve(180.0, amount, high=False)),
                     f"Changed the bass by {amount:+.1f} dB.")

    def treble(self):
        amount = self.spin_treble.value()
        self._effect(lambda part: audio_shape_fft(part, self.rate,
                                                  _shelf_curve(3200.0, amount, high=True)),
                     f"Changed the treble by {amount:+.1f} dB.")

    def noise_gate(self):
        level = self.spin_gate.value()
        self._effect(lambda part: audio_noise_gate(part, self.rate, level),
                     f"Gated the sound under {level:.0f} dB.")

    def compress(self):
        level = self.spin_threshold.value()
        ratio = self.spin_ratio.value()
        self._effect(lambda part: audio_compress(part, self.rate, level, ratio),
                     f"Compressed above {level:.0f} dB at {ratio:.1f}:1.")

    def echo(self):
        delay = self.spin_delay.value() / 1000.0
        feedback = self.spin_feedback.value() / 100.0
        self._effect(lambda part: audio_echo(part, self.rate, delay, feedback, 0.6),
                     f"Added an echo every {self.spin_delay.value():.0f} ms.")

    def reverb(self):
        mix = self.spin_reverb.value() / 100.0
        self._effect(lambda part: audio_reverb(part, self.rate, mix),
                     f"Added reverb at {self.spin_reverb.value():.0f} %.")

    def change_speed(self):
        factor = self.spin_speed.value()
        self._effect(lambda part: audio_change_speed(part, factor),
                     f"Changed the speed to {factor:.2f}x.")

    def analyse_sound(self, data=None):
        """Find the key, the tempo and the chord of each bar of this sound."""
        samples = self.data if data is None else data
        if samples is None:
            self._say("Open a sound file first.")
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = analyse_audio(samples, self.rate)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The analysis did not run: {exc}")
            return None
        QApplication.restoreOverrideCursor()
        self._analysis = info
        chords = " | ".join(info["chords"][:16]) or "—"
        bpm = float(info.get("bpm") or 0.0)
        text = (f"Key: {info['key']}. Tempo: about {bpm:.0f} BPM. "
                f"Chords: {chords}")
        self.lbl_analyse.setText(text)
        self._say(text)
        return info

    def stretch_to_tempo(self, target_bpm=None):
        """Make the sound faster or slower to match a tempo, and keep the
        pitch. Returns True when the sound changed."""
        if self.data is None:
            self._say("Open a sound file first.")
            return False
        target = float(self.spin_tempo.value() if target_bpm is None
                       else target_bpm)
        info = self.analyse_sound()
        source = float((info or {}).get("bpm") or 0.0)
        if source <= 0:
            self._say("The tempo of this sound was not found. "
                      "Use Change Speed by hand.")
            return False
        factor = target / source
        if abs(factor - 1.0) < 0.01:
            self._say("The sound is already at this tempo.")
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out, rate = audio_tempo_change(self.data, self.rate, factor)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The tempo change did not run: {exc}")
            return False
        QApplication.restoreOverrideCursor()
        self._begin_change()
        self._commit(out, f"Stretched from about {source:.0f} to "
                          f"{target:.0f} BPM and kept the pitch.")
        return True

    def pitch_to_key(self, target_pc=None):
        """Move the sound up or down so it sits in the target key, and keep
        the length. Returns True when the sound changed."""
        if self.data is None:
            self._say("Open a sound file first.")
            return False
        target = (self.combo_target_key.currentIndex() if target_pc is None
                  else int(target_pc)) % 12
        info = self.analyse_sound()
        shift = (target - int((info or {}).get("root", 0))) % 12
        if shift > 6:
            shift -= 12
        if shift == 0:
            self._say("The sound is already in this key.")
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out, rate = audio_pitch_shift(self.data, self.rate, shift)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The pitch change did not run: {exc}")
            return False
        QApplication.restoreOverrideCursor()
        self._begin_change()
        self._commit(out, f"Moved {shift:+d} semitones to {NOTE_NAMES[target]} "
                          "and kept the length.")
        return True

    def _set_bitrate(self, _index):
        self.export_bitrate = self.combo_quality.currentData() or "192k"

    def measure_current_loudness(self):
        """Show how loud this sound is, in LUFS."""
        if self.data is None:
            self._say("Open a sound file first.")
            return
        value = measure_lufs(self.data, self.rate)
        self.lbl_loudness.setText(f"Loudness: {value:.1f} LUFS (about)")
        self._say(f"This sound is about {value:.1f} LUFS. YouTube and TikTok "
                  "like about -14 LUFS.")

    def apply_loudness(self):
        """Bring the whole sound to the chosen loudness and stop clipping."""
        if self.data is None:
            self._say("Open a sound file first.")
            return
        target = float(self.spin_loudness.value())
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out, before, after = normalize_loudness(self.data, self.rate, target)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"The loudness change did not run: {exc}")
            return
        QApplication.restoreOverrideCursor()
        if abs(after - before) < 0.05:
            self._say("The sound is already at this loudness.")
            return
        self._begin_change()
        self._commit(out, f"Loudness {before:.1f} to {after:.1f} LUFS, peak limited.")
        self.lbl_loudness.setText(f"Loudness: {after:.1f} LUFS (about)")

    def clean_voice(self, target=-14.0):
        """One button for a voice using the editor's own filters and meter."""
        if self.data is None:
            self._say("Open a sound file first.")
            return False
        level = float(target)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out = audio_shape_fft(self.data, self.rate, _highpass_curve(80.0))
            out = audio_noise_gate(out, self.rate, -45.0)
            out = audio_compress(out, self.rate, -24.0, 3.0)
            out, before, after = normalize_loudness(out, self.rate, level)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"Voice clean-up did not run: {exc}")
            return False
        QApplication.restoreOverrideCursor()
        self._begin_change()
        self._commit(
            out,
            "Voice clean-up: cut rumble under 80 Hz, closed the noise gate, "
            "compressed the loud parts. Loudness %.1f to %.1f LUFS."
            % (before, after))
        self.lbl_loudness.setText(f"Loudness: {after:.1f} LUFS (about)")
        return True

    def open_sound_effects(self):
        """Insert one sound from the built-in effects pack."""
        rate = self.rate if (self.data is not None and len(self.data)) else 44100
        dialog = creator.SoundEffectsDialog(self, rate=rate)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        values = dialog.values()
        key = str(values.get("key") or "whoosh")
        if (values.get("target") == "new" and self.app is not None
                and hasattr(self.app, "open_sound_effect_tab")):
            return self.app.open_sound_effect_tab(key)
        label = dict(creator.sound_effect_names()).get(key, key.title())
        sound = creator.make_sound_effect(key, rate)
        self.insert_recording(sound, rate, name=label)
        return label

    def open_music_bed(self):
        """Mix a music file under this sound, lower while the voice is loud."""
        if self.data is None:
            self._say("Open the voice or the main sound first.")
            return
        dialog = MusicBedDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path, level, duck_db = dialog.values()
        if not path or not os.path.isfile(path):
            self._say("Pick a music file first.")
            return
        try:
            music, music_rate = read_audio_file(path)
        except Exception as exc:
            QMessageBox.critical(self, "Music Bed", f"Could not read the music:\n{exc}")
            return
        music = resample_audio_data(music, music_rate, self.rate)
        mixed = music_bed_mix(self.data, music, self.rate, level, float(duck_db))
        self._begin_change()
        self._commit(mixed, f"Added {os.path.basename(path)} at {level} % "
                            f"with {abs(duck_db)} dB of ducking.")

    def open_mix_tracks(self):
        """Mix several sounds into a new audio tab."""
        dialog = MixTracksDialog(self, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        rows = dialog.rows()
        if not rows:
            self._say("Add at least one sound to the mix.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            tracks = []
            for row in rows:
                path = row.get("path") or ""
                if path:
                    data, rate = read_audio_file(path)
                    name = os.path.basename(path)
                else:
                    data, rate = self.data, self.rate
                    name = self.name
                if data is None or not len(data):
                    continue
                tracks.append({"data": data, "rate": rate,
                               "gain_db": float(row.get("level", 0.0)),
                               "duck": bool(row.get("duck"))})
            result = mix_track_list(tracks)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Mix Tracks", f"Could not mix the sounds:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        if result is None:
            self._say("There was no sound to mix.")
            return
        mixed, rate = result
        if self.app is not None:
            editor = self.app._open_audio_editor()
            if editor is not None:
                editor.load_data(mixed, rate, None, "Mix")
                editor.mark_dirty(True)
                editor._say(f"Mix of {len(tracks)} tracks, {fmt_clock(len(mixed) / rate)}.")
        else:
            self._begin_change()
            self._commit(mixed, f"Mixed {len(tracks)} tracks.")

    # --- tab support -----------------------------------------------------
    def snapshot(self):
        tracks = []
        for track in self.tracks:
            tracks.append({"name": track["name"], "data": track["data"],
                           "path": track["path"],
                           "undo": list(track["undo"]),
                           "redo": list(track["redo"]),
                           "mute": bool(track["mute"]),
                           "solo": bool(track["solo"]),
                           "level": int(track["level"])})
        state = {"tracks": tracks, "active": int(self.active),
                 "data": self.data, "rate": self.rate, "path": self.path,
                 "name": self.name, "linked_video": self.linked_video,
                 "sel": tuple(self.sel),
                 "playhead": self.playhead, "view_start": self.view_start,
                 "view_span": self.view_span, "undo": list(self.undo_stack),
                 "redo": list(self.redo_stack), "dirty": self.dirty,
                 "loop": self.loop, "view_gain": self.view_gain,
                 "channel_mode": getattr(self, "channel_mode", "both"),
                 "sel_tracks": list(self.selected_track_indexes())}
        if len(self.tracks) > 1:
            state["sound"] = self.export_sound()
        return state

    def restore(self, state):
        self.stop()
        if not state:
            self.clear_all()
            return
        self.stop()
        entries = state.get("tracks") or []
        self.tracks = []
        for entry in entries:
            track = self._blank_track(entry.get("name") or "Track")
            data = entry.get("data")
            if data is not None:
                data = np.asarray(data, dtype=np.float32)
                if data.ndim == 1:
                    data = data[:, None]
                data = np.ascontiguousarray(data, dtype=np.float32)
            track["data"] = data
            track["path"] = entry.get("path")
            track["undo"] = list(entry.get("undo") or [])
            track["redo"] = list(entry.get("redo") or [])
            track["mute"] = bool(entry.get("mute"))
            track["solo"] = bool(entry.get("solo"))
            track["level"] = int(entry.get("level", 100))
            self.tracks.append(track)
        if not self.tracks:
            track = self._blank_track(state.get("name") or "Track 1")
            track["data"] = state.get("data")
            track["path"] = state.get("path")
            track["undo"] = list(state.get("undo") or [])
            track["redo"] = list(state.get("redo") or [])
            self.tracks = [track]
        self.active = max(0, min(int(state.get("active") or 0),
                                 len(self.tracks) - 1))
        self.rate = int(state.get("rate") or 44100)
        self.name = state.get("name") or "Audio"
        self.linked_video = str(state.get("linked_video") or "")
        self.sel = tuple(state.get("sel") or (0, 0))
        self.playhead = int(state.get("playhead") or 0)
        self.view_start = int(state.get("view_start") or 0)
        self.view_span = int(state.get("view_span") or self.rate * 5)
        self.loop = bool(state.get("loop"))
        self.view_gain = float(state.get("view_gain") or 1.0)
        saved_channels = (self.data.shape[1]
                          if self.data is not None and self.data.ndim == 2
                          else 0)
        saved_mode = str(state.get("channel_mode") or "both")
        self.channel_mode = (saved_mode if saved_channels >= 2
                             and saved_mode in ("left", "right") else "both")
        saved_tracks = []
        for value in state.get("sel_tracks") or []:
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= number < len(self.tracks) and number not in saved_tracks:
                saved_tracks.append(number)
        self.sel_tracks = sorted(saved_tracks) if len(saved_tracks) > 1 else []
        self.chk_loop.blockSignals(True)
        self.chk_loop.setChecked(self.loop)
        self.chk_loop.blockSignals(False)
        self.slider_gain.blockSignals(True)
        self.slider_gain.setValue(int(self.view_gain * 100))
        self.slider_gain.blockSignals(False)
        self.dirty = bool(state.get("dirty"))
        self._fill_tracks()
        self.refresh()

use_live_globals(globals())
