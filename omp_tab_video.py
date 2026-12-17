"""Video tab: preview, clip inspector and timeline rows."""

from omp_core.runtime import bind_live_globals, use_live_globals

bind_live_globals(globals())

class VideoWorkspace(QWidget):
    """The video tab: preview, clip inspector and the timeline rows."""

    def __init__(self, app_ref=None):
        super().__init__(app_ref)
        self.app = app_ref
        self.project = None
        self.playhead = 0
        self._slider_guard = False
        self._inspector_guard = False
        self._mode_guard = False
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(140)
        self._resize_timer.timeout.connect(self.update_preview)
        self._recording = None
        self._record_poll = QTimer(self)
        self._record_poll.setInterval(250)
        self._record_poll.timeout.connect(self._poll_recording)
        self._preview_sink = None
        self._preview_stream = None
        self._preview_device_id = ""
        self._preview_mix = None
        self._preview_rate = 48000
        self._preview_audio_key = None
        self._preview_audio_missing = False
        self._preview_audio_failed = False
        self._output_devices = []
        self._tick_seek = False
        self._paused = False
        self._audio_resume_restart = False
        # The smooth picture clock. Sound time is the master.
        self._play_clock = PreviewClock()
        # The preview worker draws one frame at a time from a project snapshot.
        self._preview_generation = 0
        self._preview_snapshot = None
        self._preview_snapshot_generation = 0
        self._preview_snapshot_key = None
        self._preview_snapshot_data = None
        self._preview_snapshot_quality = "full"
        self._preview_pending = None
        self._preview_running = None
        self._preview_worker = None
        self._preview_last_request = 0.0
        # The preview size the user picks. It is not saved in the project,
        # and it never changes the export.
        self.preview_quality = "full"
        # The overlay areas of the app on a vertical 9:16 preview.
        self.show_safe_zones = True
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._abort_recording)
            app.aboutToQuit.connect(self._shutdown_audio)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.setAcceptDrops(True)
        self._build_ui()

    # --- building ---------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(5)

        # The film-kind picker lives in the Workstation menu of the main
        # window (see OmniPixelApp._setup_menu), not in this tab.
        self.mode_widget = QWidget()
        mode_box = QVBoxLayout(self.mode_widget)
        mode_box.setContentsMargins(8, 4, 8, 6)
        mode_box.setSpacing(3)
        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(6)
        mode_title = QLabel("Film kind:")
        mode_title.setStyleSheet("color: #d4d4d8; font-weight: bold;")
        self.combo_mode = QComboBox()
        self.combo_mode.setMinimumWidth(200)
        self.combo_mode.setMaxVisibleItems(22)
        self.combo_mode.setToolTip(
            "Pick the kind of film. The workbench sets the frame, the rows, "
            "the sound levels and the clip defaults to suit it.")
        for group in ("Base", "Genres", "Forms"):
            modes = [mode for mode in GENRE_MODES if mode["group"] == group]
            if not modes:
                continue
            if self.combo_mode.count():
                self.combo_mode.insertSeparator(self.combo_mode.count())
            for mode in modes:
                self.combo_mode.addItem(mode["label"], mode["key"])
        self.combo_mode.currentIndexChanged.connect(self._mode_changed)
        mode_bar.addWidget(mode_title)
        mode_bar.addWidget(self.combo_mode, 1)
        mode_box.addLayout(mode_bar)
        self.lbl_mode = QLabel("")
        self.lbl_mode.setWordWrap(True)
        self.lbl_mode.setMaximumWidth(320)
        self.lbl_mode.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        mode_box.addWidget(self.lbl_mode)

        top = QHBoxLayout()
        top.setSpacing(4)
        for label, tip, slot in (
                ("Add Video...", "Put a video on the timeline", self.add_videos),
                ("Add Image...", "Put a still picture on the timeline", self.add_image),
                ("Add PIP...", "Put a picture or video in a small box on top", self.add_pip),
                ("Add Music...", "Use a sound file under the whole video", self.add_music),
                ("Add Audio Row", "Add another sound row under the video",
                 self.add_audio_row),
                ("Add PIP Row", "Add another picture row over the video",
                 self.add_pip_row),
                ("Record...", "Record a screen or the webcam, with sound and a countdown", self.record_capture)):
            btn = QPushButton(label)
            btn.setToolTip(tip)
            # clicked sends a checked flag. Drop it, so the slot gets no path.
            btn.clicked.connect(lambda _checked=False, slot=slot: slot())
            top.addWidget(btn)
        top.addStretch(1)
        btn_publish = QPushButton("Publish...")
        btn_publish.setToolTip("Export for a platform and open its upload page")
        btn_publish.clicked.connect(self.publish)
        btn_export = QPushButton("Export...")
        btn_export.setObjectName("primary")
        btn_export.setToolTip("Write the finished video to a file")
        btn_export.clicked.connect(self.export_video)
        btn_save_as = QPushButton("Save As...")
        btn_save_as.setToolTip("Save as any file type, size, quality and sound")
        btn_save_as.clicked.connect(lambda _checked=False: self.save_as_video())
        top.addWidget(btn_publish)
        top.addWidget(btn_export)
        top.addWidget(btn_save_as)
        root.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(6)
        left = QVBoxLayout()
        left.setSpacing(4)
        self.preview = QLabel("Empty video. Add a video or a picture to start.")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(250)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Expanding)
        self.preview.setStyleSheet("background: #08080a; color: #71717a;"
                                   "border: 1px solid #27272a; border-radius: 4px;")
        self.preview.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._preview_menu)
        self.preview.setToolTip(
            "Right-click the preview to change its quality. A lower quality "
            "draws and plays faster. It does not change the project or the "
            "exported file.")
        left.addWidget(self.preview, 1)

        transport = QHBoxLayout()
        transport.setSpacing(4)
        self.btn_play = QPushButton("Play")
        self.btn_play.setFixedWidth(70)
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setFixedWidth(70)
        self.btn_stop.clicked.connect(self.stop_play)
        self.slider_time = QSlider(Qt.Orientation.Horizontal)
        self.slider_time.setRange(0, 0)
        self.slider_time.valueChanged.connect(self._slider_seek)
        self.lbl_time = QLabel("0:00.0 / 0:00.0")
        self.lbl_time.setStyleSheet("color: #a1a1aa; font-family: Consolas;")
        self.lbl_time.setMinimumWidth(130)
        self.lbl_format = QLabel("")
        self.lbl_format.setStyleSheet("color: #71717a; font-size: 11px;")
        self.check_safe_zones = QCheckBox("Safe zones")
        self.check_safe_zones.setChecked(True)
        self.check_safe_zones.setToolTip(
            "Show the areas where app buttons cover a vertical 9:16 video: "
            "the top, the bottom and the right side. It changes the preview "
            "only, not the export.")
        self.check_safe_zones.toggled.connect(self._toggle_safe_zones)
        transport.addWidget(self.btn_play)
        transport.addWidget(self.btn_stop)
        transport.addWidget(self.slider_time, 1)
        transport.addWidget(self.lbl_time)
        transport.addWidget(self.lbl_format)
        transport.addWidget(self.check_safe_zones)
        left.addLayout(transport)

        sound_row = QHBoxLayout()
        sound_row.setSpacing(6)
        self.lbl_sound = QLabel("Press Play to hear the clip sound and the music.")
        self.lbl_sound.setStyleSheet("color: #71717a; font-size: 11px;")
        sound_row.addWidget(self.lbl_sound, 1)
        output_label = QLabel("Listen through:")
        output_label.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        sound_row.addWidget(output_label)
        self.combo_output = QComboBox()
        self.combo_output.setMinimumWidth(190)
        self.combo_output.setMaximumWidth(280)
        self.combo_output.setToolTip(
            "Pick the speakers or headphones for preview sound. "
            "The list is read again each time this video editor opens.")
        self.refresh_output_devices()
        self.combo_output.currentIndexChanged.connect(self._output_changed)
        sound_row.addWidget(self.combo_output)
        left.addLayout(sound_row)
        body.addLayout(left, 1)

        right = QScrollArea()
        right.setWidgetResizable(True)
        right.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right.setFixedWidth(318)
        self.inspector_holder = QWidget()
        self.inspector = QVBoxLayout(self.inspector_holder)
        self.inspector.setContentsMargins(2, 2, 2, 2)
        self.inspector.setSpacing(6)
        right.setWidget(self.inspector_holder)
        body.addWidget(right)
        root.addLayout(body, 1)

        self.timeline = VideoTimelineView(self)
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.clipSelected.connect(self._clip_selected)
        self.timeline.captionActivated.connect(self._caption_edit)
        self.timeline.audioActivated.connect(self._audio_row_clicked)
        self.timeline.timelineChanged.connect(self._timeline_moved)
        root.addWidget(self.timeline)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        root.addWidget(self.status)

        self._rebuild_inspector()
        self._update_transport()

    # --- speaker and headphone picker ------------------------------------
    def refresh_output_devices(self):
        """Read the speakers and headphones again when this editor opens."""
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
        if self._preview_sink is not None:
            self._apply_preview_audio_output()

    def _output_changed(self, _index=None):
        """Use the picked speakers or headphones for video preview sound."""
        device_id = str(self.combo_output.currentData() or "")
        create_audio.remember_audio_output(device_id)
        if self.app is not None and hasattr(self.app, "_remember_audio_output"):
            try:
                self.app._remember_audio_output(device_id)
            except Exception:
                pass
        self._apply_preview_audio_output()
        name = self.combo_output.currentText() or "System default"
        self._say(f"Preview sound will play through {name}.")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_output_devices()

    # --- project ---------------------------------------------------------
    def set_project(self, project, playhead=0):
        same_project = project is not None and project is self.project
        self.stop_play()
        self.refresh_output_devices()
        if not same_project:
            self._clear_preview_audio()
        self.project = project if project is not None else VideoProject()
        self.playhead = max(0, int(playhead or 0))
        self.timeline.set_project(self.project)
        if hasattr(self, "lbl_sound") and not same_project:
            self.lbl_sound.setText("Press Play to hear the clip sound and the music.")
        self.refresh()

    def _project(self):
        if self.project is None:
            self.project = VideoProject()
            self.timeline.set_project(self.project)
        return self.project

    # --- the workstation mode ----------------------------------------
    def _sync_mode_box(self):
        """Show the mode of the open project in the selector."""
        if not hasattr(self, "combo_mode"):
            return
        project = self.project
        key = str(getattr(project, "genre", "normal") or "normal")
        mode = GENRE_MODE_BY_KEY.get(key) or GENRE_MODE_BY_KEY["normal"]
        index = self.combo_mode.findData(mode["key"])
        if index < 0:
            index = 0
        self._mode_guard = True
        self.combo_mode.setCurrentIndex(index)
        self._mode_guard = False
        if hasattr(self, "lbl_mode"):
            text = mode["note"]
            if project is not None and float(getattr(project, "cut_guide", 0) or 0) > 0:
                text += "  Cut guide: 1 line each %.1f s." % float(project.cut_guide)
            self.lbl_mode.setText(text)

    def _mode_changed(self, _index=None):
        if self._mode_guard:
            return
        key = self.combo_mode.currentData()
        if not key:
            return
        self.apply_mode(key)

    def apply_mode(self, key, announce=True):
        """Set the workbench to suit a genre or a form."""
        mode = GENRE_MODE_BY_KEY.get(str(key)) or GENRE_MODE_BY_KEY["normal"]
        project = self._project()
        project.genre = mode["key"]
        project.cut_guide = float(mode["cut"])
        project.image_seconds = float(mode["still"])
        project.default_transition = str(mode["transition"])
        project.width, project.height = mode["size"]
        profile = mode_profile(mode["key"])
        project.row_names = {str(index + 1): name.upper()[:8]
                             for index, name in enumerate(profile["rows"])}
        project.mode_checks = {}
        project.caption_style = profile["caption"]
        project.target_seconds = profile["target"]
        if mode["key"] != "normal":
            project.music_volume = int(mode["music"])
            project.duck_music = bool(mode["duck"])
            project.audio_rows = max(1, int(project.audio_rows or 1),
                                     int(mode["audio"]), 1 + len(profile["rows"]))
            project.overlay_rows = max(1, int(project.overlay_rows or 1),
                                       int(mode["pip"]))
        self._mark_dirty()
        self.refresh()
        if announce:
            self._say("Workstation: %s. %s" % (mode["label"], mode["note"]))

    def _normal_mode(self):
        """Go back to the plain layout."""
        self.apply_mode("normal")

    def _target_changed(self, value):
        """Keep the target length of the mode in the project."""
        if self.project is None or self._inspector_guard:
            return
        self.project.target_seconds = max(0.0, float(value))
        self._mark_dirty()
        self.timeline.update()

    def make_mode_music(self):
        """Write the music cue of the mode into the music bed."""
        project = self._project()
        profile = mode_profile(getattr(project, "genre", "normal"))
        cue = profile["cues"][0] if profile["cues"] else None
        if cue is None:
            self._say("This mode has no music cue.")
            return
        row, preset, level = cue
        try:
            spec = create_audio.preset_song(preset)
            sound, rate = create_audio.render_song(spec)
        except Exception as exc:
            QMessageBox.warning(self, "Mode Music",
                                "The music could not be made:\n%s" % exc)
            return
        folder = data_subfolder("music")
        path = os.path.join(folder, "%s - %s.wav"
                            % (profile["mode"]["label"], preset))
        try:
            write_wav(path, sound, rate)
        except Exception as exc:
            QMessageBox.warning(self, "Mode Music",
                                "The file could not be written:\n%s" % exc)
            return
        project.music_path = path
        project.music_volume = max(0, min(100, int(level)))
        self._mark_dirty()
        self.refresh()
        self._say("Music bed: %s, %s at %d %% for the %s row. The sound loops "
                  "to the end." % (os.path.basename(path), preset,
                                   project.music_volume, row))

    def add_mode_shots(self):
        """Put the starter shots of the mode on the TEXT row as a plan."""
        project = self._project()
        profile = mode_profile(getattr(project, "genre", "normal"))
        shots = profile["shots"]
        if not shots:
            self._say("This mode has no starter shots.")
            return
        start = self.playhead / max(1.0, project.fps)
        style = str(getattr(project, "caption_style", "caption") or "caption")
        for index, shot in enumerate(shots):
            at = start + index * 2.0
            project.add_caption("SHOT %d: %s" % (index + 1, shot), at, at + 1.8,
                                style)
        self._mark_dirty()
        self.refresh()
        self._say("%d starter shots are on the TEXT row. Change or delete them "
                  "as you shoot." % len(shots))

    def add_mode_title(self):
        """Put the project name on screen as a title card."""
        project = self._project()
        text = (project.title or "Untitled").strip().upper()
        start = self.playhead / max(1.0, project.fps)
        project.add_caption(text, start, start + 3.0, "title")
        self._mark_dirty()
        self.refresh()
        self._say("Title card: %s, for 3 s." % text)

    def _mode_check_toggled(self, text, on):
        """Keep one tick of the mode check list in the project."""
        if self.project is None or self._inspector_guard:
            return
        ticks = dict(getattr(self.project, "mode_checks", None) or {})
        ticks[str(text)] = bool(on)
        self.project.mode_checks = ticks
        self._mark_dirty()

    def _cut_guide_changed(self, value):
        if self.project is None or self._inspector_guard:
            return
        self.project.cut_guide = max(0.0, float(value))
        self._mark_dirty()
        self.timeline.update()
        self._sync_mode_box()

    def _say(self, text):
        self.status.setText(str(text))

    def _mark_dirty(self):
        project = self._project()
        project.touch()
        if self.app is not None:
            self.app._dirty = True
            self.app._doc_name = project.title
            self.app._sync_tab_name()
            self.app._update_title()

    def _toggle_safe_zones(self, checked=None):
        """Show or hide the 9:16 overlay areas on the preview."""
        self.show_safe_zones = bool(
            self.check_safe_zones.isChecked() if checked is None else checked)
        self.update_preview()
        if self.show_safe_zones:
            self._say("Safe zones show where app buttons cover a vertical "
                      "9:16 video.")
        else:
            self._say("Safe zones are off.")

    def set_caption_style(self, key):
        """Apply Bold Pop, Boxed or Word Highlight to every caption."""
        project = self._project()
        accent = "#facc15"
        if self.app is not None and hasattr(self.app, "_brand_for_studio"):
            try:
                brand = self.app._brand_for_studio() or {}
                accent = color_to_hex(brand.get("accent"), "#facc15")
            except Exception:
                pass
        count = creator.apply_caption_style(project, key, accent)
        if not count:
            self._say("Add captions or text before you pick a caption style.")
            return 0
        self._mark_dirty()
        self.refresh()
        label = dict(creator.CAPTION_STYLE_PRESETS).get(key, key)
        self._say("Caption style %s applied to %d text item(s)."
                  % (label, count))
        return count

    def publish_checklist(self):
        """Show the checks to do before an export."""
        report = creator.publish_checklist(self._project())
        dialog = creator.PublishChecklistDialog(report, self)
        dialog.exec()
        self._say("Publish checklist: %s."
                  % ("ready" if report.get("ready") else
                     "some items need work"))
        return report

    def refresh(self):
        project = self.project
        self.timeline.set_project(project)
        self.timeline.set_playhead(self.playhead)
        self._sync_mode_box()
        self._update_transport()
        self._rebuild_inspector()
        self.update_preview()
        if project is not None and self.app is not None:
            self.app._doc_name = project.title
            self.app._sync_tab_name()

    def _duration(self):
        return self.project.duration_frames() if self.project is not None else 1

    def _update_transport(self):
        if self.project is None:
            self.lbl_time.setText("0:00.0 / 0:00.0")
            self.lbl_format.setText("")
            self.slider_time.setRange(0, 0)
            return
        last = max(0, self._duration() - 1)
        self.playhead = max(0, min(last, int(self.playhead)))
        self._slider_guard = True
        self.slider_time.setRange(0, max(0, self._duration() - 1))
        self.slider_time.setValue(self.playhead)
        self._slider_guard = False
        seconds = self.playhead / float(self.project.fps)
        total = self._duration() / float(self.project.fps)
        self.lbl_time.setText(f"{fmt_clock(seconds, 1)} / {fmt_clock(total, 1)}")
        self.lbl_format.setText(
            f"{self.project.fps:.0f} fps  •  {self.project.width} x {self.project.height}  "
            f"•  frame {self.playhead + 1}/{self._duration()}")

    # --- media -----------------------------------------------------------
    def add_videos(self, paths=None):
        """Add video files to the timeline. The button and a drop use this path."""
        if isinstance(paths, bool):
            paths = None
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self.window(), "Add Videos to the Timeline", "", VIDEO_FILE_FILTER)
        if isinstance(paths, str):
            paths = [paths]
        if not paths:
            return
        added = 0
        for path in paths:
            if self.add_media(path):
                added += 1
        if added:
            self.playhead = 0
            self.refresh()
            self._say(f"Added {added} clip{'s' if added != 1 else ''}. "
                      "Drag a clip to move it.")
            videos = [p for p in paths if media_kind(str(p)) == "video"]
            if videos and self.app is not None:
                self.app._open_new_video_sound_tabs(videos)

    def open_videos(self, paths=None):
        """Old name kept for menus and for opening a video in a new tab."""
        return self.add_videos(paths)

    def add_image(self, paths=None):
        if isinstance(paths, bool):
            paths = None
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Add Pictures to the Timeline", "",
                "Pictures (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp);;All Files (*)")
        if not paths:
            return
        was_empty = not self._project().has_content()
        for path in paths:
            try:
                clip = self._project().add_media(path)
                if clip is not None and clip in self._project().clips:
                    self._project().selected = ("main",
                                               self._project().clips.index(clip))
                if self.app is not None:
                    self.app._remember_media(path)
            except Exception as exc:
                QMessageBox.warning(self, "Picture", f"Could not add {os.path.basename(path)}:\n{exc}")
        if was_empty:
            self._project().title = os.path.splitext(os.path.basename(paths[0]))[0]
        self._mark_dirty()
        self.refresh()
        self._say("A picture clip is 4 seconds long. Change the length in the clip panel.")

    def add_pip(self, paths=None):
        """Add pictures or videos to the newest picture-in-picture row."""
        if isinstance(paths, bool):
            paths = None
        row = max(0, int(self._project().overlay_rows or 1) - 1)
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Add Pictures or Videos to the PIP Track", "",
                "Pictures and videos (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp "
                "*.mp4 *.mov *.avi *.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;All Files (*)")
        if not paths:
            return
        added = 0
        for path in paths:
            if self.add_media(path, "overlay", row=row):
                added += 1
        if added:
            self._say(f"Added {added} PIP clip{'s' if added != 1 else ''}. "
                      "The Size control sets the box size.")

    def add_music(self, path=None):
        if isinstance(path, bool):
            path = None
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose the Music", "",
                "Sound files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff);;"
                "All Files (*)")
        if not path:
            return
        self._project().music_path = path
        self._project().music_volume = 25
        self._mark_dirty()
        self.refresh()
        self._say(f"Music bed: {os.path.basename(path)}. The music goes down while "
                  "the clip sound is loud.")

    def _audio_row_clicked(self, row=0):
        """A click on an audio row picks its sound, or changes it."""
        row = int(row or 0)
        if row <= 0:
            self.add_music()
            return
        linked = self._linked_item(row)
        if linked is not None:
            self.open_linked_audio(linked)
            return
        self.add_audio_to_row(row)

    def _linked_item(self, row):
        """The linked sound on one audio row, or None."""
        for item in self._project().audio_clips:
            if (int(item.get("row", 1) or 1) == int(row)
                    and item.get("linked_video")):
                return item
        return None

    def open_linked_audio(self, item):
        """Show the sound tab that holds the sound of an audio row."""
        video_path = str((item or {}).get("linked_video") or "")
        if self.app is None or not video_path:
            return False
        editor = self.app.open_video_sound_tab(video_path)
        if editor is not None:
            self._say("This row plays the sound of the video. Change it in its own "
                      "tab; the row follows.")
        return editor is not None

    def add_audio_to_row(self, row):
        """Pick a sound for one extra audio row, or change the sound there."""
        project = self._project()
        row = max(1, int(row or 1))
        existing = [item for item in project.audio_clips
                    if int(item.get("row", 1) or 1) == row]
        path, _ = QFileDialog.getOpenFileName(
            self, "Sound for Audio Row %d" % (row + 1), "",
            "Sound files (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff);;"
            "All Files (*)")
        if not path:
            return
        if existing:
            existing[0]["path"] = path
            existing[0]["label"] = os.path.basename(path)
            project.touch()
        else:
            project.add_audio_clip(path, row=row,
                                   start=self.playhead / max(1.0, project.fps))
        if self.app is not None:
            self.app._remember_media(path)
        self._mark_dirty()
        self.refresh()
        self._say("Audio row %d: %s." % (row + 1, os.path.basename(path)))

    def add_audio_row(self):
        """Add one more audio row to the timeline."""
        project = self._project()
        project.audio_rows = max(1, int(project.audio_rows or 1)) + 1
        project.touch()
        self._mark_dirty()
        self.refresh()
        self._say("Audio row %d added. Click that row to pick a sound."
                  % project.audio_rows)

    def add_pip_row(self):
        """Add one more picture-in-picture row to the timeline."""
        project = self._project()
        project.overlay_rows = max(1, int(project.overlay_rows or 1)) + 1
        project.touch()
        self._mark_dirty()
        self.refresh()
        self._say("PIP row %d added. Add PIP... puts the new clip on it."
                  % project.overlay_rows)

    def open_sound_of_video(self):
        """Pick a video and open its sound in a linked tab next to the video."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open the Sound of a Video", "", VIDEO_FILE_FILTER)
        if not path:
            return None
        if self.app is None:
            return None
        return self.app.open_video_sound_tab(path)

    def add_media(self, path, track="main", row=0):
        """Add one file from the media bin or a drop."""
        if not path:
            return False
        was_empty = not self._project().has_content()
        try:
            start = self.playhead if track == "overlay" else None
            clip = self._project().add_media(path, track, start=start,
                                             row=max(0, int(row or 0)))
            target = self._project().overlays if track == "overlay" else self._project().clips
            if clip is not None and clip in target:
                self._project().selected = (track, target.index(clip))
        except Exception as exc:
            QMessageBox.warning(self, "Add to Video", str(exc))
            return False
        if self.app is not None:
            self.app._remember_media(path)
        if was_empty or self._project().title == "Untitled Video":
            self._project().title = os.path.splitext(os.path.basename(path))[0]
        self._mark_dirty()
        self.refresh()
        if (self.app is not None and clip is not None
                and getattr(clip, "kind", "") == "video"):
            try:
                self.app._attach_video_sound(path)
            except Exception:
                pass
        return True

    # --- preview and transport ------------------------------------------
    PREVIEW_QUALITIES = (
        ("Full quality (sharpest)", "full", 1.0),
        ("Medium (half size, faster)", "medium", 0.5),
        ("Low (quarter size, fastest)", "low", 0.25),
    )

    def _preview_size(self):
        project = self._project()
        width = max(240, self.preview.width())
        height = max(120, self.preview.height())
        ratio = project.width / float(max(1, project.height))
        box_ratio = width / float(max(1, height))
        if box_ratio > ratio:
            width = max(120, int(height * ratio))
        else:
            height = max(90, int(width / ratio))
        return max(120, width), max(68, height)

    def _preview_quality_label(self):
        for label, key, _scale in self.PREVIEW_QUALITIES:
            if key == self.preview_quality:
                return label
        return self.PREVIEW_QUALITIES[0][0]

    def _preview_render_size(self, width, height):
        """The pixels to draw for the preview at the quality the user picked."""
        scale = 1.0
        for _label, key, value in self.PREVIEW_QUALITIES:
            if key == self.preview_quality:
                scale = value
                break
        if scale >= 1.0:
            return width, height
        return (max(96, int(round(width * scale))),
                max(54, int(round(height * scale))))

    def _preview_menu(self, pos):
        """Right-click on the preview: pick its size. The project stays as is."""
        menu = QMenu(self)
        title = menu.addAction("Preview quality: %s"
                               % self._preview_quality_label())
        title.setEnabled(False)
        menu.addSeparator()
        for label, key, _scale in self.PREVIEW_QUALITIES:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == self.preview_quality)
            action.triggered.connect(
                lambda _checked=False, key=key: self.set_preview_quality(key))
        menu.addSeparator()
        note = menu.addAction(
            "Changes the preview only. Exports keep the full quality.")
        note.setEnabled(False)
        menu.exec(self.preview.mapToGlobal(pos))

    def set_preview_quality(self, key):
        """Change the preview size only. The project and the export stay the same."""
        if key not in [item[1] for item in self.PREVIEW_QUALITIES]:
            return
        self.preview_quality = key
        self.update_preview()
        self._say("Preview quality: %s. Exports keep the full quality."
                  % self._preview_quality_label())

    def _preview_cache_limit(self, quality=None):
        """How many decoded frames each preview video keeps in memory."""
        key = quality if quality is not None else self.preview_quality
        return {"full": 4, "medium": 2, "low": 1}.get(key, 4)

    def _preview_min_interval(self, quality=None):
        """The shortest gap between preview requests while playing, in seconds."""
        key = quality if quality is not None else self.preview_quality
        return {"full": 0.0, "medium": 1.0 / 24.0,
                "low": 1.0 / 12.0}.get(key, 0.0)

    def _wanted_preview_frame(self):
        if self.project is None or not self.project.has_content():
            return -1
        last = max(0, self._duration() - 1)
        return max(0, min(last, int(self.playhead)))

    def _drop_preview_snapshot(self):
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        if self._preview_snapshot is not None:
            try:
                self._preview_snapshot.close()
            except Exception:
                pass
        self._preview_snapshot = None
        self._preview_snapshot_generation = 0
        self._preview_running = None

    def _ensure_preview_snapshot(self, token):
        if (self._preview_snapshot is not None
                and self._preview_snapshot_generation == int(token)):
            return
        if self._preview_snapshot is not None:
            try:
                self._preview_snapshot.close()
            except Exception:
                pass
        data = self._preview_snapshot_data
        project = VideoProject.from_dict(data) if data is not None else None
        if project is not None:
            project.sources.cache_limit = self._preview_cache_limit(
                self._preview_snapshot_quality)
            project.preview_quality = self._preview_snapshot_quality
            project.is_preview = True
        self._preview_snapshot = project
        self._preview_snapshot_generation = int(token)

    def _start_preview_job(self):
        """Start the one waiting preview job. Newer requests replace older ones."""
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        req = self._preview_pending
        if req is None:
            return
        if int(req.get("generation", -1)) != int(self._preview_generation):
            return
        self._preview_pending = None
        try:
            self._ensure_preview_snapshot(req["generation"])
        except Exception as exc:
            omp_support.log_error("Video preview snapshot", exc)
            self._preview_running = None
            self.preview.setText(f"Could not draw this frame:\n{exc}")
            return
        if self._preview_snapshot is None:
            return
        self._preview_running = req
        job = PreviewFrameJob(req["generation"], req["frame"],
                              self._preview_snapshot, req["render_size"], self)
        self._preview_worker = job
        job.done.connect(self._on_preview_frame_done)
        # Delete the thread object only after the thread has really ended.
        job.finished.connect(job.deleteLater)
        job.start()

    def _on_preview_frame_done(self, generation, frame, rgb, ok):
        worker = self._preview_worker
        self._preview_worker = None
        if worker is not None:
            # run() has just sent this signal. Let it return before the thread
            # object can go, or Qt stops the whole app.
            try:
                worker.wait(2000)
            except Exception:
                pass
            if worker.isRunning():
                _keep_thread_alive(worker)
        req = self._preview_running
        self._preview_running = None
        wanted = self._wanted_preview_frame()
        if (ok and rgb is not None
                and int(generation) == int(self._preview_generation)
                and int(frame) == int(wanted) and req is not None):
            try:
                pixmap = rgb_to_qpixmap(rgb)
                width, height = req["display_size"]
                if tuple(rgb.shape[1::-1]) != (int(width), int(height)):
                    mode = (Qt.TransformationMode.FastTransformation
                            if req.get("quality") == "low"
                            else Qt.TransformationMode.SmoothTransformation)
                    pixmap = pixmap.scaled(
                        width, height, Qt.AspectRatioMode.KeepAspectRatio, mode)
                if (getattr(self, "show_safe_zones", True)
                        and self.project is not None
                        and creator.is_vertical_size(self.project.width,
                                                     self.project.height)):
                    pixmap = creator.draw_safe_zones(
                        pixmap, pixmap.width(), pixmap.height())
                self.preview.setText("")
                self.preview.setPixmap(pixmap)
            except Exception as exc:
                omp_support.log_error("Video preview draw", exc)
                self.preview.setText(f"Could not draw this frame:\n{exc}")
        elif (not ok and int(generation) == int(self._preview_generation)
              and int(frame) == int(wanted)):
            self.preview.setText("Could not draw this frame. "
                                 "The error is in the app log.")
        self._start_preview_job()

    def shutdown_preview(self):
        """Stop the preview worker and close its project snapshot."""
        self._preview_pending = None
        self._preview_generation += 1
        self._preview_snapshot_key = None
        worker = self._preview_worker
        if worker is not None:
            worker.cancelled = True
            try:
                worker.wait(4000)
            except Exception:
                pass
            if worker.isRunning():
                # Still drawing. Let it finish on its own.
                _keep_thread_alive(worker)
            self._preview_worker = None
        self._preview_running = None
        if self._preview_snapshot is not None:
            try:
                self._preview_snapshot.close()
            except Exception:
                pass
        self._preview_snapshot = None
        self._preview_snapshot_generation = 0

    def update_preview(self):
        """Ask the worker for the frame at the playhead. Older results are dropped."""
        project = self.project
        if project is None or not project.has_content():
            self._preview_generation += 1
            self._preview_snapshot_key = None
            self._preview_pending = None
            self._drop_preview_snapshot()
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Empty video. Add a video or a picture to start.")
            return
        last = max(0, self._duration() - 1)
        index = max(0, min(last, int(self.playhead)))
        request_time = time.monotonic()
        if (self._tick_seek
                and request_time - self._preview_last_request
                < self._preview_min_interval()):
            return
        self._preview_last_request = request_time
        width, height = self._preview_size()
        render_w, render_h = self._preview_render_size(width, height)
        key = (id(project), int(project.version), str(self.preview_quality),
               int(project.width), int(project.height),
               round(float(project.fps), 3))
        if key != self._preview_snapshot_key:
            self._preview_generation += 1
            self._preview_snapshot_key = key
            try:
                self._preview_snapshot_data = copy.deepcopy(project.to_dict())
            except Exception:
                self._preview_snapshot_data = None
            self._preview_snapshot_quality = str(self.preview_quality)
            self._preview_pending = None
        self._preview_pending = {
            "generation": int(self._preview_generation),
            "frame": int(index),
            "render_size": (int(render_w), int(render_h)),
            "display_size": (int(width), int(height)),
            "quality": str(self.preview_quality),
        }
        self._start_preview_job()

    def seek(self, frame):
        if self.project is None:
            return
        last = max(0, self._duration() - 1)
        self.playhead = max(0, min(last, int(frame)))
        self._slider_guard = True
        self.slider_time.setValue(self.playhead)
        self._slider_guard = False
        self.timeline.set_playhead(self.playhead)
        self._update_transport()
        self.update_preview()
        if not self._tick_seek and self._play_clock.is_running():
            self._seek_audio_to_playhead()

    def _slider_seek(self, value):
        if self._slider_guard:
            return
        self.seek(value)

    def _frame_ms(self, frame):
        fps = (max(1.0, float(self.project.fps))
               if self.project is not None else 30.0)
        return max(0.0, float(frame) / fps * 1000.0)

    def _play_interval_ms(self):
        fps = (max(1.0, float(self.project.fps))
               if self.project is not None else 30.0)
        return max(8, min(50, int(round(500.0 / fps))))

    def toggle_play(self):
        if self.project is None or not self.project.has_content():
            self._say("Add a video or a picture first.")
            return
        if self._play_clock.is_running() and self._play_clock.is_paused():
            self.resume_play()
            return
        if self._play_clock.is_running():
            self.pause_play()
            return
        last = max(0, self._duration() - 1)
        if self.playhead >= last:
            self.playhead = 0
        self._begin_playback()

    def _begin_playback(self):
        """Start the sound and the picture clock together."""
        self._paused = False
        if self.project is None or not self.project.has_content():
            self.stop_play()
            return
        last = max(0, self._duration() - 1)
        self.playhead = max(0, min(last, int(self.playhead)))
        has_sound = self._prepare_preview_audio()
        audio_ok = bool(has_sound and self._start_preview_audio_at(self.playhead))
        reader = (self._audio_processed_ms
                  if (audio_ok and self._preview_sink is not None) else None)
        self._play_clock.start(self._frame_ms(self.playhead), reader)
        self.timer.start(self._play_interval_ms())
        if hasattr(self, "btn_play"):
            self.btn_play.setText("Pause")

    def pause_play(self):
        """Pause the sound and the clock at the same picture time."""
        if not self._play_clock.is_running() or self._play_clock.is_paused():
            return
        self._play_clock.pause()
        if self._preview_sink is not None:
            try:
                self._preview_sink.suspend()
            except Exception:
                pass
        if self.timer.isActive():
            self.timer.stop()
        self._paused = True
        if hasattr(self, "btn_play"):
            self.btn_play.setText("Play")
        self._say("Paused.")

    def resume_play(self):
        """Continue from the paused sample and wait for the sound to start."""
        if not self._play_clock.is_running() or not self._play_clock.is_paused():
            return
        if self._preview_sink is not None:
            try:
                if self._audio_resume_restart:
                    self._preview_sink.stop()
                    self._preview_sink.start(self._preview_stream)
                    self._audio_resume_restart = False
                else:
                    self._preview_sink.resume()
            except Exception as exc:
                self._preview_audio_failed = True
                if hasattr(self, "lbl_sound"):
                    self.lbl_sound.setText(f"Preview sound stopped: {exc}")
        self._play_clock.resume()
        self._paused = False
        self.timer.start(self._play_interval_ms())
        if hasattr(self, "btn_play"):
            self.btn_play.setText("Pause")

    def stop_play(self):
        self._paused = False
        self._audio_resume_restart = False
        if hasattr(self, "timer") and self.timer.isActive():
            self.timer.stop()
        if hasattr(self, "_play_clock") and self._play_clock.is_running():
            self._play_clock.stop()
        if self._preview_sink is not None:
            try:
                self._preview_sink.stop()
            except Exception:
                pass
        if self._preview_stream is not None:
            try:
                self._preview_stream.seek_sample(0, fade=False)
            except Exception:
                pass
        if hasattr(self, "btn_play"):
            self.btn_play.setText("Play")

    def _audio_stream_ended(self):
        """True when the sound stream is empty and the audio sink is idle."""
        if (self._preview_sink is None or self._preview_stream is None
                or self._preview_audio_failed):
            return False
        try:
            if (self._preview_stream.current_sample()
                    < self._preview_stream.frame_count):
                return False
        except Exception:
            return False
        state = getattr(self._preview_sink, "state", None)
        if callable(state):
            try:
                state = state()
            except Exception:
                return False
        label = str(getattr(state, "name", "") or state or "")
        return "Idle" in label

    def _tick(self):
        if self.project is None or not self._play_clock.is_running():
            self.stop_play()
            return
        total = max(1, int(self._duration()))
        fps = max(1.0, float(self.project.fps))
        pos_ms = self._play_clock.position_ms()
        if self._play_clock.uses_audio() and self._audio_stream_ended():
            pos_ms = self._play_clock.finish_audio()
        total_ms = total * 1000.0 / fps
        ended = pos_ms >= total_ms - 1e-6
        target = PreviewClock.frame_from_position(pos_ms, fps, total)
        if ended:
            target = total - 1
        if target != self.playhead:
            self._tick_seek = True
            try:
                self.seek(target)
            finally:
                self._tick_seek = False
        if ended:
            self.stop_play()

    # --- preview sound ---------------------------------------------------
    def _preview_audio_device(self):
        """The picked speakers or headphones, and the id shown in the picker."""
        combo = getattr(self, "combo_output", None)
        wanted = str(combo.currentData() or "") if combo is not None else ""
        if wanted:
            device = create_audio.audio_output_device(wanted)
            if device is not None:
                return wanted, device
        try:
            devices = create_audio.audio_output_devices()
        except Exception:
            devices = []
        default = None
        for item in devices:
            if item.get("default"):
                default = item
                break
        if default is None and devices:
            default = devices[0]
        if default is not None:
            return wanted, default.get("device")
        return wanted, None

    def _ensure_audio_sink(self):
        """Make a small-buffer QAudioSink for the in-memory preview sound."""
        if not HAS_QT_MULTIMEDIA or QAudioSink is None or QAudioFormat is None:
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    "Preview sound needs Qt Multimedia. The exported file still has sound.")
            return False
        if self._preview_stream is None:
            return False
        if self._preview_sink is not None:
            return True
        device_id, device = self._preview_audio_device()
        if device is None:
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    "Preview sound is off: no speakers or headphones were found. "
                    "The picture still plays.")
            return False
        try:
            if hasattr(device, "isNull") and device.isNull():
                if hasattr(self, "lbl_sound"):
                    self.lbl_sound.setText(
                        "Preview sound is off: the output device is not ready. "
                        "The picture still plays.")
                return False
            fmt = QAudioFormat()
            fmt.setSampleRate(int(self._preview_stream.rate))
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if (hasattr(device, "isFormatSupported")
                    and not device.isFormatSupported(fmt)):
                if hasattr(self, "lbl_sound"):
                    self.lbl_sound.setText(
                        "Preview sound is off: this device does not take 48 kHz stereo. "
                        "The picture still plays.")
                return False
            sink = QAudioSink(device, fmt, self)
            sink.setBufferFrameCount(max(1, int(self._preview_stream.rate * 0.030)))
            try:
                sink.stateChanged.connect(self._sink_state_changed)
            except Exception:
                pass
            self._preview_sink = sink
            self._preview_device_id = str(device_id)
            self._preview_audio_failed = False
            return True
        except Exception as exc:
            self._preview_sink = None
            self._preview_device_id = ""
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(f"Preview sound is off: {exc}")
            return False

    def _sink_state_changed(self, state):
        label = str(getattr(state, "name", "") or state)
        if "Stopped" not in label:
            return
        error = None
        try:
            if self._preview_sink is not None and hasattr(self._preview_sink, "error"):
                error = self._preview_sink.error()
        except Exception:
            error = None
        err_name = str(getattr(error, "name", "") or error or "")
        if err_name and "NoError" not in err_name:
            self._preview_audio_failed = True
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    "Preview sound stopped. The picture keeps playing.")

    def _close_audio_sink(self):
        sink = self._preview_sink
        self._preview_sink = None
        self._preview_device_id = ""
        if sink is not None:
            try:
                sink.stop()
            except Exception:
                pass
            try:
                sink.deleteLater()
            except Exception:
                pass

    def _apply_preview_audio_output(self):
        """Send preview sound to the picked device. Rebuild the sink after a change."""
        if self._preview_stream is None:
            self._close_audio_sink()
            return False
        combo = getattr(self, "combo_output", None)
        wanted = str(combo.currentData() or "") if combo is not None else ""
        if self._preview_sink is not None and self._preview_device_id == wanted:
            return True
        was_running = self._play_clock.is_running()
        paused = self._play_clock.is_paused()
        pos_ms = (self._play_clock.position_ms() if was_running
                  else self._frame_ms(self.playhead))
        self._close_audio_sink()
        self._preview_audio_failed = False
        if not self._ensure_audio_sink():
            if was_running and not paused:
                self._play_clock.seek(pos_ms, wait_for_audio=False)
            return False
        if was_running:
            if self._preview_stream is not None:
                sample = int(round(pos_ms * self._preview_stream.rate / 1000.0))
                self._preview_stream.seek_sample(sample, fade=True)
            if paused:
                try:
                    self._preview_sink.stop()
                except Exception:
                    pass
                self._audio_resume_restart = True
            else:
                try:
                    self._preview_sink.stop()
                    self._preview_sink.start(self._preview_stream)
                except Exception:
                    self._preview_audio_failed = True
            self._play_clock.seek(pos_ms, wait_for_audio=True)
        return True

    def _audio_processed_ms(self):
        """Sound time that the audio device has played, in milliseconds."""
        if (self._preview_audio_failed or self._preview_sink is None
                or self._preview_stream is None):
            return None
        try:
            return max(0.0, float(self._preview_sink.processedUSecs()) / 1000.0)
        except Exception:
            return None

    def _prepare_preview_audio(self):
        """Make the same clip-and-music mix that the export will use, in memory."""
        project = self.project
        if project is None or not project.has_content():
            return False
        if not HAS_QT_MULTIMEDIA or QAudioSink is None or QAudioFormat is None:
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    "Preview sound needs Qt Multimedia. The exported file still has sound.")
            return False
        _id, device = self._preview_audio_device()
        if device is None:
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    "Preview sound is off: no speakers or headphones were found. "
                    "The picture still plays.")
            return False
        total = max(0.1, float(project.duration_seconds()))
        key = (int(project.version), round(total, 3), round(float(project.fps), 3))
        if key == self._preview_audio_key:
            if self._preview_audio_missing:
                return False
            if self._preview_mix is not None:
                if self._preview_stream is None:
                    self._preview_stream = PreviewAudioStream(
                        self._preview_mix[0], self._preview_mix[1], parent=self)
                return True
        if hasattr(self, "lbl_sound"):
            self.lbl_sound.setText("Making the preview sound...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error = ""
        try:
            mix = project.build_audio(total, 48000)
        except Exception as exc:
            mix = None
            error = str(exc)
        finally:
            QApplication.restoreOverrideCursor()
        self._close_audio_sink()
        if not mix:
            self._preview_stream = None
            self._preview_mix = None
            self._preview_audio_key = key
            self._preview_audio_missing = True
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(
                    ("No clip sound or music is in this project." if not error else
                     f"Preview sound could not be made: {error}"))
            return False
        samples, rate = mix
        samples = np.ascontiguousarray(np.asarray(samples, np.float32),
                                       dtype=np.float32)
        self._preview_mix = (samples, int(rate))
        try:
            self._preview_stream = PreviewAudioStream(samples, rate, parent=self)
        except Exception as exc:
            self._preview_stream = None
            self._preview_mix = None
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(f"Preview sound could not be made: {exc}")
            return False
        self._preview_audio_key = key
        self._preview_audio_missing = False
        self._preview_audio_failed = False
        if hasattr(self, "lbl_sound"):
            self.lbl_sound.setText(
                f"Sound is ready: {fmt_clock(total, 1)} of clip sound and music.")
        return True

    def _start_preview_audio_at(self, frame):
        if self._preview_stream is None:
            return False
        if not self._ensure_audio_sink():
            return False
        pos_ms = self._frame_ms(frame)
        sample = int(round(pos_ms * self._preview_stream.rate / 1000.0))
        self._preview_stream.seek_sample(sample, fade=True)
        self._audio_resume_restart = False
        self._preview_audio_failed = False
        try:
            self._preview_sink.stop()
            self._preview_sink.start(self._preview_stream)
            return True
        except Exception as exc:
            self._preview_audio_failed = True
            if hasattr(self, "lbl_sound"):
                self.lbl_sound.setText(f"Preview sound could not play: {exc}")
            return False

    def _seek_audio_to_playhead(self):
        """Move the sound stream to the playhead when the user clicks a new time."""
        pos_ms = self._frame_ms(self.playhead)
        paused = self._play_clock.is_paused()
        if self._preview_stream is not None:
            sample = int(round(pos_ms * self._preview_stream.rate / 1000.0))
            self._preview_stream.seek_sample(sample, fade=True)
        if self._preview_sink is not None:
            try:
                if paused:
                    self._preview_sink.stop()
                    self._audio_resume_restart = True
                else:
                    self._preview_sink.stop()
                    self._preview_sink.start(self._preview_stream)
            except Exception:
                self._preview_audio_failed = True
        self._play_clock.seek(pos_ms,
                              wait_for_audio=(self._preview_sink is not None))

    def _discard_preview_audio(self):
        self._close_audio_sink()
        self._preview_stream = None
        self._preview_mix = None
        self._preview_audio_key = None
        self._preview_audio_missing = False
        self._preview_audio_failed = False
        self._audio_resume_restart = False

    def _clear_preview_audio(self):
        self._discard_preview_audio()

    def _shutdown_audio(self):
        self.stop_play()
        self.shutdown_preview()
        self._discard_preview_audio()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize_timer"):
            self._resize_timer.start()

    # --- inspector -------------------------------------------------------
    def _clip_selected(self, track, index):
        self._project().selected = (track, index)
        self._rebuild_inspector()
        self.timeline.update()

    def _selected_clip(self):
        project = self.project
        if project is None:
            return None, None, -1
        track, index = project.selected
        target = project.overlays if track == "overlay" else project.clips
        if 0 <= index < len(target):
            return track, target[index], index
        return None, None, -1

    def _rebuild_inspector(self):
        if not hasattr(self, "inspector"):
            return
        self._inspector_guard = True
        _clear_qt_layout(self.inspector)
        project = self.project
        if project is None:
            label = QLabel("Start a video project first.")
            label.setWordWrap(True)
            self.inspector.addWidget(label)
            self._inspector_guard = False
            return
        profile = mode_profile(getattr(project, "genre", "normal"))
        mode = profile["mode"]
        mode_group = QGroupBox("WORKSTATION")
        mode_box = QVBoxLayout(mode_group)
        mode_name = QLabel("<b>%s</b>" % mode["label"])
        mode_box.addWidget(mode_name)
        if profile["aim"]:
            mode_aim = QLabel(profile["aim"])
            mode_aim.setWordWrap(True)
            mode_aim.setStyleSheet("color: #d4d4d8;")
            mode_box.addWidget(mode_aim)
        mode_note = QLabel(mode["note"])
        mode_note.setWordWrap(True)
        mode_note.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        mode_box.addWidget(mode_note)
        if profile["delivery"]:
            mode_delivery = QLabel("Delivery: " + profile["delivery"])
            mode_delivery.setWordWrap(True)
            mode_delivery.setStyleSheet("color: #a1a1aa; font-size: 11px;")
            mode_box.addWidget(mode_delivery)
        named_rows = getattr(project, "row_names", None) or {}
        if isinstance(named_rows, dict) and named_rows:
            mode_rows = QLabel("Sound rows: " + ", ".join(
                str(named_rows[key]) for key in sorted(named_rows)))
            mode_rows.setWordWrap(True)
            mode_rows.setStyleSheet("color: #a1a1aa; font-size: 11px;")
            mode_box.addWidget(mode_rows)
        mode_form = QFormLayout()
        spin_guide = QDoubleSpinBox()
        spin_guide.setRange(0.0, 60.0)
        spin_guide.setSingleStep(0.5)
        spin_guide.setDecimals(1)
        spin_guide.setSuffix(" s")
        spin_guide.setValue(float(getattr(project, "cut_guide", 0.0) or 0.0))
        spin_guide.setToolTip("Draw a guide line on the timeline at this beat. "
                              "0 turns the guide off.")
        spin_guide.valueChanged.connect(self._cut_guide_changed)
        mode_form.addRow("Cut guide:", spin_guide)
        spin_target = QDoubleSpinBox()
        spin_target.setRange(0.0, 7200.0)
        spin_target.setSingleStep(5.0)
        spin_target.setDecimals(1)
        spin_target.setSuffix(" s")
        spin_target.setValue(float(getattr(project, "target_seconds", 0.0) or 0.0))
        spin_target.setToolTip("The length to aim for. An amber line marks it on "
                               "the timeline. 0 turns the line off.")
        spin_target.valueChanged.connect(self._target_changed)
        mode_form.addRow("Target length:", spin_target)
        mode_frame = QLabel("%d x %d" % (project.width, project.height))
        mode_form.addRow("Frame:", mode_frame)
        mode_box.addLayout(mode_form)
        length = float(project.duration_seconds())
        target = float(getattr(project, "target_seconds", 0.0) or 0.0)
        if target > 0.1:
            gap = length - target
            text = "Edit: %s.  Target: %s." % (fmt_clock(length, 1),
                                                fmt_clock(target, 0))
            if abs(gap) >= 1.0:
                text += "  %s by %s." % ("Over" if gap > 0 else "Under",
                                          fmt_clock(abs(gap), 0))
            mode_left = QLabel(text)
            mode_left.setWordWrap(True)
            mode_left.setStyleSheet("color: %s; font-size: 11px;"
                                    % ("#fbbf24" if gap > 0 else "#a1a1aa"))
            mode_box.addWidget(mode_left)
        if profile["cues"]:
            cue_text = "; ".join("%s uses %s at %d %%" % (row, preset, level)
                                 for row, preset, level in profile["cues"])
            mode_cues = QLabel("Music cue: " + cue_text)
            mode_cues.setWordWrap(True)
            mode_cues.setStyleSheet("color: #a1a1aa; font-size: 11px;")
            mode_box.addWidget(mode_cues)
        btn_mode_music = QPushButton("Make the Music Bed")
        btn_mode_music.setToolTip("Write the music cue of this mode with the "
                                  "built-in sound maker")
        btn_mode_music.setEnabled(bool(profile["cues"]))
        btn_mode_music.clicked.connect(
            lambda _checked=False: self.make_mode_music())
        mode_box.addWidget(btn_mode_music)
        if profile["shots"]:
            btn_mode_shots = QPushButton("Add the Shot List")
            btn_mode_shots.setToolTip("Put the starter shots on the TEXT row as "
                                      "a plan")
            btn_mode_shots.clicked.connect(
                lambda _checked=False: self.add_mode_shots())
            mode_box.addWidget(btn_mode_shots)
        if profile["title_card"]:
            btn_mode_title = QPushButton("Add the Title Card")
            btn_mode_title.setToolTip("Put the project name on screen as a title")
            btn_mode_title.clicked.connect(
                lambda _checked=False: self.add_mode_title())
            mode_box.addWidget(btn_mode_title)
        btn_normal = QPushButton("Back to Normal mode")
        btn_normal.clicked.connect(lambda _checked=False: self._normal_mode())
        mode_box.addWidget(btn_normal)
        if profile["checks"]:
            mode_box.addWidget(QLabel("<b>Check list</b>"))
            ticks = getattr(project, "mode_checks", None) or {}
            for text in profile["checks"]:
                tick = QCheckBox(text)
                tick.setChecked(bool(ticks.get(text)))
                tick.setToolTip("Tick the step when it is done. The project keeps it.")
                tick.toggled.connect(
                    lambda on, label=text: self._mode_check_toggled(label, on))
                mode_box.addWidget(tick)
        self.inspector.addWidget(mode_group)

        clip_group = QGroupBox("CLIP")
        clip_box = QVBoxLayout(clip_group)
        track, clip, index = self._selected_clip()
        if clip is None:
            hint = QLabel("Click a clip on the timeline to trim it, add a transition "
                          "or change its sound.")
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #a1a1aa;")
            clip_box.addWidget(hint)
        else:
            info = QLabel(f"{clip.label}\n{track.upper()} track  •  "
                          f"{clip.length()} frames")
            info.setWordWrap(True)
            info.setStyleSheet("color: #d4d4d8;")
            clip_box.addWidget(info)
            form = QFormLayout()
            spin_start = QSpinBox()
            spin_start.setRange(0, 2000000)
            spin_start.setValue(clip.start)
            spin_start.setSuffix(" f")
            spin_start.valueChanged.connect(
                lambda value, c=clip: self._set_start(c, value))
            form.addRow("Starts at:", spin_start)
            spin_len = QSpinBox()
            spin_len.setRange(1, 2000000)
            spin_len.setValue(clip.length())
            spin_len.setSuffix(" f")
            spin_len.valueChanged.connect(
                lambda value, c=clip: self._set_length(c, value))
            form.addRow("Length:", spin_len)
            if clip.kind == "video":
                spin_in = QSpinBox()
                spin_in.setRange(0, max(0, clip.source_count - 1))
                spin_in.setValue(clip.in_frame)
                spin_in.setSuffix(" f")
                spin_in.valueChanged.connect(
                    lambda value, c=clip: self._set_in_point(c, value))
                form.addRow("Source starts:", spin_in)
            combo = QComboBox()
            for label, key in (("None", "none"), ("Fade from black", "fade"),
                               ("Dissolve with the clip before", "dissolve")):
                combo.addItem(label, key)
            combo.setCurrentIndex(max(0, combo.findData(clip.transition)))
            combo.currentIndexChanged.connect(
                lambda _row, c=clip, w=combo: self._set_transition(c, w.currentData()))
            form.addRow("Transition:", combo)
            spin_tf = QSpinBox()
            spin_tf.setRange(0, 240)
            spin_tf.setValue(int(clip.transition_frames))
            spin_tf.setSuffix(" f")
            spin_tf.valueChanged.connect(
                lambda value, c=clip: self._set_transition_frames(c, value))
            form.addRow("Transition length:", spin_tf)
            spin_opacity = QSpinBox()
            spin_opacity.setRange(0, 100)
            spin_opacity.setValue(int(round(clip.opacity * 100)))
            spin_opacity.setSuffix(" %")
            spin_opacity.valueChanged.connect(
                lambda value, c=clip: self._set_opacity(c, value))
            form.addRow("Opacity:", spin_opacity)
            spin_scale = QSpinBox()
            spin_scale.setRange(10, 100)
            spin_scale.setValue(int(round(clip.scale * 100)))
            spin_scale.setSuffix(" %")
            spin_scale.setToolTip("The size of this picture on the frame; the PIP track uses it too")
            spin_scale.valueChanged.connect(
                lambda value, c=clip: self._set_scale(c, value))
            form.addRow("Size:", spin_scale)
            spin_focus = QSpinBox()
            spin_focus.setRange(5, 95)
            spin_focus.setValue(int(round(float(getattr(clip, "focus_x", 0.5)) * 100)))
            spin_focus.setSuffix(" %")
            spin_focus.setToolTip(
                "The horizontal point to keep when a vertical 9:16 or square "
                "frame cuts the sides. 50% is the middle.")
            spin_focus.valueChanged.connect(
                lambda value, c=clip: self._set_focus_x(c, value))
            form.addRow("Focus point:", spin_focus)
            spin_blur = QSpinBox()
            spin_blur.setRange(0, 100)
            spin_blur.setValue(int(round(float(getattr(clip, "background_blur", 0.0)))))
            spin_blur.setSuffix(" %")
            spin_blur.setToolTip(
                "Blur a copy of the clip behind the full picture when the frame "
                "shape differs. 0% is off.")
            spin_blur.valueChanged.connect(
                lambda value, c=clip: self._set_background_blur(c, value))
            form.addRow("Background blur:", spin_blur)
            spin_volume = QSpinBox()
            spin_volume.setRange(0, 200)
            spin_volume.setValue(int(clip.volume))
            spin_volume.setSuffix(" %")
            spin_volume.valueChanged.connect(
                lambda value, c=clip: self._set_volume(c, value))
            form.addRow("Sound level:", spin_volume)
            clip_box.addLayout(form)
            row = QHBoxLayout()
            btn_split = QPushButton("Split")
            btn_split.setToolTip("Cut the selected clip at the playhead")
            btn_split.clicked.connect(self.split_selected)
            btn_delete = QPushButton("Delete")
            btn_delete.setToolTip("Remove the selected clip from the timeline")
            btn_delete.clicked.connect(self.delete_selected)
            btn_move = QPushButton("Send to PIP" if track == "main" else "Send to Main")
            btn_move.clicked.connect(self._move_selected)
            row.addWidget(btn_split)
            row.addWidget(btn_delete)
            row.addWidget(btn_move)
            clip_box.addLayout(row)
        self.inspector.addWidget(clip_group)

        captions = QGroupBox("TEXT && CAPTIONS")
        cap_box = QVBoxLayout(captions)
        self.caption_list = QListWidget()
        self.caption_list.setMaximumHeight(112)
        for i, cap in enumerate(project.captions):
            item = QListWidgetItem(f"{fmt_clock(float(cap.get('start', 0)), 1)}  "
                                   f"{str(cap.get('text', ''))[:34]}")
            item.setData(Qt.ItemDataRole.UserRole, i)
            self.caption_list.addItem(item)
        self.caption_list.itemDoubleClicked.connect(
            lambda item: self._caption_edit(int(item.data(Qt.ItemDataRole.UserRole))))
        cap_box.addWidget(self.caption_list)
        row = QHBoxLayout()
        btn_add = QPushButton("Add Text...")
        btn_add.clicked.connect(self._caption_add)
        btn_edit = QPushButton("Edit")
        btn_edit.clicked.connect(self._caption_edit_current)
        btn_del = QPushButton("Delete")
        btn_del.clicked.connect(self._caption_delete)
        row.addWidget(btn_add)
        row.addWidget(btn_edit)
        row.addWidget(btn_del)
        cap_box.addLayout(row)
        row = QHBoxLayout()
        btn_in = QPushButton("Import SRT...")
        btn_in.clicked.connect(self.import_captions)
        btn_out = QPushButton("Export SRT...")
        btn_out.clicked.connect(self.export_captions)
        row.addWidget(btn_in)
        row.addWidget(btn_out)
        cap_box.addLayout(row)
        btn_auto = QPushButton("Auto Transcribe...")
        btn_auto.setToolTip("Make captions from the sound with Whisper, when it is installed")
        btn_auto.clicked.connect(self.transcribe_captions)
        cap_box.addWidget(btn_auto)
        self.inspector.addWidget(captions)

        settings = QGroupBox("VIDEO")
        set_box = QVBoxLayout(settings)
        info = QLabel(f"{project.width} x {project.height}  •  "
                      f"{project.fps:.0f} fps  •  {fmt_clock(project.duration_seconds(), 1)}")
        info.setStyleSheet("color: #d4d4d8;")
        set_box.addWidget(info)
        self.edit_watermark = QLineEdit(project.watermark_text)
        self.edit_watermark.setPlaceholderText("Watermark text (optional)")
        self.edit_watermark.editingFinished.connect(self._watermark_changed)
        set_box.addWidget(self.edit_watermark)
        self.combo_watermark_preset = QComboBox()
        for label, _key, _size, _opacity in WATERMARK_PRESETS:
            self.combo_watermark_preset.addItem(label)
        try:
            chosen_preset = (project.watermark_preset
                             or brand_in_use(load_brand_kit()).get(
                                 "watermark_preset")
                             or WATERMARK_PRESETS[0][0])
        except Exception:
            chosen_preset = WATERMARK_PRESETS[0][0]
        row_preset = self.combo_watermark_preset.findText(chosen_preset)
        if row_preset >= 0:
            self.combo_watermark_preset.setCurrentIndex(row_preset)
        self.combo_watermark_preset.setToolTip(
            "Where the watermark sits and how strong it is")
        self.combo_watermark_preset.currentTextChanged.connect(
            self._watermark_preset_changed)
        set_box.addWidget(self.combo_watermark_preset)
        music = project.music_path or "No music bed"
        self.lbl_music = QLabel(os.path.basename(music) if project.music_path else music)
        self.lbl_music.setWordWrap(True)
        self.lbl_music.setStyleSheet("color: #a1a1aa;")
        set_box.addWidget(self.lbl_music)
        row = QHBoxLayout()
        btn_music = QPushButton("Choose Music...")
        btn_music.clicked.connect(self.add_music)
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_music)
        row.addWidget(btn_music)
        row.addWidget(btn_clear)
        set_box.addLayout(row)
        form = QFormLayout()
        spin_music = QSpinBox()
        spin_music.setRange(0, 100)
        spin_music.setValue(int(project.music_volume))
        spin_music.setSuffix(" %")
        spin_music.valueChanged.connect(self._music_volume_changed)
        form.addRow("Music level:", spin_music)
        check_duck = QCheckBox("Duck the music under the clip sound")
        check_duck.setChecked(bool(project.duck_music))
        check_duck.toggled.connect(self._duck_changed)
        form.addRow("", check_duck)
        for number in sorted({int(item.get("row", 1) or 1)
                              for item in project.audio_clips}):
            if number <= 0:
                continue
            levels = [int(item.get("volume", 100))
                      for item in project.audio_clips
                      if int(item.get("row", 1) or 1) == number]
            spin_row = QSpinBox()
            spin_row.setRange(0, 100)
            spin_row.setSuffix(" %")
            spin_row.setValue(int(levels[0]) if levels else 100)
            spin_row.setToolTip("How loud the sound on audio row %d is"
                                % (number + 1))
            spin_row.valueChanged.connect(
                lambda value, row=number: self._audio_row_level_changed(row, value))
            form.addRow("Audio row %d level:" % (number + 1), spin_row)
        set_box.addLayout(form)
        row = QHBoxLayout()
        btn_save = QPushButton("Save Project...")
        btn_save.clicked.connect(self.save_project)
        btn_open = QPushButton("Open Project...")
        btn_open.clicked.connect(self.open_project)
        btn_thumb = QPushButton("Thumbnail...")
        btn_thumb.clicked.connect(self.save_thumbnail)
        row.addWidget(btn_save)
        row.addWidget(btn_open)
        set_box.addLayout(row)
        set_box.addWidget(btn_thumb)
        self.inspector.addWidget(settings)
        self.inspector.addStretch(1)
        self._inspector_guard = False

    def _move_selected(self):
        track, clip, index = self._selected_clip()
        if clip is None:
            self._say("Select a clip first.")
            return
        to_track = "overlay" if track == "main" else "main"
        moved = self.project.move_clip(track, index, to_track)
        if moved is None:
            return
        if to_track == "overlay" and moved.scale >= 0.95:
            moved.scale = 0.34
        elif to_track == "main" and moved.scale < 0.95:
            moved.scale = 1.0
        target = self.project.overlays if to_track == "overlay" else self.project.clips
        self.project.selected = (to_track, target.index(moved))
        self._mark_dirty()
        self.refresh()
        self._say("The clip is now on the " +
                  ("PIP" if to_track == "overlay" else "main") + " track.")

    def _set_start(self, clip, value):
        if self._inspector_guard:
            return
        clip.start = max(0, int(value))
        self._clip_changed()

    def _set_length(self, clip, value):
        if self._inspector_guard:
            return
        clip.set_length(max(1, int(value)))
        self._clip_changed()

    def _set_in_point(self, clip, value):
        if self._inspector_guard:
            return
        clip.set_in_point(value)
        self._clip_changed()

    def _set_transition(self, clip, key):
        if self._inspector_guard:
            return
        clip.transition = str(key or "none")
        self._clip_changed()

    def _set_transition_frames(self, clip, value):
        if self._inspector_guard:
            return
        clip.transition_frames = max(0, int(value))
        self._clip_changed()

    def _set_opacity(self, clip, value):
        if self._inspector_guard:
            return
        clip.opacity = max(0.0, min(1.0, float(value) / 100.0))
        self._clip_changed()

    def _set_scale(self, clip, value):
        if self._inspector_guard:
            return
        clip.scale = max(0.05, min(1.0, float(value) / 100.0))
        self._clip_changed()

    def _set_volume(self, clip, value):
        if self._inspector_guard:
            return
        clip.volume = max(0, min(200, int(value)))
        self._clip_changed()

    def _set_focus_x(self, clip, value):
        if self._inspector_guard:
            return
        clip.focus_x = max(0.05, min(0.95, float(value) / 100.0))
        self._clip_changed()

    def _set_background_blur(self, clip, value):
        if self._inspector_guard:
            return
        clip.background_blur = max(0.0, min(100.0, float(value)))
        self._clip_changed()

    def _clip_changed(self):
        self._mark_dirty()
        self._update_transport()
        self.timeline.update()
        self.update_preview()

    def _timeline_moved(self):
        if self.project is None:
            return
        self._mark_dirty()
        self._update_transport()
        self.timeline.set_playhead(self.playhead)
        self.update_preview()

    def _watermark_changed(self):
        if self.project is None or self._inspector_guard:
            return
        self.project.watermark_text = self.edit_watermark.text().strip()
        self._mark_dirty()
        self.update_preview()

    def _watermark_preset_changed(self, text):
        if self.project is None or self._inspector_guard:
            return
        self.project.watermark_preset = str(text or "")
        self._mark_dirty()
        self.update_preview()

    def _clear_music(self):
        if self.project is None:
            return
        self.project.music_path = ""
        self._mark_dirty()
        self.refresh()
        self._say("The music bed is gone.")

    def _music_volume_changed(self, value):
        if self.project is None or self._inspector_guard:
            return
        self.project.music_volume = int(value)
        self._mark_dirty()

    def _audio_row_level_changed(self, row, value):
        """Set the level of every sound on one extra audio row."""
        if self.project is None or self._inspector_guard:
            return
        row = max(1, int(row or 1))
        linked = self._linked_item(row)
        if linked is not None and self.app is not None:
            if self.app._set_linked_level(linked, int(value)):
                self.timeline.update()
                self._mark_dirty()
            return
        changed = False
        for item in self.project.audio_clips:
            if int(item.get("row", 1) or 1) == row:
                item["volume"] = max(0, min(100, int(value)))
                changed = True
        if not changed:
            return
        self.project.touch()
        self._mark_dirty()
        self.timeline.update()
        self._say("Audio row %d level: %d%%." % (row + 1, int(value)))

    def _duck_changed(self, checked):
        if self.project is None or self._inspector_guard:
            return
        self.project.duck_music = bool(checked)
        self._mark_dirty()

    # --- talking-head helpers -------------------------------------------
    def helper_jump_cuts(self):
        project = self.project
        if project is None or not project.clips:
            self._say("Add a video clip first.")
            return []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            cuts = project.detect_jump_cuts()
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"Jump cuts did not run: {exc}")
            return []
        QApplication.restoreOverrideCursor()
        if cuts:
            self._mark_dirty()
            self.refresh()
            self._say("Jump cuts: split the main clips at %d place(s) where "
                      "the picture changed." % len(cuts))
        else:
            self._say("No jump cuts found in the main clips.")
        return cuts

    def helper_trim_silence(self):
        project = self.project
        if project is None or not project.clips:
            self._say("Add a clip first.")
            return {"removed": [], "removed_seconds": 0.0, "cuts": 0}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            report = project.trim_silence()
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"Silence trim did not run: {exc}")
            return {"removed": [], "removed_seconds": 0.0, "cuts": 0}
        QApplication.restoreOverrideCursor()
        if report.get("cuts"):
            self._mark_dirty()
            self.refresh()
            self._say("Silence trim removed %.1f s in %d place(s)."
                      % (float(report.get("removed_seconds", 0.0)),
                         int(report.get("cuts", 0))))
        else:
            self._say("No long silent gaps found in the sound.")
        return report

    def helper_auto_reframe(self):
        project = self.project
        if project is None or not project.clips:
            self._say("Add a clip first.")
            return {}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            focuses = project.auto_reframe_916()
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._say(f"Auto reframe did not run: {exc}")
            return {}
        QApplication.restoreOverrideCursor()
        self._mark_dirty()
        self.refresh()
        self._say("Reframed to 1080 x 1920 and set the focus point of %d "
                  "clip(s)." % len(focuses))
        return focuses

    def helper_blur_background(self, amount=65):
        project = self.project
        if project is None or not project.clips:
            self._say("Add a clip first.")
            return 0
        count = project.blur_background(amount)
        if count:
            self._mark_dirty()
            self.refresh()
            self._say("Background blur %d%% is on %d main clip(s). Adjust it "
                      "in the clip inspector." % (int(round(float(amount))), count))
        return count

    # --- clip and caption actions ---------------------------------------
    def split_selected(self):
        if self.project is None:
            return
        made = self.project.split_at(self.playhead)
        if made is None:
            self._say("Put the playhead inside a clip to split it.")
            return
        if made in self.project.clips:
            self.project.selected = ("main", self.project.clips.index(made))
        self._mark_dirty()
        self.refresh()
        self._say("The clip is now two clips.")

    def delete_selected(self):
        project = self.project
        if project is None:
            return
        track, index = project.selected
        if project.remove_clip(track, index):
            project.selected = (track, -1)
            self._mark_dirty()
            self.refresh()
            self._say("The clip is gone.")
        else:
            self._say("Select a clip first.")

    def _caption_add(self):
        if self.project is None:
            return
        start = self.playhead / float(self.project.fps)
        dialog = CaptionDialog(
            start=start, end=start + 2.5, parent=self,
            style=str(getattr(self.project, "caption_style", "caption") or "caption"))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values["text"]:
            return
        self.project.add_caption(values["text"], values["start"], values["end"],
                                 values["style"], values["size"], values)
        self._mark_dirty()
        self.refresh()
        self._say("Text added. Double-click it on the TEXT track to change it.")

    def _caption_edit_current(self):
        if not hasattr(self, "caption_list") or self.caption_list.currentItem() is None:
            self._say("Pick a caption in the list first.")
            return
        self._caption_edit(int(self.caption_list.currentItem().data(
            Qt.ItemDataRole.UserRole)))

    def _caption_edit(self, index):
        if self.project is None or not (0 <= index < len(self.project.captions)):
            return
        cap = self.project.captions[index]
        dialog = CaptionDialog(cap, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values["text"]:
            self.project.remove_caption(index)
        else:
            cap.update(values)
            self.project.captions.sort(key=lambda c: float(c.get("start", 0)))
            self.project.touch()
        self._mark_dirty()
        self.refresh()

    def _caption_delete(self):
        if not hasattr(self, "caption_list") or self.caption_list.currentItem() is None:
            self._say("Pick a caption in the list first.")
            return
        index = int(self.caption_list.currentItem().data(Qt.ItemDataRole.UserRole))
        if self.project is not None and self.project.remove_caption(index):
            self._mark_dirty()
            self.refresh()

    def transcribe_captions(self):
        """Make captions from the sound with Whisper, when it is installed."""
        project = self.project
        if project is None or not project.has_content():
            self._say("Add a clip first.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            import faster_whisper  # noqa: F401
            backend = "faster"
        except Exception:
            try:
                import whisper  # noqa: F401
                backend = "whisper"
            except Exception:
                QApplication.restoreOverrideCursor()
                QMessageBox.information(
                    self, "Auto Transcribe",
                    "Auto transcribe needs a speech model. Install one of these "
                    "in a terminal, then try again:\n\n"
                    "pip install faster-whisper\n\nor\n\npip install openai-whisper\n\n"
                    "The model downloads the first time and needs internet.")
                return
        QApplication.restoreOverrideCursor()
        music = project.music_path
        project.music_path = ""
        try:
            audio = project.build_audio(project.duration_seconds())
        finally:
            project.music_path = music
        if audio is None:
            QMessageBox.information(self, "Auto Transcribe",
                                    "The timeline has no sound to listen to.")
            return
        temp_dir = tempfile.mkdtemp(prefix="omnipixel_speech_")
        wav = os.path.join(temp_dir, "speech.wav")
        progress = QProgressDialog(
            "Listening to the sound. The first run also downloads the model...",
            "", 0, 0, self)
        progress.setWindowTitle("Auto Transcribe")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.show()
        QApplication.processEvents()
        found = []
        error = ""
        try:
            write_wav(wav, audio[0], audio[1], bit_depth=16)
            if backend == "faster":
                from faster_whisper import WhisperModel
                model = WhisperModel("base", device="cpu", compute_type="int8")
                segments, _info = model.transcribe(wav, vad_filter=True)
                for segment in segments:
                    text = str(getattr(segment, "text", "")).strip()
                    if text:
                        found.append((float(segment.start), float(segment.end), text))
            else:
                import whisper
                model = whisper.load_model("base")
                result = model.transcribe(wav)
                for segment in result.get("segments", []):
                    text = str(segment.get("text", "")).strip()
                    if text:
                        found.append((float(segment.get("start", 0)),
                                      float(segment.get("end", 0)), text))
        except Exception as exc:
            error = str(exc)
        finally:
            progress.close()
            shutil.rmtree(temp_dir, ignore_errors=True)
        if error:
            QMessageBox.critical(self, "Auto Transcribe",
                                 "The speech model did not finish:\n" + error[:500])
            return
        if not found:
            QMessageBox.information(self, "Auto Transcribe",
                                    "No speech was found in the sound.")
            return
        for start, end, text in found:
            project.add_caption(text, start, end)
        self._mark_dirty()
        self.refresh()
        self._say(f"Auto transcribe made {len(found)} captions. Check the words "
                  "before you export.")

    def import_captions(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Captions", "",
                                              "SubRip captions (*.srt);;All Files (*)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
            found = parse_srt(text)
        except Exception as exc:
            QMessageBox.critical(self, "Captions", f"Could not read the file:\n{exc}")
            return
        for cap in found:
            self.project.add_caption(cap[2], cap[0], cap[1])
        self._mark_dirty()
        self.refresh()
        self._say(f"Added {len(found)} captions from {os.path.basename(path)}.")

    def export_captions(self):
        if self.project is None or not self.project.captions:
            self._say("There are no captions to write.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Captions",
                                              os.path.join(data_subfolder("exports"),
                                                           "captions.srt"),
                                              "SubRip captions (*.srt)")
        if not path:
            return
        if not path.lower().endswith(".srt"):
            path += ".srt"
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(make_srt(self.project.captions))
            self._say(f"Wrote {os.path.basename(path)}.")
        except Exception as exc:
            QMessageBox.critical(self, "Captions", f"Could not write the file:\n{exc}")

    # --- files -----------------------------------------------------------
    def save_project(self):
        project = self.project
        if project is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Video Project",
            os.path.join(data_subfolder("projects"),
                         (project.title or "video") + ".omvp"),
            "OmniPixel Video Project (*.omvp)")
        if not path:
            return
        if not path.lower().endswith(".omvp"):
            path += ".omvp"
        try:
            project.save(path)
        except Exception as exc:
            QMessageBox.critical(self, "Save Video Project", f"Could not save:\n{exc}")
            return
        if self.app is not None:
            self.app._doc_name = project.title
            self.app._dirty = False
            self.app._sync_tab_name()
            self.app._update_title()
            self.app._add_recent(path)
            self.app._remember_media(path)
            self.app.current_project_path = path
            self.app._snapshot_version(path)
            self.app.docs[self.app.current_doc] = self.app._capture_doc()
        self._say(f"Saved {os.path.basename(path)}.")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Video Project", "",
                                              "OmniPixel Video Project (*.omvp);;All Files (*)")
        if not path:
            return
        try:
            project = VideoProject.load(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open Video Project", f"Could not open:\n{exc}")
            return
        if self.app is not None:
            self.app._open_video_editor(project=project)

    def save_thumbnail(self):
        project = self.project
        if project is None or not project.has_content():
            self._say("Add a clip before you make a thumbnail.")
            return
        title, ok = QInputDialog.getText(self, "Thumbnail",
                                         "Words on the thumbnail:",
                                         QLineEdit.EchoMode.Normal, project.title)
        if not ok:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the Thumbnail",
            os.path.join(default_export_folder(self),
                         (project.title or "video") + "-thumbnail.png"),
            "PNG picture (*.png);;JPEG picture (*.jpg)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".png"
        try:
            rgb = project.render_frame(self.playhead, (1280, 720))
            brand = brand_in_use(load_brand_kit())
            if title.strip():
                rgb = draw_text_block(rgb, title.strip(), "lower",
                                      brand.get("accent"), brand.get("font"),
                                      1.0)
            rgb = draw_text_block(rgb, brand.get("handle", ""), "caption",
                                  brand.get("accent"), brand.get("font"), 0.45)
            image = Image.fromarray(rgb)
            if os.path.splitext(path)[1].lower() in (".jpg", ".jpeg"):
                image.save(path, quality=93, optimize=True)
            else:
                image.save(path)
            self._say(f"Wrote the thumbnail {os.path.basename(path)}.")
        except Exception as exc:
            QMessageBox.critical(self, "Thumbnail", f"Could not write the picture:\n{exc}")

    # --- export ----------------------------------------------------------
    def _progress_dialog(self, label, total):
        dialog = QProgressDialog(label, "Stop", 0, max(1, total), self)
        dialog.setWindowTitle("Video")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setValue(0)
        dialog.show()
        QApplication.processEvents()
        return dialog

    def _run_export(self, path, width, height, fps, with_audio=True,
                    options=None):
        project = self.project
        if project is None:
            return False
        total = max(1, int(round(project.duration_seconds() * fps)))
        dialog = self._progress_dialog("Rendering the video...", total)

        def progress(index, count):
            dialog.setMaximum(max(1, count))
            dialog.setValue(index)
            QApplication.processEvents()
            return not dialog.wasCanceled()

        try:
            ok = project.write_video(path, (width, height), fps, with_audio,
                                     progress, options)
        except Exception as exc:
            dialog.close()
            QMessageBox.critical(self, "Export Video", f"The video was not written:\n{exc}")
            return False
        dialog.close()
        if not ok:
            self._say("The export stopped.")
            return False
        self._say(f"Wrote {os.path.basename(path)}.")
        return True

    def export_video(self):
        project = self.project
        if project is None or not project.has_content():
            self._say("Add a clip first.")
            return
        dialog = VideoExportDialog(project, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width, height, fps, path, audio, variants = dialog.values()
        if not path:
            self._say("Pick a file name first.")
            return
        folder = os.path.dirname(path) or data_subfolder("exports")
        if not os.path.isdir(folder):
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception as exc:
                QMessageBox.critical(self, "Export Video", f"Could not make the folder:\n{exc}")
                return
        if not self._run_export(path, width, height, fps, audio):
            return
        message = f"Saved:\n{path}"
        if variants:
            stem, ext = os.path.splitext(path)
            for label, vw, vh in (("9x16", 1080, 1920), ("1x1", 1080, 1080)):
                extra = f"{stem}_{label}{ext or '.mp4'}"
                if self._run_export(extra, vw, vh, fps, audio):
                    message += f"\n{extra}"
        QMessageBox.information(self, "Export Video", message)

    @staticmethod
    def _remembered_export(values):
        """The Save As plan that the project keeps for the next window."""
        settings = dict(values.get("options") or {})
        for key in ("ext", "width", "height", "fps", "audio", "variants",
                    "poster", "open_folder"):
            if key in values:
                settings[key] = values[key]
        return settings

    def save_as_video(self):
        """Save the video as any file type, size, quality and sound."""
        project = self.project
        if project is None or not project.has_content():
            self._say("Add a clip first.")
            return
        dialog = VideoSaveAsDialog(project, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        path = values.get("path") or ""
        if not path:
            self._say("Pick a file name first.")
            return
        folder = os.path.dirname(path) or data_subfolder("exports")
        if not os.path.isdir(folder):
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception as exc:
                QMessageBox.critical(self, "Save the Video As",
                                     "Could not make the folder:\n%s" % exc)
                return
        options = values["options"]
        if not self._run_export(path, values["width"], values["height"],
                                values["fps"], values["audio"], options):
            return
        saved = [path]
        if values["variants"]:
            stem, ext = os.path.splitext(path)
            for label, vw, vh in (("9x16", 1080, 1920), ("1x1", 1080, 1080)):
                extra = "%s_%s%s" % (stem, label, ext or ".mp4")
                if self._run_export(extra, vw, vh, values["fps"],
                                    values["audio"], options):
                    saved.append(extra)
        if values["poster"]:
            poster = os.path.splitext(path)[0] + "-poster.png"
            try:
                rgb = project.render_frame(0, (1280, 720))
                Image.fromarray(rgb).save(poster)
                saved.append(poster)
            except Exception:
                pass
        if values["remember"]:
            project.export_options = self._remembered_export(values)
            project.touch()
            self._mark_dirty()
        if values["open_folder"]:
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        QMessageBox.information(self, "Save the Video As",
                                "Saved:\n" + "\n".join(saved))
        self._say("Wrote %s." % os.path.basename(path))

    def publish(self):
        project = self.project
        if project is None or not project.has_content():
            self._say("Add a clip first.")
            return
        dialog = PublishDialog(project, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values:
            return
        name, path, width, height, audio = values
        if not self._run_export(path, width, height, project.fps, audio):
            return
        page = UPLOAD_PAGES.get(name)
        if page:
            QDesktopServices.openUrl(QUrl(page))
        QMessageBox.information(
            self, "Publish",
            f"The file is ready:\n{path}\n\nThe upload page is open in your browser. "
            "Choose the file there.")

    # --- recording -------------------------------------------------------
    def record_capture(self, mode="screen"):
        """Open the one record window, then start a screen or webcam take."""
        if not find_ffmpeg():
            QMessageBox.information(self, "Record",
                                    "Recording needs ffmpeg. Install imageio-ffmpeg "
                                    "or put ffmpeg on the PATH.")
            return
        if self._recording is not None:
            control = self._recording.get("control")
            if control is not None:
                control.show()
                control.raise_()
            return
        dialog = CaptureDialog(self, mode=mode)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = dialog.values()
        path = options.get("path") or ""
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".mp4"
            options["path"] = path
        folder = os.path.dirname(path) or data_subfolder("exports")
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception as exc:
            QMessageBox.critical(self, "Record", f"Could not make the folder:\n{exc}")
            return
        if os.path.exists(path):
            answer = QMessageBox.question(
                self, "Record", f"{os.path.basename(path)} already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            command = build_record_command(dialog.ffmpeg, options)
        except ValueError as exc:
            QMessageBox.warning(self, "Record", str(exc))
            return
        if options.get("countdown", 0):
            screen = (options.get("screen") or {}).get("screen")
            countdown = CountdownDialog(int(options["countdown"]), screen, self)
            countdown.start()
            if countdown.exec() != QDialog.DialogCode.Accepted:
                return
        self._start_recording(command, options)

    def _start_recording(self, command, options):
        fd, log_path = tempfile.mkstemp(prefix="omnipixel_record_", suffix=".log",
                                        dir=data_subfolder("logs"))
        log = os.fdopen(fd, "wb")
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            log.close()
            try:
                os.unlink(log_path)
            except Exception:
                pass
            QMessageBox.critical(self, "Record", f"Could not start the recorder:\n{exc}")
            return
        finally:
            if not log.closed:
                log.close()
        project = self._project()
        app = self.app
        if app is not None:
            try:
                doc = app.docs[app.current_doc]
                doc.video_project = project
                doc.video_playhead = self.playhead
                app.docs[app.current_doc] = doc
            except Exception:
                pass
        screen = self._control_screen(options)
        selected_screen = (options.get("screen") or {}).get("screen")
        if options.get("mode") != "screen":
            bar_note = "This bar stays outside the webcam picture."
        elif selected_screen is None or selected_screen is screen:
            bar_note = "This bar is inside the picture. Drag it to a corner."
        else:
            bar_note = "This bar is on another screen, so it stays out of the recording."
        fixed = int(options.get("seconds", 10)) if options.get("fixed", True) else 0
        label = ("Screen recording" if options.get("mode") == "screen" else
                 "Webcam recording") + " — " + os.path.basename(options["path"])
        # Keep the bar independent of the video tab, so it stays visible (and
        # can stop the take) after the user switches to another project.
        control = RecordingControl(label, fixed, screen, None, note=bar_note)
        control.stopRequested.connect(self._stop_recording)
        self._recording = {
            "process": process, "path": options["path"], "options": options,
            "log": log_path, "control": control, "project": project,
            "stopped": False, "finished": False,
        }
        control.start()
        self._record_poll.start()
        self._say("Recording. Use Stop on the small red bar when you are done.")

    def _poll_recording(self):
        rec = self._recording
        if rec is not None and not rec.get("finished"):
            if rec["process"].poll() is not None:
                self._finish_recording()

    def _stop_recording(self):
        rec = self._recording
        if rec is None or rec.get("finished") or rec.get("stopping"):
            return
        rec["stopping"] = True
        process = rec["process"]
        if process.poll() is None:
            try:
                if process.stdin is not None:
                    process.stdin.write(b"q")
                    process.stdin.flush()
            except Exception:
                pass
            try:
                process.wait(timeout=6)
            except Exception:
                try:
                    process.terminate()
                    process.wait(timeout=3)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass
        rec["user_stopped"] = True
        self._finish_recording()

    def _finish_recording(self):
        rec = self._recording
        if rec is None or rec.get("finished"):
            return
        rec["finished"] = True
        self._record_poll.stop()
        control = rec.get("control")
        if control is not None:
            try:
                control.finish()
            except Exception:
                pass
        path = rec["path"]
        process = rec["process"]
        log_path = rec["log"]
        error = ""
        try:
            with open(log_path, "rb") as handle:
                error = handle.read().decode("utf-8", "replace").strip()
        except Exception:
            pass
        try:
            os.unlink(log_path)
        except Exception:
            pass
        self._recording = None
        if not os.path.isfile(path) or os.path.getsize(path) < 1000:
            QMessageBox.critical(self, "Record",
                                 "The recording did not make a video file.\n"
                                 + ffmpeg_user_text(error)[-700:])
            return
        if process.returncode not in (0, None) and not rec.get("user_stopped"):
            QMessageBox.critical(self, "Record",
                                 "The recorder stopped with an error.\n"
                                 + ffmpeg_user_text(error)[-700:])
            return
        if rec["options"].get("add", True):
            project = rec.get("project") or self._project()
            if not self._add_recording_clip(project, path):
                return
            self._say(f"Recording added to the timeline: {os.path.basename(path)}")
        else:
            self._say(f"Recording saved: {os.path.basename(path)}")

    def _add_recording_clip(self, project, path):
        """Add a finished take to the video document that started it."""
        app = self.app
        target_doc = None
        if app is not None:
            for candidate in app.docs:
                if getattr(candidate, "video_project", None) is project:
                    target_doc = candidate
                    break
            if target_doc is None:
                self._say(f"Recording saved, but its video tab was closed: "
                          f"{os.path.basename(path)}")
                return False
        try:
            clip = project.add_media(path)
            target = project.clips
            if clip is not None and clip in target:
                project.selected = ("main", target.index(clip))
        except Exception as exc:
            QMessageBox.warning(self, "Record",
                                "The recording saved, but it could not be added "
                                f"to the timeline:\n{exc}")
            return False
        if app is None:
            return True
        if target_doc is None:
            return True
        app._remember_media(path)
        target_doc.dirty = True
        target_doc.doc_name = project.title
        target_doc.video_project = project
        try:
            index = app.docs.index(target_doc)
        except ValueError:
            return True
        app.docs[index] = target_doc
        app.tab_bar.blockSignals(True)
        app.tab_bar.setTabText(index, target_doc.title())
        app.tab_bar.blockSignals(False)
        if index == app.current_doc:
            app._dirty = True
            app._doc_name = project.title
            if self.project is not project:
                self.project = project
                self.timeline.set_project(project)
            self.refresh()
            app._sync_tab_name()
            app._update_title()
        return True

    def _control_screen(self, options):
        """Put the stop bar on a free screen so a one-screen take stays clean."""
        primary = QApplication.primaryScreen()
        if options.get("mode") != "screen":
            return primary
        selected = (options.get("screen") or {}).get("screen")
        if selected is None:
            return primary
        try:
            monitors = record_monitors()
        except Exception:
            return selected
        def same(first, second):
            if first is second:
                return True
            return (first is not None and second is not None and
                    first.name() == second.name() and first.geometry() == second.geometry())
        others = [item for item in monitors if item.get("screen") is not None
                  and not same(item["screen"], selected)]
        if not others:
            return selected or primary
        for item in others:
            if item.get("primary"):
                return item["screen"]
        return others[0]["screen"]

    def _abort_recording(self):
        """Stop the recorder when the app closes, but keep the file."""
        rec = self._recording
        if rec is None:
            return
        rec["finished"] = True
        self._record_poll.stop()
        control = rec.get("control")
        if control is not None:
            try:
                control.finish()
            except Exception:
                pass
        process = rec.get("process")
        if process is not None and process.poll() is None:
            try:
                if process.stdin is not None:
                    process.stdin.write(b"q")
                    process.stdin.flush()
                process.wait(timeout=3)
            except Exception:
                try:
                    process.terminate()
                except Exception:
                    pass
        try:
            os.unlink(rec.get("log", ""))
        except Exception:
            pass
        self._recording = None

use_live_globals(globals())
