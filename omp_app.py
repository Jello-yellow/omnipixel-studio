"""Main application window."""

from omp_core.runtime import bind_live_globals, use_live_globals

bind_live_globals(globals())

class OmniPixelApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("OmniPixel Studio — Photoshop-Class Image Editor")
        self.resize(*DEFAULT_WINDOW_SIZE)
        self._fit_to_screen()
        self.engine = PhotoshopEngine()
        self.sliders = {}
        self.slider_labels = {}
        self.checkboxes = {}
        self.history = []
        self.redo_stack = []
        self.selection_outline = []
        self.clip_layer = None
        self.clip_patch = None
        self._move_layer_start = None
        self.png_filter = "PNG (*.png)"
        self.brush_presets = [list(p) for p in BRUSH_PRESETS]
        self.pen_mode = "Path"
        self.recent_path = os.path.join(data_subfolder("config"), "recent.json")
        self.recent_files = self._load_recent()
        self._preview_thread = None
        self._preview_composite = None
        self._preview_fingerprint = None
        self._preview_job_scale = 0.0
        # The preview engine lives between jobs, so its tile cache stays warm.
        self._preview_engine_box = {"engine": None}
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._run_preview_job)
        self._pending_preview = None
        self._preview_cache = None
        self.recorded_steps = []
        self.recording = False
        self.recent_colors = []
        self.docs = []
        self.current_doc = 0
        self._syncing_tabs = False
        self._autosaved_version = -1
        self._doc_name = "Untitled"
        self.autosave_path = os.path.join(data_subfolder("autosave"), "autosave.omp")
        self.autosave_meta_path = self.autosave_path + ".json"
        self._dirty = False
        self.tools_path = os.path.join(data_subfolder("config"), "tools.json")
        self.shortcuts_path = os.path.join(data_subfolder("config"),
                                           "shortcuts.json")
        self._shortcut_actions = {}
        self._shortcut_meta = {}
        self._shortcut_defaults = {}
        self._shortcut_order = []
        self.shortcut_overrides = {}
        self.tool_order = [t[2] for t in DEFAULT_TOOLS]
        self.tool_hidden = set()
        self.tool_cols = 1
        self.tool_place = "left"
        self.auto_update = True
        self._tool_last_width = -1
        self._load_tool_layout()
        self.video = None
        self.anim = None
        self._thumb_cache = {}
        self._thumb_source = None
        self._thumb_count = -1
        self.anim_export_type = "gif"
        self.frame_mode = None
        self.video_index = 0
        self.frame_items = []
        self.strip_move_mode = False
        self.strip_sel = set()
        self.strip_drag = False
        self._strip_slot = -1
        self._strip_press_global = None
        self._strip_anchor = None
        self._strip_from_selected = False
        self._shake_phase = 0
        self.drag_ghost = None
        self._drop_slot = -1
        self.hold_timer = QTimer(self)
        self.hold_timer.setSingleShot(True)
        self.hold_timer.setInterval(400)
        self.hold_timer.timeout.connect(self._strip_enter_move)
        self.shake_timer = QTimer(self)
        self.shake_timer.setInterval(90)
        self.shake_timer.timeout.connect(self._shake_tick)
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.play_timer.timeout.connect(self._play_next)
        self._video_slider_guard = False
        self._video_frame_version = -1
        self.brand = load_brand_kit()
        self.media_files = load_media_list()
        self.current_project_path = None
        self.profiles_path = os.path.join(data_subfolder("config"),
                                          "profiles.json")
        if os.path.isfile(self.profiles_path):
            self.profiles = creator.load_profiles(self.profiles_path)
        else:
            self.profiles = creator.default_profiles(self.brand)
        self.resume_workspace = True
        self.workspace_index_path = os.path.join(data_subfolder("config"),
                                                 "workspace.json")
        self.workspace_dir = data_subfolder("workspace")
        if os.path.isfile(self.workspace_index_path):
            self.resume_workspace = self._workspace_resume_enabled()

        self._setup_ui()
        self._setup_menu()
        self._build_shortcut_registry()
        self._load_shortcuts()
        self._apply_dark_theme()
        self._update_tool_options(getattr(self.canvas, "active_tool", "brush"))
        self._make_new_document(1280, 800)
        self.docs = [self._capture_doc()]
        self.current_doc = 0
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(self.docs[0].title())
        self.tab_bar.blockSignals(False)
        self.tab_name_timer = QTimer(self)
        self.tab_name_timer.setInterval(400)
        self.tab_name_timer.timeout.connect(self._sync_tab_name)
        self.tab_name_timer.start()
        self.update_swatches()
        self._autosave_thread = None
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(120000)
        self.autosave_timer.timeout.connect(self._autosave_timer_tick)
        self.autosave_timer.start()
        QTimer.singleShot(900, self._startup_restore)
        QTimer.singleShot(2500, self._run_first_hardware_test)

    # ---------- UI ----------
    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #18181b; color: #f4f4f5;
                font-family: 'Segoe UI', sans-serif; }
            QMenuBar { background-color: #18181b; }
            QMenuBar::item:selected { background-color: #27272a; }
            QMenu { background-color: #1f1f23; border: 1px solid #3f3f46; }
            QMenu::item:selected { background-color: #2563eb; }
            QPushButton { background-color: #27272a; border: 1px solid #3f3f46;
                padding: 6px 10px; border-radius: 5px; font-weight: bold; }
            QPushButton:hover { background-color: #3f3f46; }
            QPushButton:checked { background-color: #2563eb; border-color: #3b82f6; color: white; }
            QPushButton#primary { background-color: #2563eb; border: none; color: white; }
            QPushButton#primary:hover { background-color: #1d4ed8; }
            QGroupBox { border: 1px solid #27272a; border-radius: 6px; margin-top: 10px;
                padding-top: 8px; font-weight: bold; color: #a1a1aa; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QComboBox, QListWidget, QLineEdit, QSpinBox, QDoubleSpinBox {
                background-color: #27272a; border: 1px solid #3f3f46; border-radius: 4px;
                padding: 4px; }
            QTabWidget::pane { border: 1px solid #27272a; }
            QTabBar::tab { background: #27272a; padding: 6px 10px; }
            QTabBar::tab:selected { background: #2563eb; }
            QScrollArea { border: none; }
        """)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(4, 4, 4, 4)

        # LEFT TOOL DOCK
        tool_dock = QWidget()
        self.tool_dock = tool_dock
        tool_dock.setMinimumWidth(150)
        tool_layout = QVBoxLayout(tool_dock)
        tool_layout.setContentsMargins(2, 2, 2, 2)
        tool_layout.setSpacing(3)

        lbl_tools = QLabel("TOOLS")
        lbl_tools.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_tools.setStyleSheet("color: #a1a1aa; font-weight: bold;")
        tool_layout.addWidget(lbl_tools)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_buttons = {}
        self.tool_buttons_box = QWidget()
        self.tool_buttons_layout = QGridLayout(self.tool_buttons_box)
        self.tool_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.tool_buttons_layout.setSpacing(3)
        for name, shortcut, key in DEFAULT_TOOLS:
            btn = QPushButton(name)
            btn.setIcon(make_tool_icon(key))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            btn.setMinimumHeight(28)
            btn.setToolTip(f"{name} ({shortcut})" if shortcut else name)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet("font-size: 11px; padding: 3px 4px; text-align: left;")
            if key == "brush":
                btn.setChecked(True)
            btn.clicked.connect(lambda checked, k=key: self._select_tool(k))
            self.tool_group.addButton(btn)
            self.tool_buttons[key] = btn
        tool_layout.addWidget(self.tool_buttons_box)
        self._apply_tool_layout()

        # Colors
        color_row = QHBoxLayout()
        self.btn_fg = QPushButton()
        self.btn_fg.setFixedSize(38, 28)
        self.btn_fg.clicked.connect(self._pick_foreground)
        self.btn_bg = QPushButton()
        self.btn_bg.setFixedSize(38, 28)
        self.btn_bg.clicked.connect(self._pick_background)
        btn_swap = QPushButton("⇄")
        btn_swap.setFixedSize(34, 28)
        btn_swap.clicked.connect(self._swap_colors)
        color_row.addWidget(self.btn_fg)
        color_row.addWidget(self.btn_bg)
        color_row.addWidget(btn_swap)
        tool_layout.addLayout(color_row)

        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(2)
        for rgb in ((0, 0, 0), (255, 255, 255), (229, 57, 53), (251, 140, 0),
                    (253, 216, 53), (67, 160, 71), (30, 136, 229), (57, 73, 171),
                    (142, 36, 170), (216, 27, 96)):
            b = QPushButton()
            b.setFixedSize(16, 16)
            b.setStyleSheet(
                f"background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]});"
                " border: 1px solid #3f3f46; border-radius: 3px;")
            b.setToolTip("%02X%02X%02X" % rgb)
            b.clicked.connect(lambda checked=False, c=rgb: self._use_swatch(c))
            swatch_row.addWidget(b)
        tool_layout.addLayout(swatch_row)

        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(2)
        self.recent_buttons = []
        for _i in range(10):
            b = QPushButton()
            b.setFixedSize(16, 16)
            b.setStyleSheet("background-color: #27272a; border: 1px dashed #3f3f46;"
                            " border-radius: 3px;")
            b.setEnabled(False)
            b.clicked.connect(lambda checked=False, w=b: self._use_recent(w))
            self.recent_row.addWidget(b)
            self.recent_buttons.append(b)
        tool_layout.addLayout(self.recent_row)

        self.lbl_brush_size = QLabel("Size: 25px")
        self.slider_brush = QSlider(Qt.Orientation.Horizontal)
        self.slider_brush.setRange(1, 400)
        self.slider_brush.setValue(25)
        self.slider_brush.valueChanged.connect(self.set_brush_size)
        tool_layout.addWidget(self.lbl_brush_size)
        tool_layout.addWidget(self.slider_brush)

        self.lbl_hardness = QLabel("Hardness: 80%")
        self.slider_hardness = QSlider(Qt.Orientation.Horizontal)
        self.slider_hardness.setRange(0, 100)
        self.slider_hardness.setValue(80)
        self.slider_hardness.valueChanged.connect(self._change_hardness)
        tool_layout.addWidget(self.lbl_hardness)
        tool_layout.addWidget(self.slider_hardness)

        self.lbl_flow = QLabel("Opacity: 100%")
        self.slider_flow = QSlider(Qt.Orientation.Horizontal)
        self.slider_flow.setRange(1, 100)
        self.slider_flow.setValue(100)
        self.slider_flow.valueChanged.connect(self._change_flow)
        tool_layout.addWidget(self.lbl_flow)
        tool_layout.addWidget(self.slider_flow)

        brush_group = QGroupBox("BRUSH PRESET")
        brush_layout = QVBoxLayout(brush_group)
        self.combo_preset = QComboBox()
        self.combo_preset.setMinimumWidth(130)
        self.combo_preset.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_preset.setMinimumContentsLength(10)
        for preset in self.brush_presets:
            self.combo_preset.addItem(preset[0])
        self.combo_preset.currentIndexChanged.connect(self.apply_brush_preset)
        brush_layout.addWidget(self.combo_preset)

        brush_layout.addWidget(QLabel("Mode:"))
        self.combo_brush_mode = QComboBox()
        self.combo_brush_mode.addItems(BRUSH_MODES)
        self.combo_brush_mode.setCurrentText("Normal")
        self.combo_brush_mode.setMinimumWidth(112)
        self.combo_brush_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_brush_mode.setMinimumContentsLength(8)
        self.combo_brush_mode.currentTextChanged.connect(self._change_brush_mode)
        brush_layout.addWidget(self.combo_brush_mode)

        self.lbl_spacing = QLabel("Spacing: 10%")
        self.slider_spacing = QSlider(Qt.Orientation.Horizontal)
        self.slider_spacing.setRange(1, 200)
        self.slider_spacing.setValue(10)
        self.slider_spacing.valueChanged.connect(self._change_spacing)
        brush_layout.addWidget(self.lbl_spacing)
        brush_layout.addWidget(self.slider_spacing)

        self.lbl_scatter = QLabel("Scatter: 0%")
        self.slider_scatter = QSlider(Qt.Orientation.Horizontal)
        self.slider_scatter.setRange(0, 100)
        self.slider_scatter.setValue(0)
        self.slider_scatter.valueChanged.connect(self._change_scatter)
        brush_layout.addWidget(self.lbl_scatter)
        brush_layout.addWidget(self.slider_scatter)

        self.lbl_roundness = QLabel("Roundness: 100%")
        self.slider_roundness = QSlider(Qt.Orientation.Horizontal)
        self.slider_roundness.setRange(10, 100)
        self.slider_roundness.setValue(100)
        self.slider_roundness.valueChanged.connect(self._change_roundness)
        brush_layout.addWidget(self.lbl_roundness)
        brush_layout.addWidget(self.slider_roundness)

        self.lbl_angle = QLabel("Angle: 0 deg")
        self.slider_angle = QSlider(Qt.Orientation.Horizontal)
        self.slider_angle.setRange(0, 180)
        self.slider_angle.setValue(0)
        self.slider_angle.valueChanged.connect(self._change_angle)
        brush_layout.addWidget(self.lbl_angle)
        brush_layout.addWidget(self.slider_angle)

        self.lbl_taper = QLabel("Taper: 0%")
        self.slider_taper = QSlider(Qt.Orientation.Horizontal)
        self.slider_taper.setRange(0, 100)
        self.slider_taper.setValue(0)
        self.slider_taper.valueChanged.connect(self._change_taper)
        brush_layout.addWidget(self.lbl_taper)
        brush_layout.addWidget(self.slider_taper)

        self.chk_pressure = QCheckBox("Use pen pressure")
        self.chk_pressure.toggled.connect(self._toggle_pressure)
        brush_layout.addWidget(self.chk_pressure)

        self.chk_dual = QCheckBox("Dual tip")
        self.chk_dual.toggled.connect(self._toggle_dual)
        brush_layout.addWidget(self.chk_dual)

        self.lbl_dual_size = QLabel("Dual size: 50%")
        self.slider_dual_size = QSlider(Qt.Orientation.Horizontal)
        self.slider_dual_size.setRange(5, 100)
        self.slider_dual_size.setValue(50)
        self.slider_dual_size.valueChanged.connect(self._change_dual_size)
        brush_layout.addWidget(self.lbl_dual_size)
        brush_layout.addWidget(self.slider_dual_size)

        self.lbl_dual_opacity = QLabel("Dual opacity: 60%")
        self.slider_dual_opacity = QSlider(Qt.Orientation.Horizontal)
        self.slider_dual_opacity.setRange(5, 100)
        self.slider_dual_opacity.setValue(60)
        self.slider_dual_opacity.valueChanged.connect(self._change_dual_opacity)
        brush_layout.addWidget(self.lbl_dual_opacity)
        brush_layout.addWidget(self.slider_dual_opacity)

        self.lbl_stab = QLabel("Stabilizer: 0%")
        self.slider_stab = QSlider(Qt.Orientation.Horizontal)
        self.slider_stab.setRange(0, 95)
        self.slider_stab.setValue(0)
        self.slider_stab.valueChanged.connect(self._change_stab)
        brush_layout.addWidget(self.lbl_stab)
        brush_layout.addWidget(self.slider_stab)

        self.lbl_pcurve = QLabel("Pressure curve: 1.0")
        self.slider_pcurve = QSlider(Qt.Orientation.Horizontal)
        self.slider_pcurve.setRange(30, 300)
        self.slider_pcurve.setValue(100)
        self.slider_pcurve.valueChanged.connect(self._change_pcurve)
        brush_layout.addWidget(self.lbl_pcurve)
        brush_layout.addWidget(self.slider_pcurve)

        btn_save_preset = QPushButton("Save Preset...")
        btn_save_preset.clicked.connect(self.save_brush_preset)
        brush_layout.addWidget(btn_save_preset)
        tool_layout.addWidget(brush_group)

        pen_group = QGroupBox("PEN && PATHS")
        pen_layout = QVBoxLayout(pen_group)
        pen_layout.addWidget(QLabel("Mode:"))
        self.combo_pen_mode = QComboBox()
        self.combo_pen_mode.addItems(["Path", "Shape", "Selection"])
        self.combo_pen_mode.setMinimumWidth(112)
        self.combo_pen_mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_pen_mode.setMinimumContentsLength(8)
        self.combo_pen_mode.currentTextChanged.connect(self._change_pen_mode)
        pen_layout.addWidget(self.combo_pen_mode)
        self.btn_pen_color = QPushButton("Pen Color...")
        self.btn_pen_color.setToolTip(
            "Choose the color for the pen fill and stroke.")
        self.btn_pen_color.clicked.connect(self._pick_pen_color)
        pen_layout.addWidget(self.btn_pen_color)
        btn_pen_new = QPushButton("New Path")
        btn_pen_new.setToolTip("Finish this line and start another one.")
        btn_pen_new.clicked.connect(self.path_new)
        pen_layout.addWidget(btn_pen_new)
        btn_path_sel = QPushButton("Make Selection")
        btn_path_sel.clicked.connect(self.path_make_selection)
        btn_path_fill = QPushButton("Fill Path")
        btn_path_fill.clicked.connect(self.path_fill)
        btn_path_stroke = QPushButton("Stroke Path")
        btn_path_stroke.clicked.connect(self.path_stroke)
        btn_path_del = QPushButton("Delete Path")
        btn_path_del.clicked.connect(self.path_delete)
        btn_path_del_all = QPushButton("Delete All Paths")
        btn_path_del_all.clicked.connect(self.path_delete_all)
        for b in (btn_path_sel, btn_path_fill, btn_path_stroke, btn_path_del,
                  btn_path_del_all):
            pen_layout.addWidget(b)
        btn_pen_del_point = QPushButton("Delete Point")
        btn_pen_del_point.setToolTip("Remove the selected pen point (Delete key)")
        btn_pen_del_point.clicked.connect(self.pen_delete_point)
        pen_layout.addWidget(btn_pen_del_point)
        lbl_pen_hint = QLabel("Each line is a separate path. Press New Path or "
                              "Enter to start another. Click a line to select it.")
        lbl_pen_hint.setStyleSheet("color: #71717a; font-size: 10px;")
        lbl_pen_hint.setWordWrap(True)
        pen_layout.addWidget(lbl_pen_hint)
        tool_layout.addWidget(pen_group)

        # Options that belong to one kind of tool. They hide for other tools.
        self.brush_option_widgets = [
            self.lbl_brush_size, self.slider_brush,
            self.lbl_flow, self.slider_flow, brush_group]
        # Hardness only matters for tools that paint with a brush tip.
        self.hardness_option_widgets = [self.lbl_hardness, self.slider_hardness]
        self.pen_option_widgets = [pen_group]

        self.combo_crop_ratio = QComboBox()
        self.combo_crop_ratio.addItems(["Crop: Free", "Crop: 1:1", "Crop: 4:3",
                                        "Crop: 3:2", "Crop: 16:9", "Crop: 5:4"])
        self.combo_crop_ratio.currentTextChanged.connect(self._change_crop_ratio)
        tool_layout.addWidget(self.combo_crop_ratio)

        btn_apply_crop = QPushButton("Apply Crop")
        btn_apply_crop.clicked.connect(self._apply_crop)
        tool_layout.addWidget(btn_apply_crop)
        self.crop_option_widgets = [self.combo_crop_ratio, btn_apply_crop]

        btn_clear_sel = QPushButton("Deselect")
        btn_clear_sel.clicked.connect(self._deselect)
        tool_layout.addWidget(btn_clear_sel)

        btn_magic_bg = QPushButton("Magic Cutout")
        btn_magic_bg.setIcon(make_tool_icon("cutout"))
        btn_magic_bg.clicked.connect(self._magic_remove_bg)
        tool_layout.addWidget(btn_magic_bg)

        btn_remove_bg = QPushButton("Remove BG...")
        btn_remove_bg.setIcon(make_tool_icon("cutout"))
        btn_remove_bg.clicked.connect(self.remove_background)
        tool_layout.addWidget(btn_remove_bg)

        # The converters live in the menus, not in this panel.
        tool_layout.addStretch()
        tool_scroll = QScrollArea()
        tool_scroll.setWidgetResizable(True)
        tool_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tool_scroll.setMinimumWidth(190)
        tool_scroll.setWidget(tool_dock)
        tool_layout.activate()
        self.tool_scroll = tool_scroll
        tool_scroll.viewport().installEventFilter(self)

        # The tool panel sits in a dock, so it can go left, right, bottom or float.
        self.tool_dock_widget = QDockWidget("Tools", self)
        self.tool_dock_widget.setObjectName("toolDock")
        self.tool_dock_widget.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.tool_dock_widget.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea |
            Qt.DockWidgetArea.RightDockWidgetArea |
            Qt.DockWidgetArea.BottomDockWidgetArea)
        self.tool_dock_widget.setWidget(tool_scroll)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tool_dock_widget)
        self._apply_tool_placement(self.tool_place, save=False)

        # CENTER
        center_layout = QVBoxLayout()
        # One row for every top button.
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)

        btn_open = QPushButton("Open")
        btn_open.setToolTip("Open an image or a RAW file (Ctrl+O)")
        btn_open.clicked.connect(self.open_image)
        btn_new = QPushButton("New")
        btn_new.setToolTip("Start a new blank canvas")
        btn_new.clicked.connect(self.new_blank_canvas)
        btn_add_layer = QPushButton("+ Layer")
        btn_add_layer.setToolTip("Add an image as a new layer")
        btn_add_layer.clicked.connect(self.import_image_as_layer)
        btn_size = QPushButton("Size")
        btn_size.setToolTip("Change the image size (Ctrl+Alt+I)")
        btn_size.clicked.connect(self._image_size)
        self.btn_split = QPushButton("Before/After")
        self.btn_split.setToolTip("Show the picture before and after the edits")
        self.btn_split.setCheckable(True)
        self.btn_split.toggled.connect(self.toggle_split_view)
        btn_reset = QPushButton("Reset")
        btn_reset.setToolTip("Reset all edits")
        btn_reset.clicked.connect(self.reset_edits)
        btn_undo = QPushButton("Undo")
        btn_undo.setToolTip("Undo the last change (Ctrl+Z)")
        btn_undo.clicked.connect(self.undo)
        btn_redo = QPushButton("Redo")
        btn_redo.setToolTip("Redo the change (Ctrl+Shift+Z or Ctrl+Y)")
        btn_redo.clicked.connect(self.redo)
        btn_export = QPushButton("Export...")
        btn_export.setObjectName("primary")
        btn_export.clicked.connect(self.export_image)

        for wid in (btn_open, btn_new, btn_add_layer, btn_size, self.btn_split,
                    btn_reset, btn_undo, btn_redo):
            top_bar.addWidget(wid)
        top_bar.addStretch()
        top_bar.addWidget(btn_export)
        # PROJECT TABS — one tab for each open project. Tabs stay above the buttons.
        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(False)
        self.tab_bar.setMovable(True)
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.currentChanged.connect(self._tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.customContextMenuRequested.connect(self._tab_menu)
        btn_new_tab = QPushButton("+")
        btn_new_tab.setFixedWidth(36)
        btn_new_tab.setToolTip("Start another project in a new tab")
        btn_new_tab.clicked.connect(lambda: self.add_tab())

        # FreeCAD keeps the document tabs at the bottom, with a Start tab first.
        self.start_tab_bar = QTabBar()
        self.start_tab_bar.setExpanding(False)
        self.start_tab_bar.setDrawBase(False)
        self.start_tab_bar.addTab("Start")
        self.start_tab_bar.setToolTip("Show the Start page")
        self.start_tab_bar.tabBarClicked.connect(
            lambda _index: self._start_tab())
        tab_style = ("QTabBar::tab { background: #27272b; color: #d4d4d8;"
                     " padding: 4px 12px; border: 1px solid #3f3f46;"
                     " border-bottom: none; }"
                     "QTabBar::tab:selected { background: #3a3a42;"
                     " color: #ffffff; }")

        self.tab_bar.setStyleSheet(tab_style)
        self.start_tab_bar.setStyleSheet(tab_style)

        # FreeCAD puts the document tabs under the view, with a Start tab first.
        tab_row = QHBoxLayout()
        tab_row.setSpacing(2)
        tab_row.addWidget(self.start_tab_bar)
        tab_row.addWidget(self.tab_bar, stretch=1)
        tab_row.addWidget(btn_new_tab)
        self.doc_tab_row = tab_row
        self.top_bar_widget = QWidget()
        self.top_bar_widget.setLayout(top_bar)
        center_layout.addWidget(self.top_bar_widget)

        self.canvas = PhotoshopCanvas(self)
        self.view3d = ObjectEditor3D(self)
        self.audio_editor = AudioEditor(self)
        self.video_workspace = VideoWorkspace(self)
        self.video_workspace.setSizePolicy(QSizePolicy.Policy.Ignored,
                                           QSizePolicy.Policy.Ignored)
        self.video_workspace.setVisible(False)
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(self.canvas)
        self.center_stack.addWidget(self.view3d)
        self.center_stack.addWidget(self.audio_editor)
        self.setAcceptDrops(True)
        center_layout.addWidget(self.center_stack, stretch=1)
        center_layout.addLayout(self.doc_tab_row)

        # VIDEO FRAME MODE
        self.video_panel = QWidget()
        panel_col = QVBoxLayout(self.video_panel)
        panel_col.setContentsMargins(0, 0, 0, 0)
        panel_col.setSpacing(2)
        video_row = QHBoxLayout()
        video_row.setContentsMargins(0, 0, 0, 0)
        video_row.setSpacing(4)
        btn_video_open = QPushButton("Add Video...")
        btn_video_open.setToolTip("Pick a video and put it on the timeline")
        btn_video_open.clicked.connect(self.add_video_frames)
        self.btn_video_play = QPushButton("Play")
        self.btn_video_play.setToolTip("Play the frames at this frame rate")
        self.btn_video_play.clicked.connect(self.toggle_play)
        self.onion_combo = QComboBox()
        for text, key in ONION_MODES:
            self.onion_combo.addItem(text, key)
        self.onion_combo.setToolTip(
            "Show the frames before or after this one, faint, while you edit")
        self.onion_combo.setMinimumWidth(200)
        self.onion_combo.setCurrentIndex(1)
        self.onion_combo.setItemData(
            1, "Show the frame before this one, faint", Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.setItemData(
            2, "Show the frames before and after this one, faint", Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.setItemData(
            3, "As Both, with red for the frame before and green for the frame after",
            Qt.ItemDataRole.ToolTipRole)
        self.onion_combo.currentIndexChanged.connect(self._update_onion)
        self.btn_frame_add = QPushButton("Add Frame")
        self.btn_frame_add.setToolTip("Put a plain white frame after this one")
        self.btn_frame_add.clicked.connect(self.add_frame)
        self.btn_frame_copy = QPushButton("Copy Frame")
        self.btn_frame_copy.setToolTip("Copy this frame and put the copy after it")
        self.btn_frame_copy.clicked.connect(self.copy_frame)
        self.video_slider = QSlider(Qt.Orientation.Horizontal)
        self.video_slider.setRange(0, 0)
        self.video_slider.setMinimumWidth(120)
        self.video_slider.valueChanged.connect(self._video_seek)
        self.video_label = QLabel("No video open")
        self.video_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        # A fixed width stops the bar from growing when the frame number gains a digit.
        self.video_label.setFixedWidth(170)
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_video_save = QPushButton("Save Frame...")
        btn_video_save.setToolTip("Save the frame on the canvas as a picture")
        btn_video_save.clicked.connect(self._video_save_frame)
        self.video_fps = QDoubleSpinBox()
        self.video_fps.setRange(1.0, 120.0)
        self.video_fps.setDecimals(2)
        self.video_fps.setSingleStep(1.0)
        self.video_fps.setValue(24.0)
        self.video_fps.setFixedWidth(74)
        self.video_fps.setToolTip("Frames per second of the exported video")
        btn_video_export = QPushButton("Export Video")
        btn_video_export.setToolTip("Write the video again with your edited frames")
        btn_video_export.clicked.connect(self._video_export)
        for wid in (btn_video_open, self.btn_video_play, self.onion_combo,
                    self.btn_frame_add, self.btn_frame_copy):
            video_row.addWidget(wid)
        video_row.addWidget(self.video_slider, stretch=1)
        video_row.addWidget(self.video_label)
        video_row.addWidget(QLabel("FPS:"))
        video_row.addWidget(self.video_fps)
        video_row.addWidget(btn_video_save)
        video_row.addWidget(btn_video_export)
        btn_video_close = QPushButton("Close")
        btn_video_close.setToolTip("Leave the animation or video mode")
        btn_video_close.clicked.connect(self.close_video_frames)
        video_row.addWidget(btn_video_close)
        panel_col.addLayout(video_row)

        # Frame film strip: the frames before and after the current one.
        self.filmstrip = QWidget()
        strip_row = QHBoxLayout(self.filmstrip)
        strip_row.setContentsMargins(0, 0, 0, 0)
        strip_row.setSpacing(4)
        strip_row.addStretch(1)
        self.thumb_buttons = []
        for slot in range(9):
            thumb = QPushButton()
            thumb.setFixedSize(86, 62)
            thumb.setIconSize(QSize(80, 54))
            thumb.setCheckable(True)
            thumb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            thumb.clicked.connect(lambda checked=False, s=slot: self._filmstrip_pick(s))
            thumb.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            thumb.customContextMenuRequested.connect(
                lambda pos, s=slot: self._filmstrip_menu(s, pos))
            thumb.setMouseTracking(True)
            thumb.installEventFilter(self)
            strip_row.addWidget(thumb)
            self.thumb_buttons.append(thumb)
        strip_row.addStretch(1)
        panel_col.addWidget(self.filmstrip)
        self.video_panel.setVisible(False)
        center_layout.addWidget(self.video_panel)

        bottom_bar = QHBoxLayout()
        self.status_label = QLabel("Ready — Brush active. Alt+Click samples a color.")
        self.status_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        self.zoom_label = QLabel("Zoom: fit")
        self.zoom_label.setStyleSheet("color: #a1a1aa; font-size: 12px;")
        btn_zoom_out = QPushButton("−")
        btn_zoom_out.setFixedWidth(34)
        btn_zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1 / 1.25))
        btn_zoom_in = QPushButton("+")
        btn_zoom_in.setFixedWidth(34)
        btn_zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        btn_fit = QPushButton("Fit")
        btn_fit.setFixedWidth(58)
        btn_fit.clicked.connect(self.canvas.fit_to_window)
        bottom_bar.addWidget(self.status_label, stretch=1)
        bottom_bar.addWidget(btn_zoom_out)
        bottom_bar.addWidget(btn_zoom_in)
        bottom_bar.addWidget(self.zoom_label)
        bottom_bar.addWidget(btn_fit)
        self.bottom_bar_widget = QWidget()
        self.bottom_bar_widget.setLayout(bottom_bar)
        center_layout.addWidget(self.bottom_bar_widget)

        root_layout.addLayout(center_layout, stretch=1)

        # RIGHT PANEL
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(380)
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)

        # LAYERS
        layer_group = QGroupBox("LAYERS && BLEND MODES")
        layer_layout = QVBoxLayout(layer_group)

        self.layer_list = LayerListWidget()
        self.layer_list.setFixedHeight(150)
        self.layer_list.setToolTip(
            "Click the eye at the start of a row to show or hide that layer")
        self.layer_list.currentRowChanged.connect(self._on_layer_selected)
        self.layer_list.eye_clicked.connect(self._toggle_layer_from_eye)
        self.layer_list.itemDoubleClicked.connect(self._on_layer_double_clicked)
        layer_layout.addWidget(self.layer_list)

        blend_row = QHBoxLayout()
        self.combo_blend = QComboBox()
        self.combo_blend.addItems(BLEND_MODES)
        self.combo_blend.currentTextChanged.connect(self._on_blend_changed)
        blend_row.addWidget(QLabel("Blend:"))
        blend_row.addWidget(self.combo_blend, stretch=1)
        layer_layout.addLayout(blend_row)

        op_row = QHBoxLayout()
        self.lbl_layer_op = QLabel("100%")
        self.slider_layer_op = QSlider(Qt.Orientation.Horizontal)
        self.slider_layer_op.setRange(0, 100)
        self.slider_layer_op.setValue(100)
        self.slider_layer_op.sliderPressed.connect(lambda: self._push_history())
        self.slider_layer_op.valueChanged.connect(self._on_opacity_changed)
        op_row.addWidget(QLabel("Opacity:"))
        op_row.addWidget(self.slider_layer_op, stretch=1)
        op_row.addWidget(self.lbl_layer_op)
        layer_layout.addLayout(op_row)

        row1 = QHBoxLayout()
        btn_new_layer = QPushButton("+ Layer")
        btn_new_layer.clicked.connect(self._create_blank_layer)
        btn_dup_layer = QPushButton("Duplicate")
        btn_dup_layer.clicked.connect(self._duplicate_layer)
        btn_del_layer = QPushButton("Delete")
        btn_del_layer.clicked.connect(self._delete_layer)
        row1.addWidget(btn_new_layer)
        row1.addWidget(btn_dup_layer)
        row1.addWidget(btn_del_layer)
        layer_layout.addLayout(row1)

        row2 = QHBoxLayout()
        btn_vis_layer = QPushButton("Eye")
        btn_vis_layer.clicked.connect(self._toggle_layer_visibility)
        btn_up = QPushButton("▲")
        btn_up.clicked.connect(lambda: self._move_layer(1))
        btn_down = QPushButton("▼")
        btn_down.clicked.connect(lambda: self._move_layer(-1))
        btn_merge = QPushButton("Merge")
        btn_merge.setToolTip("Merge Down (Ctrl+E)")
        btn_merge.clicked.connect(self._merge_down)
        for w in (btn_vis_layer, btn_up, btn_down, btn_merge):
            row2.addWidget(w)
        layer_layout.addLayout(row2)

        row3 = QHBoxLayout()
        btn_mask = QPushButton("Mask Sel.")
        btn_mask.setToolTip("Add a layer mask from the selection")
        btn_mask.clicked.connect(self._add_mask)
        btn_rm_mask = QPushButton("Drop Mask")
        btn_rm_mask.clicked.connect(self._remove_mask)
        btn_apply_mask = QPushButton("Apply Mask")
        btn_apply_mask.clicked.connect(self._apply_mask)
        for w in (btn_mask, btn_rm_mask, btn_apply_mask):
            row3.addWidget(w)
        layer_layout.addLayout(row3)

        group_row = QHBoxLayout()
        self.combo_group = QComboBox()
        self.combo_group.addItem("No Group")
        self.combo_group.currentTextChanged.connect(self._assign_group)
        group_row.addWidget(QLabel("Group:"))
        group_row.addWidget(self.combo_group, stretch=1)
        btn_group_new = QPushButton("+ Group")
        btn_group_new.clicked.connect(self._new_group)
        group_row.addWidget(btn_group_new)
        layer_layout.addLayout(group_row)

        group_row2 = QHBoxLayout()
        btn_group_hide = QPushButton("Hide / Show")
        btn_group_hide.clicked.connect(self._toggle_group_visible)
        btn_group_rename = QPushButton("Rename")
        btn_group_rename.clicked.connect(self._rename_group)
        btn_group_del = QPushButton("Ungroup")
        btn_group_del.clicked.connect(self._delete_group)
        for b in (btn_group_hide, btn_group_rename, btn_group_del):
            group_row2.addWidget(b)
        layer_layout.addLayout(group_row2)

        self.chk_clip = QCheckBox("Clip to layer below")
        self.chk_clip.toggled.connect(self._toggle_clip)
        layer_layout.addWidget(self.chk_clip)

        gop_row = QHBoxLayout()
        gop_row.addWidget(QLabel("Group opacity:"))
        self.slider_group_op = QSlider(Qt.Orientation.Horizontal)
        self.slider_group_op.setRange(0, 100)
        self.slider_group_op.setValue(100)
        self.slider_group_op.valueChanged.connect(self._change_group_opacity)
        gop_row.addWidget(self.slider_group_op, stretch=1)
        layer_layout.addLayout(gop_row)

        gblend_row = QHBoxLayout()
        gblend_row.addWidget(QLabel("Group blend:"))
        self.combo_group_blend = QComboBox()
        self.combo_group_blend.addItems(BLEND_MODES)
        self.combo_group_blend.currentTextChanged.connect(self._change_group_blend)
        gblend_row.addWidget(self.combo_group_blend, stretch=1)
        layer_layout.addLayout(gblend_row)

        panel_layout.addWidget(layer_group)

        # ADJUSTMENT TABS
        tabs = QTabWidget()
        tone_tab = QWidget()
        tone_layout = QVBoxLayout(tone_tab)
        self._add_slider(tone_layout, "Exposure", "exposure", -300, 300, 0, 0.01)
        self._add_slider(tone_layout, "Contrast", "contrast", 20, 300, 100, 0.01)
        self._add_slider(tone_layout, "Highlights", "highlights", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Shadows", "shadows", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Whites", "whites", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Blacks", "blacks", -100, 100, 0, 0.01)
        self._add_slider(tone_layout, "Gamma", "gamma", 20, 300, 100, 0.01)
        self._add_slider(tone_layout, "Clarity", "clarity", 0, 200, 0, 0.01)
        tabs.addTab(tone_tab, "Tone")

        color_tab = QWidget()
        color_layout = QVBoxLayout(color_tab)
        self._add_slider(color_layout, "Temperature", "temperature", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Tint", "tint", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Hue Shift", "hue", -180, 180, 0, 1)
        self._add_slider(color_layout, "Saturation", "saturation", 0, 300, 100, 0.01)
        self._add_slider(color_layout, "Vibrance", "vibrance", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Lightness", "lightness", -100, 100, 0, 0.01)
        self._add_slider(color_layout, "Dehaze", "dehaze", 0, 100, 0, 0.01)
        tabs.addTab(color_tab, "Color")

        detail_tab = QWidget()
        detail_layout = QVBoxLayout(detail_tab)
        self._add_slider(detail_layout, "Sharpness", "sharpness", 0, 200, 0, 0.01)
        self._add_slider(detail_layout, "Noise Reduction", "noise_reduction", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Micro De-Blur", "deblur_strength", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Vignette", "vignette", -100, 100, 0, 0.01)
        self._add_slider(detail_layout, "Film Grain", "grain", 0, 100, 0, 0.01)
        self._add_slider(detail_layout, "Posterize Levels", "posterize_levels", 0, 32, 0, 1)
        tabs.addTab(detail_tab, "Effects")

        labs_tab = QWidget()
        labs_layout = QVBoxLayout(labs_tab)
        self._add_slider(labs_layout, "3D Relight", "relight_intensity", 0, 150, 0, 0.01)
        self._add_slider(labs_layout, "Light X", "relight_x", 0, 100, 50, 0.01)
        self._add_slider(labs_layout, "Light Y", "relight_y", 0, 100, 50, 0.01)
        btn_style = QPushButton("Load 'Style DNA' Reference")
        btn_style.clicked.connect(self.load_style_ref)
        labs_layout.addWidget(btn_style)
        self._add_slider(labs_layout, "Style DNA Strength", "style_dna_strength", 0, 100, 0, 0.01)
        labs_layout.addStretch()
        tabs.addTab(labs_tab, "Labs")

        panel_layout.addWidget(tabs)

        # TOGGLES
        fx_group = QGroupBox("COLOR MODES && EXPORT MAPS")
        fx_layout = QVBoxLayout(fx_group)
        for key, label in (("grayscale", "Monochrome / B&W"),
                           ("invert", "Invert Negative"),
                           ("sepia", "Sepia Tone")):
            cb = QCheckBox(label)
            cb.stateChanged.connect(lambda s, k=key: self._toggle_param(k, s == 2))
            self.checkboxes[key] = cb
            fx_layout.addWidget(cb)
        btn_normal = QPushButton("Export Normal Map (.PNG)")
        btn_normal.setToolTip("Export a 3D normal map as PNG")
        btn_normal.clicked.connect(self.export_normal_map)
        btn_height = QPushButton("Export Height Map (.PNG)")
        btn_height.setToolTip("Export a height / depth map as PNG")
        btn_height.clicked.connect(self.export_height_map)
        fx_layout.addWidget(btn_normal)
        fx_layout.addWidget(btn_height)
        panel_layout.addWidget(fx_group)

        panel_layout.addStretch()
        scroll.setWidget(panel)
        panel_layout.activate()
        scroll.setFixedWidth(min(520, max(400, panel.minimumSizeHint().width() + 26)))
        root_layout.addWidget(scroll)
        self.right_scroll = scroll
        # The mouse wheel must not change the sliders, numbers or lists here.
        self.right_wheel_guard = WheelGuard(scroll, self)
        self._no_wheel_widgets = set()
        for kind in (QSlider, QSpinBox, QDoubleSpinBox, QComboBox):
            for widget in panel.findChildren(kind):
                widget.installEventFilter(self.right_wheel_guard)
                self._no_wheel_widgets.add(widget)
        QTimer.singleShot(0, self._apply_tool_layout)

    def _setup_menu(self):
        bar = self.menuBar()

        m_file = bar.addMenu("&File")
        self._action(m_file, "New Canvas", self.new_blank_canvas, "Ctrl+N")
        self._action(m_file, "Open Image / RAW...", self.open_image, "Ctrl+O")
        self._action(m_file, "Import Image as Layer...", self.import_image_as_layer, "Ctrl+Shift+O")
        self._action(m_file, "Open 3D Object (STL / OBJ)...",
                     lambda: self.open_3d_object(), "Ctrl+Shift+3")
        m_file.addSeparator()
        self.m_recent = m_file.addMenu("Open Recent")
        self._refresh_recent_menu()
        m_file.addSeparator()
        self._action(m_file, "Open Project (.omp)...", self.open_project, "Ctrl+Alt+O")
        self._action(m_file, "Save Project (.omp)...", self.save_project, "Ctrl+S")
        m_file.addSeparator()
        self._action(m_file, "Export As...", self.export_image, "Ctrl+Shift+E")
        self._action(m_file, "Export Layers as PSD...", self.export_psd, "Ctrl+Shift+S")
        self._action(m_file, "Export Normal Map...", self.export_normal_map)
        self._action(m_file, "Export Height Map...", self.export_height_map)
        self._action(m_file, "Image Converter...", self.open_converter, "Ctrl+Shift+C")
        self._action(m_file, "Batch Process...", self.open_batch, "Ctrl+Alt+B")
        m_file.addSeparator()
        m_create = m_file.addMenu("Create")
        self._action(m_create, "Layout and Vector Studio...",
                     self.open_layout_studio)
        self._action(m_create, "Mockup Studio...", self.open_mockup_studio)
        self._action(m_create, "Comic and Storyboard...", self.open_comic_studio)
        self._action(m_create, "Pixel Art Studio...", self.open_pixel_studio)
        self._action(m_create, "Sprite Sheet from Layers...",
                     self.open_sprite_sheet)
        self._action(m_create, "Tile Set from Picture...", self.open_tile_set)
        self._action(m_create, "Pattern Maker (Stitch Chart)...",
                     self.open_pattern_maker)
        self._action(m_create, "Pattern Lab...", self.open_pattern_lab)
        self._action(m_create, "Font Maker...", self.open_font_maker)
        self._action(m_create, "QR Code and Barcode Maker...",
                     self.open_code_maker)
        m_create.addSeparator()
        self._action(m_create, "Export Pen Paths as SVG...",
                     self.export_paths_svg)
        m_create.addSeparator()
        m_creator = m_create.addMenu("Creator Starters")
        for starter_key, starter_label in creator.STARTER_TEMPLATES:
            self._action(
                m_creator, starter_label,
                lambda checked=False, k=starter_key:
                    self.open_starter_template(k))
        m_file.addSeparator()
        self._action(m_file, "Media Bin...", self.open_media_bin, "Ctrl+Alt+M")
        self._action(m_file, "Version History...", self.open_version_history)
        self._action(m_file, "Resume Last Workspace", self.resume_last_workspace)
        self.resume_tabs_action = self._action(
            m_file, "Reopen Tabs at Start", self._set_resume_tabs,
            checkable=True, checked=bool(self.resume_workspace))
        m_file.addSeparator()
        self._action(m_file, "Quit", self.close, "Ctrl+Q")

        m_file = [a for a in bar.actions() if a.text() == "&File"][0].menu()
        if m_file is not None:
            m_file.addSeparator()
            self._action(m_file, "New Project Tab", self.add_tab)
            self._action(m_file, "Close This Tab", lambda: self.close_tab(self.current_doc))
            # File commands of the sound tab and the video tab. They sit at
            # the top of File, and ITEM_KINDS shows them on their own tab.
            anchor = m_file.actions()[0]
            # Each tab keeps its own keys. A hidden command does not take its
            # key, so the same key can do the same job on every tab.
            for label, slot, shortcut in (
                    ("Open Sound...", self.open_audio_file, "Ctrl+O"),
                    ("Record from Microphone...", self.record_audio, "Ctrl+R"),
                    ("Save Sound As...", lambda: self.audio_editor.save_as(),
                     "Ctrl+Shift+S"),
                    ("Export Selection...",
                     lambda: self.audio_editor.export_selection(),
                     "Ctrl+Shift+E"),
                    ("Export Stems...", lambda: self.audio_editor.export_stems(),
                     "Ctrl+Shift+M"),
                    ("New Video Project", lambda: self._open_video_editor(),
                     "Ctrl+N"),
                    ("Open Video Project...",
                     lambda: self._video_call("open_project"), "Ctrl+O"),
                    ("Save Video Project...",
                     lambda: self._video_call("save_project"), None),
                    ("Export Video...",
                     lambda: self._video_call("export_video"), "Ctrl+Shift+E"),
                    ("Save Video As...",
                     lambda: self._video_call("save_as_video"), "Ctrl+Shift+S")):
                act = self._action(m_file, label, slot, shortcut)
                m_file.removeAction(act)
                m_file.insertAction(anchor, act)

        m_edit = bar.addMenu("&Edit")
        self._action(m_edit, "Undo", self.undo, "Ctrl+Z")
        self._action(m_edit, "Redo", self.redo, "Ctrl+Shift+Z")
        self._action(m_edit, "Redo (Ctrl+Y)", self.redo, "Ctrl+Y")
        m_edit.addSeparator()
        self._action(m_edit, "Cut to New Layer", self._cut_to_layer, "Ctrl+X")
        self._action(m_edit, "Copy", lambda: self.copy_layer(), "Ctrl+C")
        self._action(m_edit, "Paste", self.paste_layer, "Ctrl+V")
        m_edit.addSeparator()
        self._action(m_edit, "Fill with Foreground", self._fill_fg, "Alt+Backspace")
        self._action(m_edit, "Fill with Background", self._fill_bg)
        self._action(m_edit, "Content-Aware Fill", self._content_aware)
        self._action(m_edit, "Stroke Selection...", self._stroke_selection)
        m_edit.addSeparator()
        self._action(m_edit, "Actions...", self.open_actions, "Ctrl+Alt+A")
        self._action(m_edit, "Free Transform...", self._free_transform, "Ctrl+T")
        self._action(m_edit, "Flip Layer Horizontal", lambda: self._flip_layer(True))
        self._action(m_edit, "Flip Layer Vertical", lambda: self._flip_layer(False))
        # Edit commands of the sound tab and the video tab.
        m_edit.addSeparator()
        for label, slot, shortcut in (
                ("Select All", lambda: self.audio_editor.select_all(), "Ctrl+A"),
                ("Clear Selection", lambda: self.audio_editor.clear_selection(),
                 "Ctrl+D"),
                ("Trim to Selection",
                 lambda: self.audio_editor.trim_to_selection(), "Ctrl+T"),
                ("Silence", lambda: self.audio_editor.silence(), "Ctrl+L"),
                ("Reverse", lambda: self.audio_editor.reverse(), "Ctrl+Shift+R"),
                ("Split at Playhead",
                 lambda: self._video_call("split_selected"), "Ctrl+K"),
                ("Delete Clip", lambda: self._video_call("delete_selected"),
                 "Delete")):
            self._action(m_edit, label, slot, shortcut)
        m_edit.addSeparator()
        self._chord_sep = m_edit.addSeparator()
        m_chord = m_edit.addMenu("Chord Names")
        self.m_chord_names = m_chord
        self._chord_actions = {}
        for label, style in (("Letters", "letters"),
                             ("Numbers (1 4 5 6m)", "numbers"),
                             ("Roman numerals", "roman")):
            act = self._action(m_chord, label, self._chord_style_chosen,
                               checkable=True)
            act.setData(style)
            self._chord_actions[style] = act
        self._sync_chord_style()
        self._show_chord_menu(False)

        m_image = bar.addMenu("&Image")
        m_adj = m_image.addMenu("Adjustments")
        self._action(m_adj, "Auto Tone", lambda: self._adjust("auto_tone"), "Ctrl+Shift+L")
        self._action(m_adj, "Auto Contrast", lambda: self._adjust("auto_contrast"))
        self._action(m_adj, "Auto Color", lambda: self._adjust("auto_color"))
        m_adj.addSeparator()
        self._action(m_adj, "Brightness / Contrast...", self._brightness_contrast)
        self._action(m_adj, "Hue / Saturation...", self._hue_sat, "Ctrl+U")
        self._action(m_adj, "Color Balance...", self._color_balance, "Ctrl+B")
        self._action(m_adj, "Levels...", self._levels, "Ctrl+L")
        self._action(m_adj, "Posterize...", self._posterize_dialog)
        self._action(m_adj, "Threshold...", self._threshold_dialog)
        m_adj.addSeparator()
        self._action(m_adj, "Desaturate", lambda: self._adjust("desaturate"), "Ctrl+Shift+U")
        self._action(m_adj, "Invert", lambda: self._adjust("invert"), "Ctrl+I")
        self._action(m_adj, "Sepia", lambda: self._adjust("sepia"))
        m_image.addSeparator()
        self._action(m_image, "Image Size...", self._image_size, "Ctrl+Alt+I")
        self._action(m_image, "Canvas Size...", self._canvas_size, "Ctrl+Alt+C")
        m_rot = m_image.addMenu("Image Rotation")
        self._action(m_rot, "90° Clockwise", lambda: self._rotate(3))
        self._action(m_rot, "90° Counter Clockwise", lambda: self._rotate(1))
        self._action(m_rot, "180°", lambda: self._rotate(2))
        m_image.addSeparator()
        self._action(m_image, "Flip Canvas Horizontal", lambda: self._flip_canvas(True))
        self._action(m_image, "Flip Canvas Vertical", lambda: self._flip_canvas(False))
        self._action(m_image, "Trim Transparent Edges", self._trim)
        self._action(m_image, "Crop to Selection", self._apply_crop)
        m_image.addSeparator()
        self._action(m_image, "Remove Background...", self.remove_background)

        m_layer = bar.addMenu("&Layer")
        self._action(m_layer, "New Layer", self._create_blank_layer, "Ctrl+Shift+N")
        self._action(m_layer, "New Solid Color Layer", self._solid_layer)
        self._action(m_layer, "Layer Style (Effects)...", self.layer_style)
        m_adjust = m_layer.addMenu("New Adjustment Layer")
        self._action(m_adjust, "Curves...",
                     lambda: self._new_adjustment_layer("curves"))
        self._action(m_adjust, "Levels...",
                     lambda: self._new_adjustment_layer("levels"))
        self._action(m_adjust, "Hue / Saturation...",
                     lambda: self._new_adjustment_layer("hue_sat"))
        self._action(m_layer, "Edit Adjustment...", self._edit_active_adjustment)
        self._action(m_layer, "Edit Text...", self.edit_text_layer)
        self._action(m_layer, "New Group...", self._new_group)
        self._action(m_layer, "Duplicate Layer", self._duplicate_layer, "Ctrl+J")
        self._action(m_layer, "Delete Layer", self._delete_layer)
        m_layer.addSeparator()
        self._action(m_layer, "Bring Forward", lambda: self._move_layer(1), "Ctrl+]")
        self._action(m_layer, "Send Backward", lambda: self._move_layer(-1), "Ctrl+[")
        self._action(m_layer, "Merge Down", self._merge_down, "Ctrl+E")
        self._action(m_layer, "Flatten Image", self._flatten)
        m_layer.addSeparator()
        self._action(m_layer, "Add Mask from Selection", self._add_mask)
        self._action(m_layer, "Apply Mask", self._apply_mask)
        self._action(m_layer, "Remove Mask", self._remove_mask)
        self._action(m_layer, "Toggle Layer Lock", self._toggle_lock)
        m_layer.addSeparator()
        self._action(m_layer, "Remove Background...", self.remove_background, "Ctrl+Shift+B")

        m_select = bar.addMenu("&Select")
        self._action(m_select, "All", self._select_all, "Ctrl+A")
        self._action(m_select, "Deselect", self._deselect, "Ctrl+D")
        self._action(m_select, "Inverse", self._invert_selection, "Ctrl+Shift+I")
        m_select.addSeparator()
        self._action(m_select, "Feather...", self._feather_dialog)
        self._action(m_select, "Grow", lambda: self._grow(4))
        self._action(m_select, "Select Subject (AI cutout)", self._select_subject)
        self._action(m_select, "Magic Cutout (remove BG)", self._magic_remove_bg)
        self._action(m_select, "Remove Background... (dialog)", self.remove_background)

        m_filter = bar.addMenu("F&ilter")
        blur_menu = m_filter.addMenu("Blur")
        self._action(blur_menu, "Gaussian Blur...", lambda: self._filter("gaussian", True))
        self._action(blur_menu, "Box Blur...", lambda: self._filter("box", True))
        self._action(blur_menu, "Motion Blur...", lambda: self._filter("motion", True))
        self._action(blur_menu, "Radial / Zoom Blur...", lambda: self._filter("radial", True))
        focus_menu = m_filter.addMenu("Sharpen")
        self._action(focus_menu, "Unsharp Mask...", lambda: self._filter("unsharp", True))
        self._action(focus_menu, "Sharpen", lambda: self._filter("sharpen", False))
        self._action(focus_menu, "High Pass...", lambda: self._filter("high_pass", True))
        self._action(focus_menu, "Edge Enhance", lambda: self._filter("edge_enhance", False))
        noise_menu = m_filter.addMenu("Noise")
        self._action(noise_menu, "Add Noise...", lambda: self._filter("noise", True))
        self._action(noise_menu, "Median...", lambda: self._filter("median", True))
        self._action(noise_menu, "Reduce Noise...", lambda: self._filter("reduce_noise", True))
        self._action(noise_menu, "Film Grain...", lambda: self._filter("grain", True))
        dist_menu = m_filter.addMenu("Distort")
        self._action(dist_menu, "Ripple...", lambda: self._filter("ripple", True))
        self._action(dist_menu, "Twirl...", lambda: self._filter("twirl", True))
        self._action(dist_menu, "Pixelate / Mosaic...", lambda: self._filter("pixelate", True))
        stylize_menu = m_filter.addMenu("Stylize")
        self._action(stylize_menu, "Oil Paint...", lambda: self._filter("oil", True))
        self._action(stylize_menu, "Cartoon...", lambda: self._filter("cartoon", True))
        self._action(stylize_menu, "Pencil Sketch...", lambda: self._filter("sketch", True))
        self._action(stylize_menu, "Emboss", lambda: self._filter("emboss", False))
        self._action(stylize_menu, "Find Edges", lambda: self._filter("find_edges", False))
        self._action(stylize_menu, "Soft Glow...", lambda: self._filter("glow", True))
        self._action(m_filter, "Vignette...", lambda: self._filter("vignette", True))

        m_view = bar.addMenu("&View")
        self._action(m_view, "Zoom In", lambda: self._view_zoom(1.25), "Ctrl++")
        self._action(m_view, "Zoom Out", lambda: self._view_zoom(1 / 1.25), "Ctrl+-")
        self._action(m_view, "Fit on Screen", self._view_fit, "Ctrl+0")
        self._action(m_view, "Actual Pixels (100%)", self.canvas.actual_size, "Ctrl+1")
        self._action(m_view, "Rotate View Left", lambda: self.canvas.rotate_view(-15.0), "Ctrl+,")
        self._action(m_view, "Rotate View Right", lambda: self.canvas.rotate_view(15.0), "Ctrl+.")
        self._action(m_view, "Reset Rotation and Pan", self.canvas.reset_view)
        self._action(m_view, "Clear Guides", self.canvas.clear_guides)
        self._action(m_view, "Show Rulers", self._toggle_rulers, checkable=True, checked=True)
        self._action(m_view, "Show Guides", self._toggle_guides, checkable=True, checked=True)
        m_view.addSeparator()
        self.split_action = self._action(m_view, "Before / After Split", self.toggle_split_view,
                                         "Ctrl+\\", checkable=True)
        self._action(m_view, "Show Transparency Checker", self._toggle_checker, checkable=True,
                     checked=True)
        self.pixel_grid_action = self._action(
            m_view, "Pixel Grid", self._toggle_pixel_grid, checkable=True)
        self._action(m_view, "Show / Hide Panels", self._toggle_panels, "Tab")
        self.full_screen_action = self._action(
            m_view, "Full Screen", self._toggle_full_screen, "F11",
            checkable=True)
        # View commands of the video tab: the preview transport.
        m_view.addSeparator()
        self._action(m_view, "Play / Pause",
                     lambda: self._video_call("toggle_play"), "Space")
        self._action(m_view, "Stop", lambda: self._video_call("stop_play"),
                     "Shift+Space")
        # The 3D menus show only on a 3D tab, so the single keys below clash
        # with no picture tool. The view keys 0 to 3 follow FreeCAD.
        m_sketch = bar.addMenu("&Sketch")
        self._action(m_sketch, "Create Sketch",
                     lambda: self.menu_3d("Sketcher", "new_sketch"), "S")
        self._action(m_sketch, "Line",
                     lambda: self.menu_3d("Sketcher", "add_loose_line"), "L")
        self._action(m_sketch, "Pad",
                     lambda: self.menu_3d("Part Design", "pad_sketch"))
        self._action(m_sketch, "Pocket",
                     lambda: self.menu_3d("Part Design", "pocket_sketch"))
        self._action(m_sketch, "Delete Constraint",
                     lambda: self.menu_3d("Sketcher", "delete_constraint"),
                     "Delete")

        m_part_design = bar.addMenu("&Part Design")
        self._action(m_part_design, "Create Body",
                     lambda: self.menu_3d("Part Design", "group_shapes"), "B")
        self._action(m_part_design, "Additive Box",
                     lambda: self.menu_3d("Part Design",
                                          lambda: self.view3d.add_shape("box", "Box")),
                     "A")
        self._action(m_part_design, "Additive Cylinder",
                     lambda: self.menu_3d("Part Design",
                                          lambda: self.view3d.add_shape("cylinder",
                                                                        "Cylinder")),
                     "Shift+A")
        self._action(m_part_design, "Pad",
                     lambda: self.menu_3d("Part Design", "pad_sketch"), "P")
        self._action(m_part_design, "Pocket",
                     lambda: self.menu_3d("Part Design", "pocket_sketch"),
                     "Shift+P")
        self._action(m_part_design, "Boolean",
                     lambda: self.menu_3d("Part Design", "combine_shapes"),
                     "Shift+B")
        self._action(m_part_design, "Exact Solid (FreeCAD)",
                     lambda: self.menu_3d("Part Design", "exact_solid"), "E")
        self._action(m_part_design, "Open in FreeCAD",
                     lambda: self.menu_3d("Part Design", "open_in_freecad"), "F")
        self._action(m_part_design, "Check Geometry",
                     lambda: self.menu_3d("Part Design", "check_geometry"), "G")
        m_part_design.addSeparator()
        self._action(m_part_design, "Texture Painter...",
                     self.open_texture_painter, "T")
        self._action(m_part_design, "Print Prep (Slicer)...",
                     self.open_print_prep, "Ctrl+P")
        self._action(m_part_design, "World Builder...",
                     self.open_world_builder, "W")

        m_view.addSeparator()
        self._action(m_view, "Speed and Memory...", self.open_performance)
        self._action(m_view, "Encoding and Rendering...", self.open_hardware)

        m_tools = bar.addMenu("&Tools")
        tool_menu = [
            ("Move", "move", "V"), ("Rectangular Marquee", "marquee", "M"),
            ("Elliptical Marquee", "ellipse", "Shift+M"), ("Lasso", "lasso", "L"),
            ("Magic Wand", "wand", "W"), ("Pen", "pen", "P"),
            ("Freeform Pen", "freeform_pen", "Shift+P"),
            ("Path Select", "path_select", "A"), ("Crop", "crop", "C"),
            ("Brush", "brush", "B"), ("Eraser", "eraser", "E"),
            ("Magic Eraser", "magic_eraser", "Shift+E"), ("Clone Stamp", "clone", "S"),
            ("Healing Brush", "heal", "J"), ("Smudge", "smudge", None),
            ("Blur", "blur", None), ("Sharpen", "sharpen", None),
            ("Dodge", "dodge", "O"), ("Burn", "burn", "Shift+O"),
            ("Sponge", "sponge", None), ("Text", "text", "T"),
            ("Eyedropper", "eyedropper", "I"), ("Paint Bucket", "bucket", "G"),
            ("Gradient", "gradient", "Shift+G"), ("Line", "line", "N"),
            ("Rectangle", "shape", "U"), ("Zoom", "zoom", "Z"), ("Hand", "pan", "H"),
        ]
        for label, key, shortcut in tool_menu:
            self._action(m_tools, label,
                         lambda checked=False, k=key: self._select_tool(k), shortcut)
        m_tools.addSeparator()
        self._action(m_tools, "Plugins...", self.open_plugins)

        m_convert = bar.addMenu("&Convert")
        self._action(m_convert, "Image File Type Converter...", self.open_converter)
        self._action(m_convert, "Audio File Type Converter...",
                     self.open_audio_converter, "Ctrl+Shift+A")
        self._action(m_convert, "Image to 3D Object...", self.open_object_converter)
        self._action(m_convert, "Video Style Converter...", self.open_video_converter)

        m_mode = bar.addMenu("&Mode")
        m_anim = m_mode.addMenu("Animation")
        self._action(m_anim, "Open Animation...", self.open_animation)
        self._action(m_anim, "New Animation...", self.new_animation)
        self._action(m_anim, "Keyframe Timeline...", self.open_timeline, "Ctrl+Alt+T")
        self._action(m_mode, "Video Mode...", self.open_video_frames)
        m_mode.addSeparator()
        self._action(m_mode, "3D Object Editor", self.open_object_editor)
        m_mode.addSeparator()
        self._action(m_mode, "Audio Editor", self.open_audio_editor, "Ctrl+Alt+E")
        self._action(m_mode, "Audio Session (Tracks and Clips)...",
                     self.open_audio_session)
        self._action(m_mode, "Open Audio File...", self.open_audio_file)

        # Menu bar of the audio tab. It shows only while a sound tab is open.
        self.m_audio = bar.addMenu("&Audio")
        self._audio_actions = []
        for label, slot, shortcut in (
                ("Open Sound...", self.open_audio_file, None),
                ("New Empty Track", lambda: self.audio_editor.new_track(),
                 "Ctrl+N"),
                ("Add Tracks...", lambda: self.audio_editor.add_tracks_from_files(),
                 "Ctrl+Shift+O"),
                ("Export Stems...", lambda: self.audio_editor.export_stems(),
                 None),
                ("Record from Microphone...", self.record_audio, None),
                ("Music Studio...", self.open_music_studio, "Ctrl+Alt+M"),
                ("Audio Session (Tracks and Clips)...", self.open_audio_session,
                 None),
                ("Clean Up Voice", lambda: self.audio_editor.clean_voice(), None),
                ("Sound Effects...",
                 lambda: self.audio_editor.open_sound_effects(), None),
                ("Publish for Podcast or Audiobook...",
                 lambda: self.audio_editor.publish_audio(), "Ctrl+Alt+P"),
                ("Save As...", lambda: self.audio_editor.save_as(), None),
                ("Export Selection...", lambda: self.audio_editor.export_selection(),
                 None),
                ("Play / Pause", lambda: self.audio_editor.toggle_play(), "Space"),
                ("Stop", lambda: self.audio_editor.stop(), "Shift+Space"),
                ("Select All", lambda: self.audio_editor.select_all(), None),
                ("Clear Selection", lambda: self.audio_editor.clear_selection(),
                 None),
                ("Trim to Selection", lambda: self.audio_editor.trim_to_selection(),
                 None),
                ("Silence", lambda: self.audio_editor.silence(), None),
                ("Normalize", lambda: self.audio_editor.normalize(),
                 "Ctrl+Alt+N"),
                ("Reverse", lambda: self.audio_editor.reverse(), None),
                ("Invert Phase", lambda: self.audio_editor.invert(),
                 "Ctrl+Shift+I"),
                ("Undo", lambda: self.audio_editor.undo(), None),
                ("Redo", lambda: self.audio_editor.redo(), None),
                ("Fit the Whole Sound", lambda: self.audio_editor.fit_view(), None)):
            self._audio_actions.append(
                self._action(self.m_audio, label, slot, shortcut))
        self.m_audio.menuAction().setVisible(False)

        self.m_video = bar.addMenu("&Video")
        self._video_actions = []
        video_menu = (
            ("Add Video...", lambda: self._video_call("add_videos"), "Ctrl+Alt+V"),
            ("Add Image...", lambda: self._video_call("add_image"), "Ctrl+I"),
            ("Add Music...", lambda: self._video_call("add_music"), "Ctrl+M"),
            (None, None, None),
            ("New Video Project", lambda: self._open_video_editor(), None),
            ("Open Video Project...", lambda: self._video_call("open_project"), None),
            ("Save Video Project...", lambda: self._video_call("save_project"), None),
            (None, None, None),
            ("Add Text or Caption...", lambda: self._video_call("_caption_add"),
             "Ctrl+T"),
            ("Auto Transcribe (Whisper)...", lambda: self._video_call("transcribe_captions"),
             "Ctrl+Shift+T"),
            ("Import Captions (SRT)...", lambda: self._video_call("import_captions"),
             "Ctrl+Shift+O"),
            ("Export Captions (SRT)...", lambda: self._video_call("export_captions"),
             "Ctrl+Shift+C"),
            (None, None, None),
            ("Publish Checklist...", lambda: self._video_call("publish_checklist"), None),
            (None, None, None),
            ("Add Audio Row", lambda: self._video_call("add_audio_row"),
             "Ctrl+Shift+N"),
            ("Add PIP Row", lambda: self._video_call("add_pip_row"),
             "Ctrl+Shift+P"),
            (None, None, None),
            ("Split at Playhead", lambda: self._video_call("split_selected"), None),
            ("Delete Clip", lambda: self._video_call("delete_selected"), None),
            (None, None, None),
            ("Record...", lambda: self._video_call("record_capture"), "Ctrl+R"),
            ("Open Sound of the Video...",
             lambda: self._video_call("open_sound_of_video"), None),
            ("Save Thumbnail...", lambda: self._video_call("save_thumbnail"), None),
            ("Export Video...", lambda: self._video_call("export_video"), None),
            ("Save As (Any Format)...",
             lambda: self._video_call("save_as_video"), "Ctrl+Alt+S"),
            ("Publish...", lambda: self._video_call("publish"), "Ctrl+Alt+P"),
        )
        for label, slot, shortcut in video_menu:
            if label is None:
                self.m_video.addSeparator()
                continue
            self._video_actions.append(
                self._action(self.m_video, label, slot, shortcut))
        m_cap = self.m_video.addMenu("Caption Styles")
        self._caption_style_actions = []
        for cap_label, cap_key in creator.CAPTION_STYLE_PRESETS:
            self._caption_style_actions.append(self._action(
                m_cap, cap_label,
                lambda checked=False, k=cap_key:
                    self._video_call("set_caption_style", k)))
        m_head = self.m_video.addMenu("Talking-Head Helpers")
        self._talking_head_actions = []
        for head_label, head_method in (
                ("Jump Cuts", "helper_jump_cuts"),
                ("Trim Silence", "helper_trim_silence"),
                ("Auto Reframe to 9:16", "helper_auto_reframe"),
                ("Blur Background", "helper_blur_background")):
            self._talking_head_actions.append(self._action(
                m_head, head_label,
                lambda checked=False, m=head_method: self._video_call(m)))
        self.m_video.menuAction().setVisible(False)

        m_work = bar.addMenu("&Workstation")
        # The film-kind picker of the video tab sits at the top of this menu.
        picker = getattr(getattr(self, "video_workspace", None),
                         "mode_widget", None)
        self._mode_action = None
        self._mode_sep = None
        if picker is not None:
            self._mode_action = QWidgetAction(m_work)
            self._mode_action.setDefaultWidget(picker)
            m_work.addAction(self._mode_action)
            self._mode_sep = m_work.addSeparator()
            self._mode_action.setVisible(False)
            self._mode_sep.setVisible(False)
        # Sound tab: pick the speakers, and show or hide the two side panels.
        self._audio_output_menu = m_work.addMenu("Listen Through")
        self._audio_output_group = QActionGroup(self._audio_output_menu)
        self._audio_output_group.setExclusive(True)
        self._audio_output_menu.aboutToShow.connect(
            self._fill_audio_output_menu)
        self._audio_panel_actions = [
            self._action(m_work, "Show Tool Panel",
                         lambda checked: self._show_audio_panel("tool", checked),
                         checkable=True, checked=True),
            self._action(m_work, "Show Effects Panel",
                         lambda checked: self._show_audio_panel("effects", checked),
                         checkable=True, checked=True),
        ]
        # 3D tab: the workbench, the CAD unit and the number of decimals.
        self._workbench_menu_actions = {}
        m_workbench = m_work.addMenu("Workbench")
        self._workbench_group = QActionGroup(self)
        self._workbench_group.setExclusive(True)
        for name in WORKBENCHES_3D:
            act = QAction(name, self)
            act.setCheckable(True)
            act.triggered.connect(
                lambda checked=False, n=name:
                checked and self._set_workbench_from_menu(n))
            self._workbench_group.addAction(act)
            m_workbench.addAction(act)
            self._workbench_menu_actions[name] = act
        m_workbench.aboutToShow.connect(self._sync_workbench_actions)
        self._cad_units_actions = {}
        m_units = m_work.addMenu("CAD Units")
        self._cad_units_group = QActionGroup(self)
        self._cad_units_group.setExclusive(True)
        for label in ("mm", "cm", "in"):
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(
                lambda checked=False, l=label:
                checked and self._set_cad_units(l))
            self._cad_units_group.addAction(act)
            m_units.addAction(act)
            self._cad_units_actions[label] = act
        m_units.aboutToShow.connect(self._sync_cad_unit_actions)
        self._cad_decimal_actions = {}
        m_decimals = m_work.addMenu("Decimals")
        self._cad_decimal_group = QActionGroup(self)
        self._cad_decimal_group.setExclusive(True)
        for label in ("2", "3", "4"):
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(
                lambda checked=False, l=label:
                checked and self._set_cad_decimals(l))
            self._cad_decimal_group.addAction(act)
            m_decimals.addAction(act)
            self._cad_decimal_actions[label] = act
        m_decimals.aboutToShow.connect(self._sync_cad_decimal_actions)
        self._action(m_work, "Arrange Tools...", self.open_tool_layout)
        m_place = m_work.addMenu("Put the Tool Panel")
        self._place_group = QActionGroup(self)
        self._place_group.setExclusive(True)
        self.place_actions = {}
        for label, key in (("On the Left", "left"), ("On the Right", "right"),
                           ("At the Bottom", "bottom"),
                           ("In a Floating Window", "float")):
            act = self._action(
                m_place, label,
                lambda checked=False, p=key: bool(checked) and self._apply_tool_placement(p),
                checkable=True)
            self._place_group.addAction(act)
            self.place_actions[key] = act
        self._sync_place_actions()
        self._action(m_work, "Reset Tool Layout", self.reset_tool_layout)
        m_work.addSeparator()
        self._action(m_work, "Keyboard Shortcuts...",
                     self.open_shortcut_editor, "Ctrl+Alt+K")

        m_file = [a for a in bar.actions() if a.text() == "&File"][0].menu()
        m_view = [a for a in bar.actions() if a.text() == "&View"][0].menu()
        self._actions_3d = []
        if m_file is not None and m_view is not None:
            def add_3d(menu, label, slot, shortcut=None):
                act = self._action(menu, label, slot, shortcut)
                act.setVisible(False)
                self._actions_3d.append(act)
                return act
            # The 3D commands sit at the top of File while a 3D tab is open.
            file_top = m_file.actions()[0]
            for label, slot, shortcut in (
                    ("New 3D Object", lambda: self._open_object_editor(),
                     "Ctrl+N"),
                    ("Open 3D Object...", lambda: self.open_3d_object(),
                     "Ctrl+O"),
                    ("Import STL / OBJ...",
                     lambda: self.menu_3d("Part Design", "import_stl"),
                     "Ctrl+Shift+O"),
                    ("Export STL...",
                     lambda: self.menu_3d("Part Design", "export_stl"),
                     "Ctrl+Shift+E"),
                    ("Export OBJ...",
                     lambda: self.menu_3d("Part Design", "export_obj"),
                     "Ctrl+Shift+S")):
                act = add_3d(m_file, label, slot, shortcut)
                m_file.removeAction(act)
                m_file.insertAction(file_top, act)
            # The 3D views sit above the encoder options in View.
            view_tail = next((a for a in m_view.actions()
                              if a.text() == "Speed and Memory..."), None)
            for label, slot, shortcut in (
                    ("Fit All", lambda: self.menu_3d("Part Design", "fit_view"),
                     "Ctrl+0"),
                    ("Isometric", lambda: self.menu_3d("Part Design",
                                                      lambda: self.view3d.look(-38.0, 24.0)),
                     "0"),
                    ("Front", lambda: self.menu_3d("Part Design",
                                                   lambda: self.view3d.look(0.0, 0.0)),
                     "1"),
                    ("Top", lambda: self.menu_3d("Part Design",
                                                 lambda: self.view3d.look(0.0, 89.0)),
                     "2"),
                    ("Right", lambda: self.menu_3d("Part Design",
                                                   lambda: self.view3d.look(-90.0, 0.0)),
                     "3")):
                act = add_3d(m_view, label, slot, shortcut)
                if view_tail is not None:
                    m_view.removeAction(act)
                    m_view.insertAction(view_tail, act)

        m_help = bar.addMenu("&Help")
        m_help.setToolTipsVisible(True)
        discord = self._action(m_help, "Discord", self.open_discord)
        discord.setIcon(discord_icon())
        discord.setToolTip(DISCORD_URL)
        discord.setStatusTip(DISCORD_URL)
        m_help.addSeparator()
        self.tool_search_action = self._action(
            m_help, "Search Tools...", self.open_tool_search, "Ctrl+Shift+F")
        m_help.addSeparator()
        self._action(m_help, "Shortcuts & Tool Guide", self._show_help)
        self._action(m_help, "About OmniPixel", self._show_about)
        m_help.addSeparator()
        self._action(m_help, "Check for Updates...",
                     lambda: self.check_for_updates(True))
        self._action(m_help, "Check for Updates at Start", self._set_auto_update,
                     checkable=True, checked=getattr(self, "auto_update", True))

        # The brand kit has its own menu at the top, right of Help. The label
        # shows whether the kit is on, and every brand kit tool lives here.
        self.m_brand = bar.addMenu(self._brand_menu_title())
        self._brand_menu_action = self.m_brand.menuAction()
        self.m_brand.setToolTipsVisible(True)
        self.brand_toggle_action = self._action(
            self.m_brand, "Use Brand Kit", self._set_brand_enabled,
            checkable=True, checked=bool(self.brand.get("enabled", True)))
        self.brand_toggle_action.setToolTip(
            "Apply the brand colours, font, handle and logo to templates, "
            "thumbnails and videos")
        self.m_brand.addSeparator()
        self._action(self.m_brand, "Channel Profiles...",
                     self.open_channel_profiles)
        self._profile_switch_menu = self.m_brand.addMenu("Switch Channel")
        self._refresh_profile_menu()
        self._action(self.m_brand, "Edit Brand Kit...", self.open_brand_kit)
        m_starters = self.m_brand.addMenu("Starter Kits")
        for preset_name, _preset in BRAND_PRESETS:
            self._action(
                m_starters, preset_name,
                lambda checked=False, n=preset_name: self.use_brand_preset(n))
        self.m_brand.addSeparator()
        self._action(self.m_brand, "Make a Brand Sheet", self.make_brand_sheet)
        self._action(self.m_brand, "Make a Brand Card", self.make_brand_card)
        self._action(self.m_brand, "Make a Logo Mark", self.make_brand_logo)
        self._action(self.m_brand, "Make a Brand Pattern", self.make_brand_pattern)
        self._action(self.m_brand, "Make a Brand Gradient", self.make_brand_gradient)
        self._action(self.m_brand, "Copy Brand Colours", self.copy_brand_colours)
        self._action(self.m_brand, "Copy Brand Voice", self.copy_brand_voice)
        self.m_brand.addSeparator()
        self._action(self.m_brand, "Apply Brand Watermark", self.apply_brand_watermark)
        self._action(self.m_brand, "Batch Watermark...", self.batch_watermark)
        self._action(self.m_brand, "Palette from Picture...",
                     self.palette_from_picture)
        self._action(self.m_brand, "Colour-Blind Preview...",
                     self.open_colour_blind)
        self._action(self.m_brand, "Brand Check...", self.open_brand_check)
        self.m_brand.addSeparator()
        self._action(self.m_brand, "Template Studio...", self.open_template_studio)
        self._action(self.m_brand, "Make Video Intro and Outro",
                     self.make_brand_intro_outro)
        self._brand_social_pack_action = self._action(
            self.m_brand, "Export Social Pack...", self.export_social_pack)
        self.m_brand.addSeparator()
        self._brand_export_actions = [
            self._brand_social_pack_action,
            self._action(self.m_brand, "Export App Icons...", self.export_brand_icons),
            self._action(self.m_brand, "Export Brand Kit...", self.export_brand_kit),
        ]
        self._action(self.m_brand, "Import Brand Kit...", self.import_brand_kit)
        self._action(self.m_brand, "Reset Brand Kit", self.reset_brand_kit)
        self.m_brand.aboutToShow.connect(self._update_brand_export_actions)

        # FreeCAD's own menus. They show only on a 3D tab.
        self.m_3d_macro = bar.addMenu("&Macro")
        self.m_3d_macro.setVisible(False)
        self._action(self.m_3d_macro, "Open the Model in FreeCAD",
                     lambda: self.menu_3d("Part Design", "open_in_freecad"))
        self._action(self.m_3d_macro, "Build the Exact Solid",
                     lambda: self.menu_3d("Part Design", "exact_solid"))
        self._action(self.m_3d_macro, "Check Geometry",
                     lambda: self.menu_3d("Part Design", "check_geometry"))
        self.m_3d_windows = bar.addMenu("&Windows")
        self.m_3d_windows.setVisible(False)
        self._action(self.m_3d_windows, "3D Object Editor",
                     lambda: self.menu_3d("Part Design", "refresh"))
        self._action(self.m_3d_windows, "Speed and Memory...", self.open_performance)
        self._action(m_help, "FreeCAD Website",
                     lambda: __import__("webbrowser").open("https://www.freecad.org"))
        self._action(m_help, "About FreeCAD", self.show_about_freecad)
        self._set_freecad_menus(False)

    def show_about_freecad(self):
        """Say which FreeCAD the 3D tab uses."""
        command = find_freecad_cmd()
        where = str(command) if command else "not installed"
        QMessageBox.information(
            self, "About FreeCAD",
            "The 3D tab uses FreeCAD.\n\nFreeCAD is free software under the "
            "LGPL licence.\nhttps://www.freecad.org\n\nEngine: " + where)

    def _sync_chord_style(self, *_ignored):
        """Tick the chord name entry that is in use now."""
        try:
            style = create_audio.chord_name_style()
        except Exception:
            return
        for key, act in getattr(self, "_chord_actions", {}).items():
            act.blockSignals(True)
            act.setChecked(key == style)
            act.blockSignals(False)

    def _chord_style_chosen(self, checked=False):
        """Use the chord names the user picked in the Edit menu."""
        act = self.sender()
        if not checked or act is None:
            self._sync_chord_style()
            return
        style = create_audio.set_chord_name_style(str(act.data() or "letters"))
        self._sync_chord_style()
        self.status_label.setText("Chords now use %s."
                                  % act.text().lower())
        return style

    def _show_chord_menu(self, on):
        """Show the Chord Names menu of Edit only on an audio tab."""
        chord = getattr(self, "m_chord_names", None)
        if chord is not None:
            chord.menuAction().setVisible(bool(on))
        sep = getattr(self, "_chord_sep", None)
        if sep is not None:
            sep.setVisible(bool(on))

    # The top-level menus of the menu bar, and the tabs that can use each
    # one. A tab shows only the menus listed for its kind: "image", "audio",
    # "video" or "3d". Tools and View hold the canvas tools and zoom, so they
    # stay on the picture tab and do not show where they do nothing.
    MENUS_FOR_KIND = {
        "&File": ("image", "audio", "video", "3d"),
        "&Edit": ("image", "audio", "video", "3d"),
        "&Image": ("image",),
        "&Layer": ("image",),
        "&Select": ("image",),
        "F&ilter": ("image",),
        "&View": ("image", "audio", "video", "3d"),
        "&Sketch": ("3d",),
        "&Part Design": ("3d",),
        "&Tools": ("image",),
        "&Convert": ("image", "audio", "video"),
        "&Mode": ("image", "audio", "video", "3d"),
        "&Audio": ("audio",),
        "&Video": ("video",),
        "&Workstation": ("image", "audio", "video", "3d"),
        "&Help": ("image", "audio", "video", "3d"),
        "&Brand Kit": ("image", "audio", "video", "3d"),
        "&Macro": ("3d",),
        "&Windows": ("3d",),
    }

    # The commands of the File and Edit menus, and the tabs that can use
    # each one. A command shows only on its own tabs, so the two menus change
    # with the editor. A command that is not here keeps its own visibility.
    ITEM_KINDS = {
        # File: picture tab
        "New Canvas": ("image",),
        "Open Image / RAW...": ("image",),
        "Import Image as Layer...": ("image",),
        "Open 3D Object (STL / OBJ)...": ("image",),
        "Open Recent": ("image", "audio", "video", "3d"),
        "Open Project (.omp)...": ("image", "audio", "video", "3d"),
        "Save Project (.omp)...": ("image", "audio", "video", "3d"),
        "Export As...": ("image",),
        "Export Layers as PSD...": ("image",),
        "Export Normal Map...": ("image",),
        "Export Height Map...": ("image",),
        "Image Converter...": ("image",),
        "Batch Process...": ("image",),
        "Create": ("image",),
        "Media Bin...": ("image", "video"),
        "Version History...": ("image",),
        "New Project Tab": ("image", "audio", "video", "3d"),
        "Close This Tab": ("image", "audio", "video", "3d"),
        "Quit": ("image", "audio", "video", "3d"),
        # File: sound tab
        "Open Sound...": ("audio",),
        "Record from Microphone...": ("audio",),
        "Save Sound As...": ("audio",),
        "Export Selection...": ("audio",),
        "Export Stems...": ("audio",),
        # File: video tab
        "New Video Project": ("video",),
        "Open Video Project...": ("video",),
        "Save Video Project...": ("video",),
        "Export Video...": ("video",),
        "Save Video As...": ("video",),
        # File: 3D tab
        "New 3D Object": ("3d",),
        "Open 3D Object...": ("3d",),
        "Import STL / OBJ...": ("3d",),
        "Export STL...": ("3d",),
        "Export OBJ...": ("3d",),
        # Edit: the tabs with undo and redo
        "Undo": ("image", "audio", "3d"),
        "Redo": ("image", "audio", "3d"),
        "Redo (Ctrl+Y)": ("image", "audio", "3d"),
        # Edit: picture tab
        "Cut to New Layer": ("image",),
        "Copy": ("image",),
        "Paste": ("image",),
        "Fill with Foreground": ("image",),
        "Fill with Background": ("image",),
        "Content-Aware Fill": ("image",),
        "Stroke Selection...": ("image",),
        "Actions...": ("image",),
        "Free Transform...": ("image",),
        "Flip Layer Horizontal": ("image",),
        "Flip Layer Vertical": ("image",),
        # Edit: sound tab
        "Chord Names": ("audio",),
        "Select All": ("audio",),
        "Clear Selection": ("audio",),
        "Trim to Selection": ("audio",),
        "Silence": ("audio",),
        "Reverse": ("audio",),
        # Edit: video tab
        "Split at Playhead": ("video",),
        "Delete Clip": ("video",),
        # View: picture and sound tabs
        "Zoom In": ("image", "audio"),
        "Zoom Out": ("image", "audio"),
        "Fit on Screen": ("image", "audio"),
        "Actual Pixels (100%)": ("image",),
        "Rotate View Left": ("image",),
        "Rotate View Right": ("image",),
        "Reset Rotation and Pan": ("image",),
        "Clear Guides": ("image",),
        "Show Rulers": ("image",),
        "Show Guides": ("image",),
        "Before / After Split": ("image",),
        "Show Transparency Checker": ("image",),
        "Pixel Grid": ("image",),
        "Show / Hide Panels": ("image",),
        # View: the whole window, on every tab
        "Full Screen": ("image", "audio", "video", "3d"),
        # View: video tab
        "Play / Pause": ("video",),
        "Stop": ("video",),
        # View: 3D tab
        "Fit All": ("3d",),
        "Isometric": ("3d",),
        "Front": ("3d",),
        "Top": ("3d",),
        "Right": ("3d",),
        # View: the encoder and render options on every tab
        "Speed and Memory...": ("image", "audio", "video", "3d"),
        "Encoding and Rendering...": ("image", "audio", "video", "3d"),
        # Workstation: the tool layout of the picture and video tabs
        "Arrange Tools...": ("image", "video"),
        "Put the Tool Panel": ("image", "video"),
        "Reset Tool Layout": ("image", "video"),
        # Workstation: the sound tab
        "Listen Through": ("audio",),
        "Show Tool Panel": ("audio",),
        "Show Effects Panel": ("audio",),
        # Workstation: the 3D tab
        "Workbench": ("3d",),
        "CAD Units": ("3d",),
        "Decimals": ("3d",),
    }

    @staticmethod
    def _tidy_menu_separators(menu):
        """Hide the gaps that hidden commands leave inside a menu."""
        actions = list(menu.actions())
        shown = [i for i, a in enumerate(actions)
                 if not a.isSeparator() and a.isVisible()]
        keep = set()
        if shown:
            previous_sep = True
            for i in range(shown[0], shown[-1] + 1):
                if actions[i].isSeparator():
                    if not previous_sep:
                        keep.add(i)
                        previous_sep = True
                elif actions[i].isVisible():
                    keep.add(i)
                    previous_sep = False
        for i, action in enumerate(actions):
            if action.isSeparator():
                action.setVisible(i in keep)

    def _menu_key(self, action):
        """The stable name of a top-level menu, though its label may change."""
        if action is getattr(self, "_brand_menu_action", None):
            return "&Brand Kit"
        return action.text()

    def _view_zoom(self, factor):
        """Zoom the active view: the picture canvas or the sound wave."""
        if (getattr(self, "_doc_kind", "image") == "audio"
                and hasattr(self, "audio_editor")):
            self.audio_editor.zoom_by(factor)
        else:
            self.canvas.zoom_by(factor)

    def _view_fit(self):
        """Fit the active view: the picture canvas or the sound wave."""
        if (getattr(self, "_doc_kind", "image") == "audio"
                and hasattr(self, "audio_editor")):
            self.audio_editor.fit_view()
        else:
            self.canvas.fit_to_window()

    def _apply_kind_menus(self, kind):
        """Show only the menus and File/Edit/View commands of this kind of tab."""
        maker = getattr(self, "menuBar", None)
        bar = maker() if callable(maker) else None
        if bar is None:
            return
        kinds = ("image", "audio", "video", "3d")
        for action in bar.actions():
            if action.isSeparator() or action.menu() is None:
                continue
            # The Brand Kit label shows the state, so use its stable name.
            allowed = self.MENUS_FOR_KIND.get(self._menu_key(action), kinds)
            action.setVisible(kind in allowed)
            if action.text() not in ("&File", "&Edit", "&View", "&Workstation"):
                continue
            menu = action.menu()
            if action.text() == "&Workstation":
                picker = getattr(self, "_mode_action", None)
                if picker is not None:
                    picker.setVisible(kind == "video")
            for item in menu.actions():
                if item.isSeparator():
                    continue
                allowed = self.ITEM_KINDS.get(item.text())
                if allowed is not None:
                    item.setVisible(kind in allowed)
            self._tidy_menu_separators(menu)
        self._update_brand_export_actions()

    def _set_audio_menus(self, on):
        """The chord names menu, and the menus of an audio tab."""
        self._show_chord_menu(on)
        if on:
            self._apply_kind_menus("audio")

    def _set_freecad_menus(self, on):
        """The menu bar order and names of FreeCAD, while a 3D tab is open."""
        bar = self.menuBar()
        self._show_chord_menu(False)
        self._apply_kind_menus("3d" if on else "image")
        home = getattr(self, "_menu_home_order", None)
        actions = [a for a in bar.actions() if not a.isSeparator()]
        by_name = {a.text(): a for a in actions}
        for action in getattr(self, "_actions_3d", []):
            action.setVisible(on)
        if not on:
            if home:
                for action in home:
                    bar.removeAction(action)
                for action in home:
                    bar.addAction(action)
            self._menu_home_order = None
            return
        if home is None:
            self._menu_home_order = list(bar.actions())
        view, tools = by_name.get("&View"), by_name.get("&Tools")
        if view is not None and tools is not None:
            bar.removeAction(view)
            bar.insertAction(tools, view)
        windows = by_name.get("&Windows")
        for name in ("&Sketch", "&Part Design"):
            action = by_name.get(name)
            if action is not None and windows is not None:
                bar.removeAction(action)
                bar.insertAction(windows, action)
        help_action = by_name.get("&Help")
        if help_action is not None:
            bar.removeAction(help_action)
            bar.addAction(help_action)
        brand_action = getattr(self, "_brand_menu_action", None)
        if help_action is not None and brand_action is not None:
            bar.removeAction(brand_action)
            bar.addAction(brand_action)

    @staticmethod
    def _plain_command_name(text):
        return str(text or "").replace("&", "").strip()

    def _command_where(self, widget):
        """A short name for the part of the window that holds a button."""
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QToolBar):
                return "Toolbar: " + (parent.windowTitle() or "Tools")
            parent = parent.parentWidget()
        for known, label in (
                (getattr(self, "tool_dock", None), "Tool panel"),
                (getattr(self, "right_scroll", None), "Right panel"),
                (getattr(self, "video_panel", None), "Video frame bar"),
                (getattr(self, "video_workspace", None), "Video studio"),
                (getattr(self, "audio_editor", None), "Audio editor"),
                (getattr(self, "view3d", None), "3D tab"),
                (getattr(self, "top_bar_widget", None), "Top bar"),
                (getattr(self, "bottom_bar_widget", None), "Bottom bar")):
            if known is not None and known.isAncestorOf(widget):
                return label
        return "Main window"

    @staticmethod
    def _button_command_name(button):
        name = OmniPixelApp._plain_command_name(button.text())
        if not name or not any(ch.isalnum() for ch in name):
            name = OmniPixelApp._plain_command_name(
                str(button.toolTip() or "").split("\n")[0])
        if not name or len(name) > 90 or not any(ch.isalnum() for ch in name):
            return ""
        return name

    def searchable_commands(self):
        """Every menu command and every toolbar or panel button that can run.

        Menu actions and their nesting give the full command list. The button
        pass adds tools that exist only on a toolbar or panel, such as the 3D
        shape buttons. A button with no useful name is skipped.
        """
        found = []
        seen_actions = set()
        seen_widgets = set()

        def add_action(action, path, kind="menu"):
            if action is None or action.isSeparator():
                return
            if action is getattr(self, "tool_search_action", None):
                return
            name = self._plain_command_name(action.text())
            if not name:
                return
            marker = id(action)
            if marker in seen_actions:
                return
            seen_actions.add(marker)
            shortcut = action.shortcut().toString()
            tip = str(action.toolTip() or action.statusTip() or "").strip()
            found.append({"name": name, "path": path, "shortcut": shortcut,
                          "tip": tip, "kind": kind, "action": action,
                          "widget": None})

        def scan_menu(menu, parents, kind="menu"):
            if menu is None:
                return
            for action in menu.actions():
                if action.isSeparator():
                    continue
                name = self._plain_command_name(action.text())
                sub = action.menu()
                if sub is not None:
                    scan_menu(sub, parents + ([name] if name else []), kind)
                    continue
                add_action(action, " > ".join(parents), kind)

        for top in self.menuBar().actions():
            # The Brand Kit menu lists its tools under the plain name.
            title = self._plain_command_name(self._menu_key(top))
            if top.menu() is not None:
                scan_menu(top.menu(), [title] if title else [])

        for button in self.findChildren(QToolButton):
            if button.window() is not self or id(button) in seen_widgets:
                continue
            where = self._command_where(button)
            name = self._button_command_name(button)
            seen_widgets.add(id(button))
            if name:
                found.append({"name": name, "path": where, "shortcut": "",
                              "tip": str(button.toolTip() or "").strip(),
                              "kind": "toolbar" if where.startswith("Toolbar:")
                              else "button", "action": None, "widget": button})
            if button.menu() is not None:
                scan_menu(button.menu(),
                          [where] + ([name] if name else []), "toolbar")

        for button in self.findChildren(QPushButton):
            if button.window() is not self or id(button) in seen_widgets:
                continue
            name = self._button_command_name(button)
            if not name:
                continue
            where = self._command_where(button)
            seen_widgets.add(id(button))
            found.append({"name": name, "path": where, "shortcut": "",
                          "tip": str(button.toolTip() or "").strip(),
                          "kind": "toolbar" if where.startswith("Toolbar:")
                          else "button", "action": None, "widget": button})

        return found

    def _action(self, menu, label, slot, shortcut=None, checkable=False, checked=False):
        act = QAction(label, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        if checkable:
            act.setCheckable(True)
            act.setChecked(checked)
            act.toggled.connect(slot)
        else:
            act.triggered.connect(slot)
        menu.addAction(act)
        return act

    # ---------- keyboard shortcuts ----------
    KIND_NAMES = {"image": "Image", "audio": "Sound", "video": "Video",
                  "3d": "3D"}
    TAB_KINDS = ("image", "audio", "video", "3d")

    def _build_shortcut_registry(self):
        """List every command with a default key, and the tabs it shows on."""
        self._shortcut_actions = {}
        self._shortcut_meta = {}
        self._shortcut_defaults = {}
        self._shortcut_order = []
        counts = {}

        def add_action(act, path, kinds):
            label = self._plain_command_name(act.text())
            if not label:
                return
            key = act.shortcut().toString()
            if not key:
                return
            base = " > ".join(list(path) + [label])
            cid = base
            if cid in self._shortcut_actions:
                counts[base] = counts.get(base, 1) + 1
                cid = "%s #%d" % (base, counts[base])
            kinds = tuple(kind for kind in self.TAB_KINDS if kind in kinds)
            if not kinds:
                kinds = self.TAB_KINDS
            labels = [self.KIND_NAMES[kind] for kind in kinds]
            tabs = ("All tabs" if len(kinds) == len(self.TAB_KINDS)
                    else ", ".join(labels))
            self._shortcut_actions[cid] = act
            self._shortcut_defaults[cid] = key
            self._shortcut_meta[cid] = {
                "name": label, "menu": " > ".join(path) or "Menu",
                "kinds": kinds, "tabs": tabs}
            self._shortcut_order.append(cid)

        def limit_kinds(act, kinds, path):
            if path and path[0] in ("File", "Edit", "View"):
                rule = self.ITEM_KINDS.get(act.text())
                if rule is not None:
                    return tuple(kind for kind in kinds if kind in rule)
            return kinds

        def walk(menu, path, kinds):
            for act in menu.actions():
                if act.isSeparator():
                    continue
                sub = act.menu()
                if sub is not None:
                    label = self._plain_command_name(act.text())
                    walk(sub, path + ([label] if label else []),
                         limit_kinds(act, kinds, path))
                    continue
                add_action(act, path, limit_kinds(act, kinds, path))

        for top in self.menuBar().actions():
            if top.isSeparator() or top.menu() is None:
                continue
            key_name = self._menu_key(top)
            title = self._plain_command_name(key_name)
            kinds = self.MENUS_FOR_KIND.get(key_name, self.TAB_KINDS)
            walk(top.menu(), [title], tuple(kinds))

    def shortcut_entries(self):
        """Every shortcut command, with its current key and its default."""
        entries = []
        for cid in self._shortcut_order:
            meta = self._shortcut_meta[cid]
            act = self._shortcut_actions.get(cid)
            key = act.shortcut().toString() if act is not None else ""
            default = self._shortcut_defaults.get(cid, "")
            entries.append({
                "id": cid, "name": meta["name"], "menu": meta["menu"],
                "kinds": meta["kinds"], "tabs": meta["tabs"],
                "key": key, "default": default, "changed": key != default})
        return entries

    def _shortcut_clash_map(self, keys):
        """Find keys used by two or more commands on the same tab."""
        clashes = []
        for kind in self.TAB_KINDS:
            by_key = {}
            for cid in self._shortcut_order:
                if kind not in self._shortcut_meta[cid]["kinds"]:
                    continue
                key = keys.get(cid, self._shortcut_defaults[cid])
                if key:
                    by_key.setdefault(key, []).append(cid)
            for key, ids in by_key.items():
                if len(ids) > 1:
                    clashes.append({"kind": kind, "key": key, "ids": ids})
        return clashes

    def _set_action_shortcut(self, cid, key):
        act = self._shortcut_actions.get(cid)
        if act is not None:
            act.setShortcut(QKeySequence(key) if key else QKeySequence())

    def apply_shortcut_keys(self, keys, save=True):
        """Use these keys now, and keep the changed ones for the next start."""
        effective = {}
        for cid in self._shortcut_order:
            key = keys.get(cid, self._shortcut_defaults[cid])
            key = QKeySequence(key).toString() if key else ""
            effective[cid] = key
            self._set_action_shortcut(cid, key)
        self.shortcut_overrides = {
            cid: key for cid, key in effective.items()
            if key != self._shortcut_defaults[cid]}
        self._refresh_tool_tooltips()
        if save:
            return self._save_shortcuts()
        return True

    def _refresh_tool_tooltips(self):
        """Put the current tool keys in the tool button tips."""
        buttons = getattr(self, "tool_buttons", None)
        if not buttons:
            return
        for name, _shortcut, key in DEFAULT_TOOLS:
            btn = buttons.get(key)
            if btn is None:
                continue
            act = self._shortcut_actions.get("Tools > " + name)
            shown = act.shortcut().toString() if act is not None else ""
            btn.setToolTip(f"{name} ({shown})" if shown else name)

    def _save_shortcuts(self):
        try:
            omp_support.atomic_json_dump(
                self.shortcuts_path,
                {"version": 1, "overrides": dict(self.shortcut_overrides)},
                indent=1)
            return True
        except Exception as exc:
            omp_support.log_error("Save shortcuts", exc)
            return False

    def _load_shortcuts(self):
        """Read the saved keys and use them. Bad files keep the defaults."""
        raw = {}
        try:
            with open(self.shortcuts_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                overrides = data.get("overrides", data)
                if isinstance(overrides, dict):
                    raw = overrides
        except Exception:
            raw = {}
        proposed = dict(self._shortcut_defaults)
        for cid in self._shortcut_order:
            value = raw.get(cid)
            if not isinstance(value, str):
                continue
            text = value.strip()
            key = QKeySequence(text).toString() if text else ""
            if text and not key:
                continue
            if key != self._shortcut_defaults[cid]:
                proposed[cid] = key
        if self._shortcut_clash_map(proposed):
            # A bad file may clash. Keep only the overrides that are safe.
            keys = dict(self._shortcut_defaults)
            for cid in self._shortcut_order:
                key = proposed[cid]
                if key == self._shortcut_defaults[cid]:
                    continue
                trial = dict(keys)
                trial[cid] = key
                if any(cid in clash["ids"]
                       for clash in self._shortcut_clash_map(trial)):
                    continue
                keys[cid] = key
            proposed = keys
        self.apply_shortcut_keys(proposed, save=False)

    def reset_shortcut_keys(self, kind=None, ids=None):
        """Put one tab, chosen commands or every command back on its default."""
        keys = {}
        for cid in self._shortcut_order:
            act = self._shortcut_actions.get(cid)
            key = act.shortcut().toString() if act is not None else ""
            reset = (cid in ids if ids is not None
                     else (kind is None
                           or kind in self._shortcut_meta[cid]["kinds"]))
            keys[cid] = self._shortcut_defaults[cid] if reset else key
        return self.apply_shortcut_keys(keys, save=True)

    def open_shortcut_editor(self):
        """Open the window that changes, saves and resets the keys."""
        ShortcutEditorDialog(self).exec()

    # ---------- right-click menu ----------
    def _pick_canvas_color(self, img_pt, background=False):
        """Take the color under a point as the foreground or background color."""
        color = self.canvas._sample_color(img_pt)
        if background:
            self.canvas.bg_color = color
        else:
            self.canvas.brush_color = color
        self.update_swatches()
        self.status_label.setText(
            f"{'Background' if background else 'Foreground'} color set to {color}")

    def _set_clone_source(self, img_pt):
        self.canvas.clone_source = img_pt
        self.canvas.clone_offset = None
        self.status_label.setText(f"Clone source set at {img_pt}")

    def _copy_color_at(self, img_pt):
        r, g, b = self.canvas._sample_color(img_pt)
        QApplication.clipboard().setText(f"#{r:02x}{g:02x}{b:02x}")
        self.status_label.setText(f"Copied color #{r:02x}{g:02x}{b:02x}.")

    def _cancel_crop(self):
        self.canvas.selection_rect = None
        self.canvas.update()
        self.status_label.setText("Crop box removed.")

    def _clear_selection_pixels(self):
        layer = self.engine.active_layer()
        if self.engine.selection is None:
            self.status_label.setText("Make a selection first.")
            return
        if layer is None or layer.locked:
            self.status_label.setText("The layer is locked. Nothing was cleared.")
            return
        self._push_history()
        self.engine.clear_active_pixels()
        self.update_preview()
        self.status_label.setText("Cleared the selected pixels.")

    def _magic_erase_here(self, img_pt):
        self._push_history()
        self.canvas._magic_erase(img_pt)
        self.update_preview()
        self.status_label.setText("Erased the similar area.")

    def _bucket_fill_here(self, img_pt):
        self._push_history()
        self.canvas._bucket_fill(img_pt)
        self.update_preview()
        self.status_label.setText("Filled the similar area.")

    def _magic_wand_here(self, img_pt):
        self._push_history()
        self.engine.magic_wand_selection(img_pt[0], img_pt[1], tolerance=30)
        self.after_selection_change()
        self.status_label.setText("Selected the similar area.")

    def build_canvas_context_menu(self, img_pt):
        """Build the right-click menu for the picture. It follows the active tool."""
        canvas = self.canvas
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.setMinimumWidth(250)
        menu.setStyleSheet(
            "QMenu::item { padding: 5px 26px 5px 26px; }"
            "QMenu::separator { height: 1px; background: #3f3f46; margin: 4px 8px; }")
        tool = canvas.active_tool
        tool_label = next((t[0] for t in DEFAULT_TOOLS if t[2] == tool),
                          tool.replace("_", " ").title())
        layer = self.engine.active_layer()
        count = len(self.engine.layers)
        index = self.engine.active_layer_idx
        has_sel = self.engine.selection is not None
        has_clip = self.clip_layer is not None or self.clip_patch is not None
        locked = layer is not None and layer.locked

        def add(target, label, slot=None, enabled=True, tip=None):
            act = QAction(label, menu)
            act.setEnabled(enabled)
            if tip:
                act.setToolTip(tip)
            if slot is not None:
                act.triggered.connect(lambda _checked=False, s=slot: s())
            target.addAction(act)
            return act

        def add_check(target, label, slot, checked, tip=None):
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(bool(checked))
            if tip:
                act.setToolTip(tip)
            act.toggled.connect(slot)
            target.addAction(act)
            return act

        header = QAction(f"{tool_label}  ·  {img_pt[0]}, {img_pt[1]} px", menu)
        button = self.tool_buttons.get(tool)
        if button is not None and not button.icon().isNull():
            header.setIcon(button.icon())
        header.setEnabled(False)
        header.setToolTip("This menu changes with the active tool.")
        menu.addAction(header)
        menu.addSeparator()

        add(menu, "Undo (Ctrl+Z)", self.undo, enabled=bool(self.history),
            tip="Undo the last change")
        add(menu, "Redo (Ctrl+Shift+Z)", self.redo, enabled=bool(self.redo_stack),
            tip="Redo the last undone change")
        menu.addSeparator()

        # Clipboard and fill work the same for every tool.
        add(menu, "Copy Selection (Ctrl+C)" if has_sel else "Copy Layer (Ctrl+C)",
            lambda: self.copy_layer(), enabled=layer is not None,
            tip="Copy the selected pixels. With no selection, copy the whole layer.")
        lock_tip = "The layer is locked. Unlock it in Layer > Toggle Lock."
        if has_sel:
            add(menu, "Cut to New Layer (Ctrl+X)", self._cut_to_layer,
                enabled=not locked,
                tip=lock_tip if locked else
                "Move the selected pixels to a new layer above this one.")
        if has_clip:
            add(menu, "Paste as Layer (Ctrl+V)", self.paste_layer,
                tip="Paste the copied pixels as a new layer.")
        add(menu, "Fill Selection with Foreground (Alt+Backspace)" if has_sel
            else "Fill Layer with Foreground (Alt+Backspace)", self._fill_fg,
            enabled=layer is not None and not locked,
            tip=lock_tip if locked else
            "Fill the selection or the layer with the foreground color.")
        if has_sel:
            add(menu, "Clear Selected Pixels", self._clear_selection_pixels,
                enabled=not locked,
                tip=lock_tip if locked else "Make the selected pixels clear.")
        menu.addSeparator()

        # The active tool decides this part.
        section_mark = len(menu.actions())
        if tool == "move":
            add(menu, "Free Transform... (Ctrl+T)", self._free_transform,
                enabled=layer is not None)
            add(menu, "Flip Layer Horizontal", lambda: self._flip_layer(True),
                enabled=layer is not None)
            add(menu, "Flip Layer Vertical", lambda: self._flip_layer(False),
                enabled=layer is not None)
        elif tool in ("marquee", "ellipse", "lasso", "wand"):
            if tool == "wand":
                add(menu, "Select Similar Area Here",
                    lambda: self._magic_wand_here(img_pt),
                    tip="Select the area of similar color under this point.")
            add(menu, "Select All (Ctrl+A)", self._select_all)
            add(menu, "Deselect (Ctrl+D)", self._deselect, enabled=has_sel)
            add(menu, "Invert Selection (Ctrl+Shift+I)", self._invert_selection)
            add(menu, "Feather Selection...", self._feather_dialog, enabled=has_sel)
            add(menu, "Grow Selection", lambda: self._grow(4), enabled=has_sel)
            add(menu, "Add Mask from Selection", self._add_mask, enabled=has_sel)
            add(menu, "Crop to Selection", self._apply_crop, enabled=has_sel)
            if tool == "wand":
                add(menu, "Select Subject", self._select_subject)
        elif tool == "crop":
            box = canvas.selection_rect is not None
            add(menu, "Apply Crop (Enter)", self._apply_crop, enabled=box or has_sel)
            add(menu, "Cancel Crop", self._cancel_crop, enabled=box)
            ratio_menu = menu.addMenu("Crop Ratio")
            for label, text in (("Free", "Crop: Free"), ("1:1", "Crop: 1:1"),
                                ("4:3", "Crop: 4:3"), ("3:2", "Crop: 3:2"),
                                ("16:9", "Crop: 16:9"), ("5:4", "Crop: 5:4")):
                act = QAction(label, ratio_menu)
                act.setCheckable(True)
                act.setChecked(self.combo_crop_ratio.currentText() == text)
                act.triggered.connect(
                    lambda _checked=False, t=text: self.combo_crop_ratio.setCurrentText(t))
                ratio_menu.addAction(act)
        elif tool in self.BRUSH_TOOLS:
            if tool == "magic_eraser":
                add(menu, "Erase Similar Area Here",
                    lambda: self._magic_erase_here(img_pt),
                    tip="Erase the area of similar color under this point.")
            else:
                add(menu, "Larger Brush",
                    lambda: self.set_brush_size(canvas.brush_size + 5),
                    tip="Use a brush 5 px larger.")
                add(menu, "Smaller Brush",
                    lambda: self.set_brush_size(canvas.brush_size - 5),
                    tip="Use a brush 5 px smaller.")
                presets = menu.addMenu("Brush Presets")
                for preset_index, preset in enumerate(self.brush_presets):
                    name = str(preset[0]) if preset else f"Preset {preset_index + 1}"
                    act = QAction(name, presets)
                    act.triggered.connect(
                        lambda _checked=False, i=preset_index: self.apply_brush_preset(i))
                    presets.addAction(act)
            if tool in ("clone", "heal"):
                add(menu, "Set Clone Source Here",
                    lambda: self._set_clone_source(img_pt),
                    tip="Use this point as the clone or heal source.")
        elif tool == "text":
            add(menu, "Add Text Here...", lambda: canvas._add_text_at(img_pt))
            add(menu, "Edit Text Layer...", self.edit_text_layer,
                enabled=bool(layer is not None and layer.text_info))
        elif tool in ("pen", "freeform_pen", "path_select"):
            has_path = canvas.has_path()
            add(menu, "New Path", self.path_new,
                tip="Finish this line and start another one. The first line stays.")
            add(menu, "Finish Path", self.path_finish,
                enabled=bool(canvas.pen_nodes),
                tip="Close this path. Click again to start a new line.")
            color_act = add(menu, "Pen Color...", self._pick_pen_color,
                            tip="Choose the color for the pen fill and stroke.")
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(*canvas.brush_color))
            color_act.setIcon(QIcon(swatch))
            add(menu, "Pick Pen Color Here",
                lambda: self._pick_canvas_color(img_pt),
                tip="Use this pixel's color for the pen fill and stroke.")
            add(menu, "Swap Foreground and Background", self._swap_colors)
            add(menu, "Fill Path", self.path_fill, enabled=has_path,
                tip="Fill the pen path with the pen color.")
            add(menu, "Stroke Path", self.path_stroke, enabled=has_path,
                tip="Stroke the pen path with the current brush size.")
            add(menu, "Make Selection from Path", self.path_make_selection,
                enabled=has_path)
            add(menu, "Delete Path", self.path_delete, enabled=has_path)
            add(menu, "Delete All Paths", self.path_delete_all, enabled=has_path)
            mode_menu = menu.addMenu("Pen Mode")
            for label in ("Path", "Shape", "Selection"):
                act = QAction(label, mode_menu)
                act.setCheckable(True)
                act.setChecked(self.pen_mode == label)
                act.triggered.connect(
                    lambda _checked=False, t=label: self.combo_pen_mode.setCurrentText(t))
                mode_menu.addAction(act)
        elif tool == "eyedropper":
            add(menu, "Swap Foreground and Background", self._swap_colors)
            add(menu, "Copy Color as Hex", lambda: self._copy_color_at(img_pt),
                tip="Copy this pixel's color as text, like #ff8800.")
        elif tool == "bucket":
            add(menu, "Fill Similar Area Here",
                lambda: self._bucket_fill_here(img_pt),
                tip="Fill the area of similar color under this point.")
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool in ("gradient", "shape"):
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool == "line":
            add(menu, "Thicker Line",
                lambda: self.set_brush_size(canvas.brush_size + 5))
            add(menu, "Thinner Line",
                lambda: self.set_brush_size(canvas.brush_size - 5))
            add(menu, "Swap Foreground and Background", self._swap_colors)
        elif tool in ("zoom", "pan"):
            add(menu, "Zoom In", lambda: canvas.zoom_by(1.25))
            add(menu, "Zoom Out", lambda: canvas.zoom_by(1 / 1.25))
            add(menu, "Fit on Screen (Ctrl+0)", canvas.fit_to_window)
            add(menu, "Actual Pixels (Ctrl+1)", canvas.actual_size)
            add(menu, "Reset Rotation and Pan", canvas.reset_view)
        if len(menu.actions()) > section_mark:
            menu.addSeparator()

        # These commands stay in the same place for every tool.
        sel_menu = menu.addMenu("Select")
        add(sel_menu, "All (Ctrl+A)", self._select_all)
        add(sel_menu, "Deselect (Ctrl+D)", self._deselect, enabled=has_sel)
        add(sel_menu, "Inverse (Ctrl+Shift+I)", self._invert_selection)
        sel_menu.addSeparator()
        add(sel_menu, "Feather Selection...", self._feather_dialog, enabled=has_sel)
        add(sel_menu, "Grow Selection", lambda: self._grow(4), enabled=has_sel)
        add(sel_menu, "Make Selection from Path", self.path_make_selection,
            enabled=canvas.has_path())
        sel_menu.addSeparator()
        add(sel_menu, "Add Mask from Selection", self._add_mask, enabled=has_sel)
        add(sel_menu, "Select Subject", self._select_subject)

        layer_menu = menu.addMenu("Layer")
        add(layer_menu, "New Layer (Ctrl+Shift+N)", self._create_blank_layer)
        add(layer_menu, "Duplicate Layer (Ctrl+J)", self._duplicate_layer,
            enabled=layer is not None)
        add(layer_menu, "Delete Layer", self._delete_layer, enabled=count > 1)
        layer_menu.addSeparator()
        add(layer_menu, "Bring Forward (Ctrl+])", lambda: self._move_layer(1),
            enabled=layer is not None and index < count - 1)
        add(layer_menu, "Send Backward (Ctrl+[)", lambda: self._move_layer(-1),
            enabled=layer is not None and index > 0)
        add(layer_menu, "Merge Down (Ctrl+E)", self._merge_down,
            enabled=layer is not None and index > 0)
        layer_menu.addSeparator()
        add(layer_menu, "Toggle Lock", self._toggle_lock, enabled=layer is not None)
        add(layer_menu, "Show / Hide Layer", self._toggle_layer_visibility,
            enabled=layer is not None)
        layer_menu.addSeparator()
        add(layer_menu, "Layer Style...", self.layer_style, enabled=layer is not None)
        add(layer_menu, "Edit Text...", self.edit_text_layer,
            enabled=bool(layer is not None and layer.text_info))

        view_menu = menu.addMenu("View")
        add(view_menu, "Zoom In", lambda: canvas.zoom_by(1.25))
        add(view_menu, "Zoom Out", lambda: canvas.zoom_by(1 / 1.25))
        add(view_menu, "Fit on Screen", canvas.fit_to_window)
        add(view_menu, "Actual Pixels", canvas.actual_size)
        add(view_menu, "Reset Rotation and Pan", canvas.reset_view)
        view_menu.addSeparator()
        add_check(view_menu, "Show Rulers", self._toggle_rulers, canvas.show_rulers)
        add_check(view_menu, "Show Guides", self._toggle_guides, canvas.show_guides)
        add_check(view_menu, "Show Transparency Checker", self._toggle_checker,
                  canvas.show_checker)
        add(view_menu, "Clear Guides", canvas.clear_guides)

        menu.addSeparator()
        add(menu, "Pick Foreground Color Here",
            lambda: self._pick_canvas_color(img_pt, False),
            tip="Use the color under this point as the foreground color.")
        add(menu, "Pick Background Color Here",
            lambda: self._pick_canvas_color(img_pt, True),
            tip="Use the color under this point as the background color.")
        return menu

    def show_canvas_context_menu(self, global_pos, img_pt):
        """Open the picture menu. It follows the tool that is active now."""
        if not self.engine.layers or img_pt is None:
            return
        menu = self.build_canvas_context_menu(img_pt)
        try:
            menu.exec(global_pos)
        finally:
            menu.deleteLater()

    # ---------- brush presets / pen paths ----------
    @staticmethod
    def _set_slider(slider, value):
        slider.blockSignals(True)
        slider.setValue(int(max(slider.minimum(), min(slider.maximum(), value))))
        slider.blockSignals(False)

    def apply_brush_preset(self, index):
        if index < 0 or index >= len(self.brush_presets):
            return
        preset = list(self.brush_presets[index])
        while len(preset) < 13:
            preset.append(0)
        (_name, size, hardness, opacity, spacing, scatter, mode,
         roundness, angle, taper, dual_size, dual_opacity, dual_distance) = preset[:13]
        if roundness <= 0:
            roundness = 100
        if dual_opacity <= 0:
            dual_opacity = 60
        if dual_distance <= 0:
            dual_distance = 55
        c = self.canvas
        c.brush_size = int(size)
        c.brush_hardness = float(hardness)
        c.brush_opacity = float(opacity)
        c.spacing = int(spacing)
        c.scatter = int(scatter)
        c.brush_mode = mode
        c.brush_roundness = float(roundness) / 100.0
        c.brush_angle = float(angle)
        c.taper = int(taper)
        c.dual_enabled = bool(dual_size) > 0
        c.dual_size = int(dual_size) if dual_size else 50
        c.dual_opacity = int(dual_opacity)
        c.dual_distance = int(dual_distance)
        self._set_slider(self.slider_brush, int(size))
        self._set_slider(self.slider_hardness, int(round(hardness * 100)))
        self._set_slider(self.slider_flow, int(round(opacity * 100)))
        self._set_slider(self.slider_spacing, int(spacing))
        self._set_slider(self.slider_scatter, int(scatter))
        self._set_slider(self.slider_roundness, int(roundness))
        self._set_slider(self.slider_angle, int(angle))
        self._set_slider(self.slider_taper, int(taper))
        self._set_slider(self.slider_dual_size, int(c.dual_size))
        self._set_slider(self.slider_dual_opacity, int(dual_opacity))
        self.lbl_brush_size.setText(f"Size: {int(size)}px")
        self.lbl_hardness.setText(f"Hardness: {int(round(hardness * 100))}%")
        self.lbl_flow.setText(f"Opacity: {int(round(opacity * 100))}%")
        self.lbl_spacing.setText(f"Spacing: {int(spacing)}%")
        self.lbl_scatter.setText(f"Scatter: {int(scatter)}%")
        self.lbl_roundness.setText(f"Roundness: {int(roundness)}%")
        self.lbl_angle.setText(f"Angle: {int(angle)} deg")
        self.lbl_taper.setText(f"Taper: {int(taper)}%")
        self.lbl_dual_size.setText(f"Dual size: {int(c.dual_size)}%")
        self.lbl_dual_opacity.setText(f"Dual opacity: {int(dual_opacity)}%")
        self.chk_dual.blockSignals(True)
        self.chk_dual.setChecked(c.dual_enabled)
        self.chk_dual.blockSignals(False)
        self.combo_brush_mode.blockSignals(True)
        self.combo_brush_mode.setCurrentText(mode)
        self.combo_brush_mode.blockSignals(False)
        self.status_label.setText(f"Brush preset: {preset[0]} (mode {mode})")
        c.update()

    def save_brush_preset(self):
        name, ok = QInputDialog.getText(self, "Save Brush Preset", "Preset name:",
                                        text=f"Brush {len(self.brush_presets) + 1}")
        if not ok or not name.strip():
            return
        c = self.canvas
        self.brush_presets.append([name.strip(), c.brush_size, c.brush_hardness,
                                   c.brush_opacity, c.spacing, c.scatter, c.brush_mode,
                                   int(round(c.brush_roundness * 100)), int(c.brush_angle),
                                   int(c.taper),
                                   int(c.dual_size) if c.dual_enabled else 0,
                                   int(c.dual_opacity), int(c.dual_distance)])
        self.combo_preset.blockSignals(True)
        self.combo_preset.addItem(name.strip())
        self.combo_preset.setCurrentIndex(self.combo_preset.count() - 1)
        self.combo_preset.blockSignals(False)
        self.status_label.setText(f"Saved brush preset: {name.strip()}")

    def _change_spacing(self, val):
        self.canvas.spacing = int(val)
        self.lbl_spacing.setText(f"Spacing: {int(val)}%")

    def _change_scatter(self, val):
        self.canvas.scatter = int(val)
        self.lbl_scatter.setText(f"Scatter: {int(val)}%")

    def _change_brush_mode(self, text):
        self.canvas.brush_mode = text

    def _change_roundness(self, val):
        self.canvas.brush_roundness = val / 100.0
        self.lbl_roundness.setText(f"Roundness: {val}%")

    def _change_angle(self, val):
        self.canvas.brush_angle = float(val)
        self.lbl_angle.setText(f"Angle: {val} deg")

    def _change_taper(self, val):
        self.canvas.taper = int(val)
        self.lbl_taper.setText(f"Taper: {val}%")

    def _toggle_pressure(self, checked):
        self.canvas.use_pressure = bool(checked)
        self.status_label.setText("Pen pressure is on." if checked
                                  else "Pen pressure is off. The brush keeps one size.")

    def _toggle_dual(self, checked):
        self.canvas.dual_enabled = bool(checked)

    def _change_dual_size(self, val):
        self.canvas.dual_size = int(val)
        self.lbl_dual_size.setText(f"Dual size: {val}%")

    def _change_dual_opacity(self, val):
        self.canvas.dual_opacity = int(val)
        self.lbl_dual_opacity.setText(f"Dual opacity: {val}%")

    def _change_dual_distance(self, val):
        self.canvas.dual_distance = int(val)

    def _change_pen_mode(self, text):
        self.pen_mode = text

    def _current_path_or_none(self):
        pts = self.canvas.current_path_points(closed=True)
        if len(pts) < 3:
            QMessageBox.information(self, "Path", "Draw a path with the Pen tool first.")
            return None
        return pts

    def path_make_selection(self):
        pts = self._current_path_or_none()
        if pts is None:
            return
        self._push_history()
        self.engine.set_polygon_selection(pts)
        self.after_selection_change()
        self.canvas._remove_active_path()
        self.status_label.setText("Path turned into a selection. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def _path_layer_ready(self, action):
        layer = self.engine.active_layer()
        if layer is None or layer.locked:
            self.status_label.setText(f"Path not {action}. The layer is locked.")
            return False
        return True

    def path_fill(self):
        pts = self._current_path_or_none()
        if pts is None or not self._path_layer_ready("filled"):
            return
        self._push_history()
        self.canvas.fill_polygon(pts)
        self.refresh_layer_list()
        self.update_preview()
        self.canvas._remove_active_path()
        self.status_label.setText("Path filled. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def path_stroke(self):
        pts = self._current_path_or_none()
        if pts is None or not self._path_layer_ready("stroked"):
            return
        self._push_history()
        self.canvas.stroke_polygon(pts, closed=True)
        self.refresh_layer_list()
        self.update_preview()
        self.canvas._remove_active_path()
        self.status_label.setText("Path stroked with the current brush size. "
                                  f"{len(self.canvas.pen_paths)} path(s) still on the picture.")

    def path_new(self):
        self.canvas.new_pen_path()

    def path_finish(self):
        self.canvas.finish_current_path(True)

    def path_delete(self):
        self.canvas._remove_active_path()
        self.status_label.setText("Path deleted. "
                                  f"{len(self.canvas.pen_paths)} path(s) left.")

    def path_delete_all(self):
        self.canvas._clear_path()
        self.status_label.setText("All pen paths deleted.")

    def _toggle_panels(self):
        dock = getattr(self, "tool_dock_widget", None)
        panel = dock if dock is not None else self.tool_scroll
        show = not panel.isVisible()
        panel.setVisible(show)
        self.right_scroll.setVisible(show)
        self.status_label.setText("Panels shown." if show
                                  else "Panels hidden. Press Tab to show them.")

    # ---------- swatches and recent colours ----------
    def _use_swatch(self, rgb):
        self.canvas.brush_color = tuple(int(c) for c in rgb)
        self.update_swatches()

    def _use_recent(self, btn):
        rgb = btn.property("rgb")
        if rgb:
            self._use_swatch(tuple(rgb))

    def _push_recent_color(self, rgb):
        if not hasattr(self, "recent_buttons"):
            return
        rgb = [int(rgb[0]), int(rgb[1]), int(rgb[2])]
        if rgb in self.recent_colors:
            self.recent_colors.remove(rgb)
        self.recent_colors.insert(0, rgb)
        self.recent_colors = self.recent_colors[:len(self.recent_buttons)]
        for i, btn in enumerate(self.recent_buttons):
            if i < len(self.recent_colors):
                c = self.recent_colors[i]
                btn.setProperty("rgb", list(c))
                btn.setStyleSheet(
                    f"background-color: rgb({c[0]}, {c[1]}, {c[2]});"
                    " border: 1px solid #3f3f46; border-radius: 3px;")
                btn.setToolTip("%02X%02X%02X" % (c[0], c[1], c[2]))
                btn.setEnabled(True)
            else:
                btn.setProperty("rgb", None)
                btn.setStyleSheet("background-color: #27272a; border: 1px dashed #3f3f46;"
                                  " border-radius: 3px;")
                btn.setToolTip("")
                btn.setEnabled(False)

    # ---------- brush extras ----------
    def _change_stab(self, val):
        self.canvas.stab_amount = int(val)
        self.lbl_stab.setText(f"Stabilizer: {val}%")

    def _change_pcurve(self, val):
        self.canvas.pressure_curve = val / 100.0
        self.lbl_pcurve.setText(f"Pressure curve: {val / 100.0:.2f}")

    # ---------- groups ----------
    def _refresh_group_controls(self):
        if not hasattr(self, "combo_group"):
            return
        names = self.engine.group_names()
        layer = self.engine.active_layer()
        self.combo_group.blockSignals(True)
        self.combo_group.clear()
        self.combo_group.addItem("No Group")
        for name in names:
            self.combo_group.addItem(name)
        current = layer.group if layer is not None and layer.group in names else "No Group"
        self.combo_group.setCurrentText(current or "No Group")
        self.combo_group.blockSignals(False)
        if hasattr(self, "chk_clip"):
            self.chk_clip.blockSignals(True)
            self.chk_clip.setChecked(bool(layer is not None and layer.clipped))
            self.chk_clip.blockSignals(False)
        info = self.engine.group_info(current) if current != "No Group" else None
        if hasattr(self, "slider_group_op"):
            self.slider_group_op.blockSignals(True)
            self.slider_group_op.setEnabled(info is not None)
            self.slider_group_op.setValue(int(round(100 * (info or {}).get("opacity", 1.0))))
            self.slider_group_op.blockSignals(False)
            self.combo_group_blend.blockSignals(True)
            self.combo_group_blend.setEnabled(info is not None)
            self.combo_group_blend.setCurrentText((info or {}).get("blend", "Normal"))
            self.combo_group_blend.blockSignals(False)

    def _change_group_opacity(self, val):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            return
        info["opacity"] = max(0.0, min(1.0, val / 100.0))
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.update_preview()

    def _change_group_blend(self, text):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            return
        info["blend"] = text
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.update_preview()

    def _change_crop_ratio(self, text):
        ratios = {"Crop: 1:1": (1, 1), "Crop: 4:3": (4, 3), "Crop: 3:2": (3, 2),
                  "Crop: 16:9": (16, 9), "Crop: 5:4": (5, 4)}
        self.canvas.crop_aspect = ratios.get(text)
        if self.canvas.crop_aspect:
            self._select_tool("crop")

    def _assign_group(self, text):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        layer.group = None if text in ("", "No Group") else text
        self.refresh_layer_list()
        self.update_preview()

    def _new_group(self):
        name, ok = QInputDialog.getText(self, "New Group", "Group name:",
                                        text=f"Group {len(self.engine.groups) + 1}")
        if not ok or not name.strip():
            return
        self._push_history()
        created = self.engine.add_group(name.strip())
        layer = self.engine.active_layer()
        if layer is not None:
            layer.group = created
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_group_visible(self):
        info = self.engine.group_info(self.combo_group.currentText())
        if info is None:
            self.status_label.setText("Choose a group first.")
            return
        self._push_history()
        info["visible"] = not bool(info.get("visible", True))
        self.refresh_layer_list()
        self.update_preview()

    def _rename_group(self):
        name = self.combo_group.currentText()
        if self.engine.group_info(name) is None:
            return
        new, ok = QInputDialog.getText(self, "Rename Group", "New name:", text=name)
        if not ok or not new.strip():
            return
        self._push_history()
        self.engine.rename_group(name, new.strip())
        self.refresh_layer_list()
        self.update_preview()

    def _delete_group(self):
        name = self.combo_group.currentText()
        if self.engine.group_info(name) is None:
            return
        self._push_history()
        self.engine.delete_group(name)
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_clip(self, checked):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        layer.clipped = bool(checked)
        self.update_preview()

    # ---------- text ----------
    def edit_text_layer(self):
        layer = self.engine.active_layer()
        if layer is None or not layer.text_info:
            QMessageBox.information(self, "Edit Text", "Select a text layer first.")
            return
        dlg = TextLayerDialog(layer.text_info, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._push_history()
        self.engine.update_text_layer(layer, dlg.result_info())
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText("Text layer updated.")

    # ---------- view toggles ----------
    def open_full_screen(self):
        """Open the program window over the whole screen."""
        self.showFullScreen()

    def _toggle_full_screen(self, checked):
        """Fill the whole screen, or go back to a normal window."""
        if checked:
            self.showFullScreen()
        else:
            self.showNormal()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange:
            action = getattr(self, "full_screen_action", None)
            if action is not None:
                action.blockSignals(True)
                action.setChecked(self.isFullScreen())
                action.blockSignals(False)
        super().changeEvent(event)

    def _toggle_rulers(self, on):
        self.canvas.show_rulers = bool(on)
        self.canvas.update()

    def _toggle_guides(self, on):
        self.canvas.show_guides = bool(on)
        self.canvas.update()

    # ---------- batch ----------
    def open_batch(self):
        BatchDialog(self).exec()

    # ---------- actions ----------
    def open_actions(self):
        dlg = getattr(self, "_actions_dialog", None)
        if dlg is None:
            dlg = ActionsDialog(self)
            self._actions_dialog = dlg
        dlg.refresh()
        dlg.show()
        dlg.raise_()

    def _record(self, step):
        if not getattr(self, "recording", False):
            return
        self.recorded_steps.append(step)
        dlg = getattr(self, "_actions_dialog", None)
        if dlg is not None:
            dlg.refresh()
        self.status_label.setText(f"Recorded {len(self.recorded_steps)} step(s).")

    def play_actions(self, steps):
        if not steps or not self.engine.layers:
            return 0
        self._push_history()
        done = 0
        for step in steps:
            op = step.get("op")
            try:
                if op == "filter":
                    self.engine.apply_filter_to_active(step.get("key", "gaussian"),
                                                       float(step.get("amount", 1.0)))
                elif op == "adjust":
                    self.engine.adjust_active_layer(step.get("kind", "auto_tone"),
                                                    **step.get("args", {}))
                elif op == "rotate":
                    self.engine.rotate_canvas(int(step.get("k", 3)))
                elif op == "flip_canvas":
                    self.engine.flip_canvas(bool(step.get("h", True)))
                elif op == "flip_layer":
                    layer = self.engine.active_layer()
                    if layer is not None:
                        axis = 1 if step.get("h", True) else 0
                        layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
                        if layer.mask is not None:
                            layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
                        touch_layer(layer, full=True)
                elif op == "trim":
                    self.engine.trim()
                else:
                    continue
                done += 1
            except Exception:
                continue
        self.after_selection_change()
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(f"Played {done} action step(s).")
        return done

    # ---------- autosave ----------
    def _tab_autosave_path(self, index):
        """Recovery file for one tab. Tab 1 uses the old name."""
        if index <= 0:
            return self.autosave_path
        root, ext = os.path.splitext(self.autosave_path)
        return f"{root}.tab{index}{ext or '.omp'}"

    def _autosave_entries(self):
        """One entry for each tab that has a recovery file."""
        entries = []
        for index, doc in enumerate(self.docs):
            path = self._tab_autosave_path(index)
            if os.path.exists(path):
                entries.append({"index": index, "name": doc.doc_name,
                                "file": path, "active": index == self.current_doc,
                                "kind": getattr(doc, "kind", "image")})
        return entries

    def _write_autosave_index(self):
        entries = self._autosave_entries()
        if not entries:
            try:
                if os.path.exists(self.autosave_meta_path):
                    os.remove(self.autosave_meta_path)
            except OSError:
                pass
            return
        omp_support.atomic_write_text(
            self.autosave_meta_path,
            json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "count": len(entries), "entries": entries}))

    def _autosave_engine_copy(self, engine):
        """A light engine copy for the writer thread.

        Layer pixels are shared, so the window does not stall while a big
        picture is compressed. A dab during the write may tear one small spot
        in a recovery copy; the saved project is never touched.
        """
        clone = PhotoshopEngine()
        clone.canvas_size = engine.canvas_size
        clone.params = dict(engine.params)
        clone.groups = copy.deepcopy(engine.groups)
        clone.layers = []
        for layer in engine.layers:
            copy_layer = Layer(
                layer.name, layer.rgba, layer.visible, layer.opacity,
                layer.blend_mode, layer.mask, layer.locked,
                None if layer.effects is None else copy.deepcopy(layer.effects),
                None if layer.adjust is None else copy.deepcopy(layer.adjust))
            copy_layer.group = layer.group
            copy_layer.clipped = layer.clipped
            copy_layer.text_info = (None if layer.text_info is None
                                    else copy.deepcopy(layer.text_info))
            copy_layer.version = getattr(layer, "version", 0)
            copy_layer._paint_version = getattr(layer, "_paint_version", 0)
            clone.layers.append(copy_layer)
        clone.active_layer_idx = min(engine.active_layer_idx,
                                     max(0, len(clone.layers) - 1))
        return clone

    def _autosave_jobs(self, ignore_cached=False):
        """Capture what to write, on the window thread."""
        try:
            self.docs[self.current_doc] = self._capture_doc()
        except Exception as exc:
            omp_support.log_error("Autosave capture", exc)
        jobs = []
        for index, doc in enumerate(list(self.docs)):
            kind = getattr(doc, "kind", "image")
            path = self._tab_autosave_path(index)
            if kind == "audio":
                state = getattr(doc, "audio", None)
                if state is None and index == self.current_doc and hasattr(self, "audio_editor"):
                    try:
                        state = self.audio_editor.snapshot()
                    except Exception as exc:
                        omp_support.log_error("Autosave audio snapshot", exc)
                        state = None
                if state is not None:
                    jobs.append({"kind": "audio", "path": path,
                                 "state": state, "index": index, "doc": doc})
                continue
            if kind == "video":
                project = getattr(doc, "video_project", None)
                if project is None:
                    continue
                try:
                    data = project.to_dict()
                except Exception as exc:
                    omp_support.log_error("Autosave video snapshot", exc)
                    continue
                jobs.append({"kind": "video", "path": path, "data": data,
                             "index": index, "doc": doc})
                continue
            if doc.engine is None or not doc.engine.layers:
                continue
            version = getattr(doc.engine, "version", 0)
            if kind == "3d" and doc.scene is not None:
                version = (version, int(getattr(doc.scene, "version", 0)))
            if (not ignore_cached and doc.autosaved_version == version
                    and os.path.exists(path)):
                continue
            try:
                scene = (doc.scene.to_dict()
                         if kind == "3d" and doc.scene else None)
                snapshot = self._autosave_engine_copy(doc.engine)
                timeline = (doc.timeline.to_dict()
                            if getattr(doc, "timeline", None) else None)
            except Exception as exc:
                omp_support.log_error("Autosave image snapshot", exc)
                continue
            jobs.append({"kind": "image", "path": path, "engine": snapshot,
                         "scene": scene, "timeline": timeline,
                         "index": index, "doc": doc, "version": version})
        return jobs

    def _write_autosave_jobs(self, jobs):
        """Write the captured jobs now. Returns True when one file was made."""
        wrote = False
        for job in jobs:
            try:
                kind = job.get("kind")
                path = job["path"]
                if kind == "audio":
                    write_audio_recovery(path, job["state"])
                elif kind == "video":
                    omp_support.atomic_write_text(
                        path, json.dumps(job["data"]))
                else:
                    job["engine"].save_project(path, job.get("scene"),
                                               job.get("timeline"))
                doc = job.get("doc")
                if kind == "image" and doc is not None:
                    doc.autosaved_version = job.get("version")
                    if job.get("index") == self.current_doc:
                        self._autosaved_version = job.get("version")
                wrote = True
            except Exception as exc:
                omp_support.log_error("Autosave %s" % job.get("path"), exc)
        return wrote

    def _autosave(self, background=False):
        """Save a recovery copy of every open tab.

        No argument writes the files now, as before. background=True hands the
        writing to a worker thread; the timer uses that path.
        """
        if not self.docs or not hasattr(self, "tab_bar"):
            return False
        jobs = self._autosave_jobs()
        if background:
            thread = getattr(self, "_autosave_thread", None)
            if thread is not None:
                try:
                    if thread.isRunning():
                        return False
                except RuntimeError:
                    self._autosave_thread = None
            if not jobs:
                try:
                    self._write_autosave_index()
                except Exception as exc:
                    omp_support.log_error("Autosave index", exc)
                return False
            thread = AutosaveWorker(jobs, self)
            self._autosave_thread = thread
            thread.done.connect(self._on_autosave_done)
            thread.start()
            return True
        wrote = self._write_autosave_jobs(jobs)
        try:
            self._write_autosave_index()
        except Exception as exc:
            omp_support.log_error("Autosave index", exc)
            return False
        if wrote:
            count = len(self._autosave_entries())
            self.status_label.setText(f"Auto-saved {count} tab(s) for recovery.")
            self._update_title()
        return wrote

    def _autosave_timer_tick(self):
        """The two-minute timer asks for a background recovery save."""
        self._autosave(background=True)

    def _on_autosave_done(self, wrote, saved, errors):
        """A background recovery save finished. Update the window here."""
        thread = getattr(self, "_autosave_thread", None)
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.wait(3000)
            except Exception:
                pass
        for job in saved or []:
            if job.get("kind") != "image":
                continue
            doc = job.get("doc")
            if doc is not None and hasattr(doc, "autosaved_version"):
                doc.autosaved_version = job.get("version")
                if job.get("index") == getattr(self, "current_doc", -1):
                    self._autosaved_version = job.get("version")
        try:
            self._write_autosave_index()
        except Exception as exc:
            omp_support.log_error("Autosave index", exc)
        if wrote and hasattr(self, "status_label"):
            count = len(self._autosave_entries())
            self.status_label.setText(f"Auto-saved {count} tab(s) for recovery.")
            self._update_title()

    def _drop_autosave(self, index):
        """Forget the recovery copy of one tab, after a real save."""
        try:
            path = self._tab_autosave_path(index)
            if os.path.exists(path):
                os.remove(path)
            self._write_autosave_index()
        except Exception:
            pass

    def _clear_autosave(self):
        paths = [self.autosave_path, self.autosave_meta_path]
        root, ext = os.path.splitext(self.autosave_path)
        paths += glob.glob(root + ".tab*" + (ext or ".omp"))
        for path in paths:
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

    # ---------- resume workspace ----------
    def _workspace_auto_ok(self):
        """Automatic save and restore run only in the real app, not in tests."""
        if os.environ.get("OMP_WORKSPACE_TEST"):
            return True
        app = QApplication.instance()
        return app is None or app.platformName().lower() != "offscreen"

    def _read_workspace_index(self):
        try:
            with open(self.workspace_index_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_workspace_index(self, data):
        try:
            folder = os.path.dirname(self.workspace_index_path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            omp_support.atomic_write_text(
                self.workspace_index_path, json.dumps(data))
            return True
        except Exception as exc:
            omp_support.log_error("Write workspace index", exc)
            return False

    def _workspace_resume_enabled(self):
        data = self._read_workspace_index()
        return bool(data.get("resume", True))

    def _workspace_entries(self):
        """The saved workspace entries whose snapshot files are still there."""
        data = self._read_workspace_index()
        entries = []
        for entry in data.get("entries") or []:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("file") or "")
            if path and os.path.isfile(path):
                entries.append(dict(entry))
        return entries

    def _clear_workspace(self):
        try:
            if os.path.exists(self.workspace_index_path):
                os.remove(self.workspace_index_path)
        except Exception:
            pass
        for path in glob.glob(os.path.join(self.workspace_dir, "tab*")):
            try:
                os.remove(path)
            except Exception:
                pass

    def _save_workspace(self):
        """Keep a snapshot of every open tab, so the next start can open them."""
        if not self.docs:
            return False
        try:
            self.docs[self.current_doc] = self._capture_doc()
            os.makedirs(self.workspace_dir, exist_ok=True)
            for old in glob.glob(os.path.join(self.workspace_dir, "tab*")):
                try:
                    os.remove(old)
                except Exception:
                    pass
            jobs = self._autosave_jobs(ignore_cached=True)
            entries = []
            for job in jobs:
                index = int(job.get("index", 0))
                job = dict(job)
                job["path"] = os.path.join(self.workspace_dir,
                                           "tab%d.omp" % index)
                if not self._write_autosave_jobs([job]):
                    continue
                doc = job.get("doc")
                kind = str(job.get("kind") or
                           getattr(doc, "kind", "image"))
                entries.append({
                    "index": index,
                    "name": getattr(doc, "doc_name", "Untitled") or "Untitled",
                    "file": job["path"], "kind": kind,
                    "active": index == self.current_doc})
            entries.sort(key=lambda item: item.get("index", 0))
            data = {"version": 1,
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "resume": bool(getattr(self, "resume_workspace", True)),
                    "active": int(self.current_doc),
                    "entries": entries}
            self._write_workspace_index(data)
            return bool(entries)
        except Exception as exc:
            omp_support.log_error("Save workspace", exc)
            return False

    def _current_tab_is_blank(self):
        """True when the shown tab is the empty starting canvas."""
        if not self.docs:
            return True
        try:
            self.docs[self.current_doc] = self._capture_doc()
        except Exception:
            pass
        doc = self.docs[self.current_doc]
        if getattr(doc, "kind", "image") != "image" or self._dirty:
            return False
        name = str(getattr(doc, "doc_name", "") or "")
        if not name.startswith("Untitled"):
            return False
        engine = getattr(doc, "engine", None)
        return engine is not None and len(getattr(engine, "layers", []) or []) <= 1

    def _restore_workspace(self, quiet=True):
        """Open the tabs of the last workspace again."""
        entries = self._workspace_entries()
        if not entries:
            if not quiet:
                QMessageBox.information(
                    self, "Resume Workspace",
                    "There is no saved workspace yet. Close the app with your "
                    "tabs open and it keeps them for the next start.")
            return False
        reused = False
        active_index = -1
        restored = 0
        for entry in entries:
            path = str(entry.get("file") or "")
            if not os.path.isfile(path):
                continue
            if not reused and self._current_tab_is_blank():
                reused = True
            else:
                self.add_tab()
            kind = self._recovery_kind(entry, path)
            name = entry.get("name") or "Untitled"
            try:
                self._recover_one_tab(entry, path, kind, name)
            except Exception as exc:
                omp_support.log_error("Restore workspace tab", exc)
                continue
            restored += 1
            self.docs[self.current_doc] = self._capture_doc()
            self.docs[self.current_doc].dirty = False
            self._dirty = False
            if entry.get("active"):
                active_index = self.current_doc
        if 0 <= active_index < len(self.docs):
            self.tab_bar.setCurrentIndex(active_index)
        self._sync_tab_name()
        self._update_title()
        if restored:
            self.status_label.setText(
                "Workspace restored: %d tab(s)." % restored)
        return bool(restored)

    def _startup_restore(self):
        """At start: reopen the last workspace, or offer a recovery copy."""
        if (self._workspace_auto_ok() and self._workspace_resume_enabled()
                and self._workspace_entries()):
            if self._restore_workspace(quiet=True):
                return
        self._check_recovery()

    def _set_resume_tabs(self, checked=False):
        """Keep the choice to open the last tabs at start."""
        self.resume_workspace = bool(checked)
        data = self._read_workspace_index()
        data["resume"] = self.resume_workspace
        if data.get("entries"):
            self._write_workspace_index(data)
        self.status_label.setText(
            "The last set of tabs opens at start." if self.resume_workspace
            else "The app starts with one new tab.")

    def resume_last_workspace(self):
        """Open the tabs that were open when the app last closed."""
        return self._restore_workspace(quiet=False)

    def _check_recovery(self):
        """Offer the recovery copies of the last session."""
        entries = []
        when = "an earlier session"
        try:
            with open(self.autosave_meta_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            when = data.get("time", when)
            entries = [e for e in data.get("entries", [])
                       if isinstance(e, dict) and os.path.exists(e.get("file", ""))]
        except Exception:
            entries = []
        if not entries and os.path.exists(self.autosave_path):
            entries = [{"name": "Auto-saved document", "file": self.autosave_path}]
        if not entries:
            return
        if len(entries) == 1:
            head = f"Found 1 auto-saved project from {when}."
        else:
            head = f"Found {len(entries)} auto-saved projects from {when}."
        names = "\n".join("• " + str(e.get("name") or "Untitled")
                          for e in entries[:6])
        ans = QMessageBox.question(
            self, "Recover Projects",
            f"{head}\n\n{names}\n\nDo you want to open them in tabs?")
        if ans == QMessageBox.StandardButton.Yes:
            self._recover_tabs(entries)
        self._clear_autosave()

    def _recovery_kind(self, entry, path):
        """The editor type for a recovery file, from the index or the file."""
        kind = str(entry.get("kind") or "").strip().lower()
        if kind in ("image", "3d", "audio", "video"):
            return kind
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and ("clips" in data or "audio_clips" in data
                                          or "captions" in data or "music" in data):
                return "video"
        except Exception:
            pass
        try:
            with np.load(path, allow_pickle=False) as data:
                if "__audio_meta__" in data.files:
                    return "audio"
        except Exception:
            pass
        return "image"

    def _recover_one_tab(self, entry, path, kind, name):
        """Put one recovery file into the current tab in its own editor."""
        if kind in ("image", "3d"):
            self._load_project_file(path, quiet=True, doc_name=name)
            if kind == "3d" and getattr(self, "_doc_kind", "image") != "3d":
                doc = self._blank_doc(640, 480)
                doc.kind = "3d"
                doc.scene = Scene3D()
                doc.doc_name = name
                self.docs[self.current_doc] = doc
                self._apply_doc(doc)
        elif kind == "video":
            project = VideoProject.load(path)
            if name:
                project.title = name
            doc = self._blank_doc(640, 480)
            doc.kind = "video"
            doc.video_project = project
            doc.doc_name = project.title or name
            self.docs[self.current_doc] = doc
            self._apply_doc(doc)
        elif kind == "audio":
            state = load_audio_recovery(path)
            doc = self._blank_doc(640, 480)
            doc.kind = "audio"
            doc.audio = state
            doc.doc_name = name or state.get("name") or "Audio"
            self.docs[self.current_doc] = doc
            self._apply_doc(doc)

    def _recover_tabs(self, entries):
        """Open each recovery copy in its own tab, in its own editor."""
        reused = False
        active_index = -1
        for entry in entries:
            path = entry.get("file", "")
            if not path or not os.path.exists(path):
                continue
            if not reused and not self._dirty:
                reused = True
            else:
                self.add_tab()
            kind = self._recovery_kind(entry, path)
            name = entry.get("name") or "Untitled"
            try:
                self._recover_one_tab(entry, path, kind, name)
            except Exception:
                self._load_project_file(path, quiet=True, doc_name=name)
            self.docs[self.current_doc] = self._capture_doc()
            self.docs[self.current_doc].dirty = False
            self._dirty = False
            if entry.get("active"):
                active_index = self.current_doc
        if 0 <= active_index < self.tab_bar.count():
            self.tab_bar.setCurrentIndex(active_index)
        self._sync_tab_name()
        self._update_title()
        self.status_label.setText(f"Recovered {self.tab_bar.count()} tab(s).")

    # ---------- recent files ----------
    def _load_recent(self):
        try:
            with open(self.recent_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                return [str(p) for p in data if isinstance(p, str)][:8]
        except Exception:
            pass
        return []

    def _save_recent(self):
        try:
            omp_support.atomic_write_text(
                self.recent_path, json.dumps(self.recent_files[:8]))
        except Exception as exc:
            omp_support.log_error("Save recent files", exc)

    def _add_recent(self, path):
        path = os.path.abspath(path)
        self.recent_files = [path] + [p for p in self.recent_files if p != path]
        self.recent_files = self.recent_files[:8]
        self._save_recent()
        self._refresh_recent_menu()

    def _refresh_recent_menu(self):
        menu = getattr(self, "m_recent", None)
        if menu is None:
            return
        menu.clear()
        live = [p for p in self.recent_files if os.path.exists(p)]
        if live != self.recent_files:
            self.recent_files = live
        if not self.recent_files:
            empty = menu.addAction("No recent files")
            empty.setEnabled(False)
            return
        for path in self.recent_files:
            act = menu.addAction(os.path.basename(path))
            act.setToolTip(path)
            act.triggered.connect(lambda checked=False, p=path: self._open_recent(p))
        menu.addSeparator()
        menu.addAction("Clear Recent").triggered.connect(self._clear_recent)

    def _clear_recent(self):
        self.recent_files = []
        self._save_recent()
        self._refresh_recent_menu()
        self.status_label.setText("Recent file list cleared.")

    def _open_recent(self, path):
        if not os.path.exists(path):
            QMessageBox.warning(self, "Open Recent", f"File not found:\n{path}")
            self._refresh_recent_menu()
            return
        self.open_path(path)

    def open_path(self, path):
        """Open an image, a PSD or a project by path."""
        if not path or not os.path.isfile(path):
            return False
        if path.lower().endswith(".omp"):
            self._load_project_file(path)
            return True
        if path.lower().endswith((".stl", ".obj")):
            return self.open_3d_object(path)
        try:
            self.engine.load_base_image(path)
            self.engine.params = dict(DEFAULT_PARAMS)
            self._doc_name = os.path.basename(path)
            self.history = []
            self.redo_stack = []
            self.canvas._clear_path()
            self._push_history()
            self._sync_controls()
            self.refresh_layer_list()
            self.after_selection_change()
            self.update_preview()
            self.canvas.fit_to_window()
            self._add_recent(path)
            layers = len(self.engine.layers)
            self.status_label.setText(
                f"Opened {os.path.basename(path)} with {layers} layer(s).")
            return True
        except Exception as e:
            QMessageBox.critical(self, "Load Error", f"Could not open file:\n{e}")
            return False

    def pen_delete_point(self):
        """Delete the selected pen point, or the last one when none is selected."""
        c = self.canvas
        idx = c.pen_selected
        if idx is None and c.pen_nodes:
            idx = len(c.pen_nodes) - 1
        if idx is None:
            self.status_label.setText("Pen: no point to delete. Draw a path first.")
            return
        c.pen_delete_node(idx)

    # ---------- workstation: tool layout ----------
    def _load_tool_layout(self):
        """Read the saved tool order and the hidden tools."""
        keys = [t[2] for t in DEFAULT_TOOLS]
        order = None
        hidden = []
        place = "left"
        auto_update = True
        performance = DEFAULT_PERFORMANCE
        gpu_colour = True
        gpu_video = True
        gpu_render = "auto"
        video_encoder = "auto"
        audio_output = ""
        hardware = {}
        try:
            with open(self.tools_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            order = data.get("order")
            hidden = data.get("hidden") or []
            place = data.get("place") or "left"
            auto_update = bool(data.get("auto_update", True))
            performance = str(data.get("performance") or DEFAULT_PERFORMANCE)
            gpu_colour = bool(data.get("gpu_colour", True))
            gpu_video = bool(data.get("gpu_video", True))
            gpu_render = str(data.get("gpu_render") or "auto")
            video_encoder = str(data.get("video_encoder") or "auto")
            audio_output = str(data.get("audio_output") or "")
            hardware = data.get("hardware") or {}
        except Exception:
            pass
        if not isinstance(order, list):
            order = list(keys)
        order = [k for k in order if k in keys]
        order += [k for k in keys if k not in order]
        self.tool_order = order
        self.audio_output_id = audio_output
        try:
            create_audio.remember_audio_output(audio_output)
        except Exception:
            pass
        self.tool_hidden = {k for k in hidden if k in keys}
        self.tool_place = place if place in ("left", "right", "bottom", "float") else "left"
        self.auto_update = auto_update
        self.performance = (performance if performance in PERFORMANCE_LABELS
                            else DEFAULT_PERFORMANCE)
        GPU_RENDER_MODE["mode"] = (gpu_render if gpu_render in ("auto", "gpu", "cpu")
                                  else "auto")
        GPU_COLOUR_ON["on"] = bool(gpu_colour) and GPU_RENDER_MODE["mode"] != "cpu"
        VIDEO_ENCODER_CHOICE["name"] = (video_encoder if video_encoder in ("auto", "cpu")
                                         or encoder_label(video_encoder) else "auto")
        # The encoder choice is the one answer. An older settings file kept a
        # separate on/off switch, so ignore it here.
        VIDEO_GPU_ON["on"] = VIDEO_ENCODER_CHOICE["name"] != "cpu"
        if isinstance(hardware, dict) and hardware.get("tested"):
            HARDWARE_RESULTS.update(
                tested=True,
                encoders={str(name): bool(works) for name, works
                          in (hardware.get("encoders") or {}).items()},
                ffmpeg=str(hardware.get("ffmpeg") or ""))
            VIDEO_GPU_INFO["checked"] = False

    def _save_tool_layout(self):
        try:
            omp_support.atomic_json_dump(
                self.tools_path,
                {"order": list(self.tool_order),
                 "hidden": sorted(self.tool_hidden),
                 "place": getattr(self, "tool_place", "left"),
                 "auto_update": bool(getattr(self, "auto_update", True)),
                 "performance": getattr(self, "performance",
                                       DEFAULT_PERFORMANCE),
                 "gpu_colour": bool(GPU_COLOUR_ON["on"]),
                 "gpu_render": str(GPU_RENDER_MODE.get("mode", "auto")),
                 "gpu_video": bool(VIDEO_GPU_ON["on"]),
                 "video_encoder": str(VIDEO_ENCODER_CHOICE.get("name", "auto")),
                 "hardware": {
                     "tested": bool(HARDWARE_RESULTS.get("tested")),
                     "ffmpeg": str(HARDWARE_RESULTS.get("ffmpeg") or ""),
                     "encoders": dict(HARDWARE_RESULTS.get("encoders") or {})},
                 "audio_output": str(getattr(self, "audio_output_id", ""))},
                indent=1)
        except Exception as exc:
            omp_support.log_error("Save tool layout", exc)

    def _remember_audio_output(self, device_id):
        """Save the speakers or headphones picked for preview sound."""
        self.audio_output_id = str(device_id or "")
        try:
            create_audio.remember_audio_output(self.audio_output_id)
        except Exception:
            pass
        self._save_tool_layout()

    def _set_auto_update(self, checked):
        """Turn the update check at start on or off, and keep the choice."""
        self.auto_update = bool(checked)
        self._save_tool_layout()
        if self.auto_update:
            self.status_label.setText(
                "The app checks for an update each time it opens.")
        else:
            self.status_label.setText(
                "The app no longer checks for an update by itself. "
                "Use Help > Check for Updates.")

    def _fit_to_screen(self):
        """Keep the window inside the screen, for small laptops."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(self.width(), max(760, area.width() - 40))
        height = min(self.height(), max(520, area.height() - 60))
        self.resize(width, height)
        self.move(area.x() + max(0, (area.width() - width) // 2),
                  area.y() + max(0, (area.height() - height) // 2))

    def _tool_available_width(self):
        scroll = getattr(self, "tool_scroll", None)
        if scroll is None:
            return 0
        return max(0, int(scroll.viewport().width()))

    def _apply_tool_layout(self):
        """Put the tool buttons in the saved order.

        Short names go two in a row when the panel is wide enough;
        a long name keeps the full width so its text is not cut.
        """
        layout = getattr(self, "tool_buttons_layout", None)
        if layout is None:
            return
        for key, btn in self.tool_buttons.items():
            layout.removeWidget(btn)
            btn.setVisible(key not in self.tool_hidden)
        available = self._tool_available_width()
        self._tool_last_width = available
        spacing = layout.spacing() if layout.spacing() >= 0 else 3
        side = getattr(self, "tool_place", "left") in ("left", "right")
        if side:
            cols = 2 if available >= 120 else 1
        else:
            cols = max(1, int(getattr(self, "tool_cols", 1)))
        half = (available - spacing) / 2.0
        if available < 120:
            half = 0.0
        half -= 2
        visible = [self.tool_buttons[key] for key in self.tool_order
                   if key in self.tool_buttons and key not in self.tool_hidden]
        if cols < 2 or half <= 0:
            for row, btn in enumerate(visible):
                layout.addWidget(btn, row, 0, 1, cols)
            return
        if cols != 2:
            # Bottom panel: a plain grid of equal cells.
            for index, btn in enumerate(visible):
                layout.addWidget(btn, index // cols, index % cols)
            return
        # Freeform Pen has a long name: give it its own row at the bottom,
        # so the panel can be narrower.
        bottom = self.tool_buttons.get("freeform_pen")
        if bottom is not None and "freeform_pen" in self.tool_hidden:
            bottom = None
        if bottom is not None:
            visible = [btn for btn in visible if btn is not bottom]
        # A row holds two short names, or one long name at full width.
        row = 0
        i = 0
        while i < len(visible):
            first = visible[i]
            second = visible[i + 1] if i + 1 < len(visible) else None
            if (second is not None and first.sizeHint().width() <= half
                    and second.sizeHint().width() <= half):
                layout.addWidget(first, row, 0)
                layout.addWidget(second, row, 1)
                i += 2
            else:
                layout.addWidget(first, row, 0, 1, cols)
                i += 1
            row += 1
        if bottom is not None:
            layout.addWidget(bottom, row, 0, 1, cols)

    def _maybe_relayout_tools(self):
        """Re-check the tool grid when the tool panel changes width."""
        if abs(self._tool_available_width() - self._tool_last_width) < 2:
            return
        self._apply_tool_layout()

    def eventFilter(self, obj, event):
        thumbs = getattr(self, "thumb_buttons", None)
        if thumbs and obj in thumbs:
            handled = self._strip_event(obj, event)
            if handled is not None:
                return handled
        if (event.type() == QEvent.Type.KeyPress and self.strip_move_mode
                and event.key() == Qt.Key.Key_Escape):
            self._strip_exit_move()
            return True
        scroll = getattr(self, "tool_scroll", None)
        if (event.type() == QEvent.Type.Resize and scroll is not None
                and obj is scroll.viewport()):
            self._maybe_relayout_tools()
        return super().eventFilter(obj, event)

    def _sync_place_actions(self):
        actions = getattr(self, "place_actions", None)
        if not actions:
            return
        act = actions.get(getattr(self, "tool_place", "left"))
        if act is not None:
            act.setChecked(True)

    def _apply_tool_placement(self, place, save=True):
        """Put the tool panel on the left, right or bottom, or float it."""
        if place not in ("left", "right", "bottom", "float"):
            place = "left"
        self.tool_place = place
        self.tool_cols = 6 if place == "bottom" else 1
        dock = getattr(self, "tool_dock_widget", None)
        if dock is not None:
            self._apply_tool_layout()
            dock.setMaximumHeight(340 if place == "bottom" else 16777215)
            if place == "float":
                dock.setFloating(True)
                dock.resize(270, 640)
            else:
                dock.setFloating(False)
                area = {"left": Qt.DockWidgetArea.LeftDockWidgetArea,
                        "right": Qt.DockWidgetArea.RightDockWidgetArea,
                        "bottom": Qt.DockWidgetArea.BottomDockWidgetArea}[place]
                self.addDockWidget(area, dock)
            dock.show()
            QTimer.singleShot(0, self._apply_tool_layout)
        self._sync_place_actions()
        if save:
            self._save_tool_layout()
        label = {"left": "left side", "right": "right side",
                 "bottom": "bottom", "float": "floating window"}[place]
        if hasattr(self, "status_label"):
            self.status_label.setText(f"Tool panel moved to the {label}.")

    def open_tool_layout(self):
        dlg = ToolOrderDialog(self)
        if not dlg.exec():
            return
        order, hidden = dlg.result_layout()
        self.tool_order = order
        self.tool_hidden = set(hidden)
        self._apply_tool_layout()
        self._save_tool_layout()
        self.status_label.setText("Tool layout saved.")

    def reset_tool_layout(self):
        self.tool_order = [t[2] for t in DEFAULT_TOOLS]
        self.tool_hidden = set()
        self._apply_tool_placement("left", save=False)
        self._save_tool_layout()
        self.status_label.setText("Tool layout is back to the default order, on the left.")

    # ---------- workstation: sound and 3D controls ----------
    def _fill_audio_output_menu(self):
        """List the speakers and headphones in the Workstation menu."""
        menu = getattr(self, "_audio_output_menu", None)
        group = getattr(self, "_audio_output_group", None)
        if menu is None or group is None:
            return
        menu.clear()
        editor = getattr(self, "audio_editor", None)
        combo = getattr(editor, "combo_output", None)
        if combo is None:
            return
        actions = []
        for index in range(combo.count()):
            act = QAction(combo.itemText(index), menu)
            act.setCheckable(True)
            act.triggered.connect(
                lambda checked=False, i=index: self._set_audio_output(i))
            group.addAction(act)
            menu.addAction(act)
            actions.append(act)
        current = combo.currentIndex()
        if 0 <= current < len(actions):
            actions[current].setChecked(True)

    def _set_audio_output(self, index):
        """Send sound playback to one of the listed output devices."""
        editor = getattr(self, "audio_editor", None)
        combo = getattr(editor, "combo_output", None)
        if combo is not None and 0 <= int(index) < combo.count():
            combo.setCurrentIndex(int(index))

    def _show_audio_panel(self, which, shown):
        """Show or hide the sound tool panel or the effects panel."""
        editor = getattr(self, "audio_editor", None)
        if editor is None:
            return
        panel = getattr(editor, "tool_panel" if which == "tool"
                        else "effect_panel", None)
        if panel is not None:
            panel.setVisible(bool(shown))

    def _sync_workbench_actions(self):
        """Tick the workbench that the 3D tab uses now."""
        combo = getattr(getattr(self, "view3d", None), "workbench_combo", None)
        current = combo.currentText() if combo is not None else ""
        for name, act in getattr(self, "_workbench_menu_actions", {}).items():
            act.setChecked(name == current)

    def _set_workbench_from_menu(self, name):
        """Pick a workbench in the 3D tab from the Workstation menu."""
        combo = getattr(getattr(self, "view3d", None), "workbench_combo", None)
        if combo is None:
            return
        index = combo.findText(name)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _sync_cad_unit_actions(self):
        """Tick the CAD unit that the 3D tab shows now."""
        combo = getattr(getattr(self, "view3d", None), "cad_units_combo", None)
        current = combo.currentText() if combo is not None else ""
        for label, act in getattr(self, "_cad_units_actions", {}).items():
            act.setChecked(label == current)

    def _set_cad_units(self, label):
        """Pick the CAD unit of the 3D tab from the Workstation menu."""
        combo = getattr(getattr(self, "view3d", None), "cad_units_combo", None)
        if combo is None:
            return
        index = combo.findText(label)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _sync_cad_decimal_actions(self):
        """Tick the number of decimals that the 3D tab shows now."""
        combo = getattr(getattr(self, "view3d", None), "dimension_combo", None)
        current = combo.currentText() if combo is not None else ""
        for label, act in getattr(self, "_cad_decimal_actions", {}).items():
            act.setChecked(label == current)

    def _set_cad_decimals(self, label):
        """Pick the number of decimals of the 3D tab from the menu."""
        combo = getattr(getattr(self, "view3d", None), "dimension_combo", None)
        if combo is None:
            return
        index = combo.findText(label)
        if index >= 0:
            combo.setCurrentIndex(index)

    # ---------- video tab ----------
    def add_video_frames(self, paths=None):
        """Pick a video, then put it on the video timeline."""
        if isinstance(paths, bool):
            paths = None
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Add Video", "", VIDEO_FILE_FILTER)
        if not paths:
            return
        return self._video_call("add_videos", paths)

    def open_video_frames(self):
        """Open the video studio in a new tab. No file dialog is forced."""
        return self._open_video_editor()

    def _video_call(self, method, *args):
        """Run a video command, opening the video tab first when needed."""
        if getattr(self, "_doc_kind", "image") != "video":
            self._open_video_editor()
        return getattr(self.video_workspace, method)(*args)

    def open_timeline(self):
        """Open the keyframe timeline window."""
        if not self.engine.layers:
            QMessageBox.information(self, "Keyframe Timeline",
                                    "Open or make a picture first.")
            return
        dialog = getattr(self, "timeline_dialog", None)
        if dialog is None:
            self.timeline_dialog = TimelineDialog(self)
            dialog = self.timeline_dialog
        dialog.refresh_state()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def show_generated_animation(self, source, name="Timeline"):
        """Open frames that the timeline made in a new Animation tab."""
        self.add_tab()
        self._close_video()
        self.anim = source
        self.anim_export_type = "gif"
        self.frame_mode = "animation"
        self.frame_items = [("src", i) for i in range(max(1, source.count))]
        self.video_fps.setValue(min(60.0, max(1.0, source.fps)))
        self.video_slider.setRange(0, max(0, source.count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"{name}: {source.count} frames at {source.fps:.1f} fps in a new tab. "
            "Use the export button in the frame bar to save it.")
        self._sync_tab_name()

    def open_animation(self):
        """Open an animated picture or a video and edit it one frame at a time."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Animation", "",
            "Animations and videos (*.gif *.webp *.apng *.png *.mp4 *.mov *.avi "
            "*.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;Animated images (*.gif *.webp *.apng "
            "*.png);;Videos (*.mp4 *.mov *.avi *.mkv *.webm *.m4v *.mpg *.mpeg *.wmv);;"
            "All Files (*)")
        if not path:
            return
        try:
            if os.path.splitext(path)[1].lower() in VIDEO_EXTS:
                src = VideoSource(path)
            else:
                src = AnimationSource(path)
        except Exception as exc:
            QMessageBox.critical(self, "Animation", f"Could not open the animation:\n{exc}")
            return
        self._close_video()
        self.anim = src
        found_ext = os.path.splitext(path)[1].lower().lstrip(".")
        self.anim_export_type = found_ext if found_ext in ANIMATION_TYPE_LABELS else "gif"
        self.frame_mode = "animation"
        self.frame_items = [("src", i) for i in range(max(1, src.count))]
        self.video_fps.setValue(min(60.0, max(1.0, src.fps)))
        self.video_slider.setRange(0, max(0, src.count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"Animation mode: {os.path.basename(path)} — {src.count} frames. "
            "Edit the frame, then press Next. Export writes a new GIF.")

    def new_animation(self):
        """Start a new, empty animation."""
        cw, ch = self.engine.canvas_size or (1280, 800)
        dlg = NewAnimationDialog(cw, ch, self)
        if not dlg.exec():
            return
        width, height, count, fps, transparent, kind = dlg.result_values()
        self.add_tab()  # A new animation gets its own tab.
        self._close_video()
        self.anim = AnimationSource.blank(width, height, count, fps, transparent)
        self.anim_export_type = kind
        self.frame_mode = "animation"
        self.frame_items = [("src", i) for i in range(max(1, count))]
        self.video_fps.setValue(min(60.0, max(1.0, fps)))
        self.video_slider.setRange(0, max(0, count - 1))
        self.video_panel.setVisible(True)
        self._video_show_frame(0)
        self.status_label.setText(
            f"New animation: {width} x {height}, {count} frames at {fps:.1f} fps "
            f"(.{kind}). Paint on the frame, then press Next.")
        self._sync_tab_name()

    def close_video_frames(self):
        self._close_video()
        self.status_label.setText("Frame mode closed.")

    def _close_video(self):
        self.stop_play()
        if getattr(self, "strip_move_mode", False):
            self._strip_exit_move()
        if self.video is not None:
            self.video.close()
        if self.anim is not None:
            self.anim.close()
        self.video = None
        self.anim = None
        self.frame_mode = None
        self.frame_items = []
        self._thumb_cache = {}
        self._thumb_source = None
        self._video_frame_version = -1
        if getattr(self, "canvas", None) is not None:
            self.canvas.onion_pixmaps = []
        if hasattr(self, "video_panel"):
            self.video_panel.setVisible(False)

    def _frame_source(self):
        """The video or animation that the frame bar is working on."""
        return self.video if self.video is not None else self.anim

    def _update_onion(self):
        """Draw the frames around this one, faint, over this picture."""
        canvas = getattr(self, "canvas", None)
        if canvas is None:
            return
        canvas.onion_pixmaps = []
        combo = getattr(self, "onion_combo", None)
        mode = combo.currentData() if combo is not None else "off"
        if (mode in (None, "off") or self._frame_source() is None
                or not self.frame_items):
            canvas.update()
            return
        here = self._frame_rgb_at(self.video_index)
        steps = (-1,) if mode == "before" else (-1, 1)
        tinted = mode == "tint"
        parts = []
        for step in steps:
            other = self.video_index + step
            if not 0 <= other < self._frame_count():
                continue
            ghost = self._frame_rgb_at(other)
            if ghost is None:
                continue
            if here is not None and here.shape == ghost.shape:
                # Keep the neighbour only where it differs from this frame.
                diff = np.abs(ghost.astype(np.int16) - here.astype(np.int16)).max(axis=2)
                mask = np.clip((diff.astype(np.float32) - 8.0) / 24.0, 0.0, 1.0)
            else:
                mask = np.ones(ghost.shape[:2], np.float32)
            tint = None
            if tinted:
                # Red for the frame before, green for the frame after.
                tint = (232, 64, 64) if step < 0 else (64, 208, 112)
            parts.append((ghost.astype(np.float32), mask, tint))
        if not parts:
            canvas.update()
            return
        h, w = parts[0][0].shape[:2]
        colour = parts[0][0].copy()
        if parts[0][2] is not None:
            colour[:] = parts[0][2]
        alpha = parts[0][1].copy()
        if len(parts) > 1:
            # Take the stronger mark of the two neighbours, not both at once.
            stronger = parts[1][1] > alpha
            nxt = parts[1][0] if parts[1][2] is None else np.full_like(parts[1][0], parts[1][2])
            colour[stronger] = nxt[stronger]
            alpha = np.maximum(alpha, parts[1][1])
        rgba = np.empty((h, w, 4), np.uint8)
        rgba[:, :, :3] = np.clip(colour, 0, 255).astype(np.uint8)
        rgba[:, :, 3] = (alpha * 255.0).astype(np.uint8)
        qimg = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
        canvas.onion_pixmaps.append((QPixmap.fromImage(qimg), 0.4))
        canvas.update()

    def _frame_count(self):
        return len(self.frame_items)

    def _frame_rgba_at(self, index):
        """RGBA picture of a frame slot. Slots hold a file frame or a new picture."""
        if index < 0 or index >= len(self.frame_items):
            return None
        kind, value = self.frame_items[index]
        if kind == "img":
            rgba = np.ones(value.shape[:2] + (4,), np.float32)
            rgba[:, :, :3] = value.astype(np.float32) / 255.0
            return rgba
        src = self._frame_source()
        if src is None:
            return None
        return src.frame_rgba(int(value))

    def _frame_rgb_at(self, index):
        """uint8 RGB picture of a frame slot."""
        if index < 0 or index >= len(self.frame_items):
            return None
        kind, value = self.frame_items[index]
        if kind == "img":
            return value
        rgba = self._frame_rgba_at(index)
        if rgba is None:
            return None
        return np.clip(rgba[:, :, :3] * 255.0, 0, 255).astype(np.uint8)

    def _video_show_frame(self, index):
        """Put one frame on the canvas as its own picture."""
        src = self._frame_source()
        if src is None or not self.frame_items:
            return
        last = max(0, self._frame_count() - 1)
        index = max(0, min(last, int(index)))
        rgba = self._frame_rgba_at(index)
        if rgba is None:
            self.status_label.setText("Could not read that frame.")
            return
        self.video_index = index
        h, w = rgba.shape[:2]
        self.engine.canvas_size = (w, h)
        self.engine.layers = [Layer(f"Frame {index + 1}", rgba)]
        self.engine.active_layer_idx = 0
        self.engine.selection = None
        self.history = []
        self.redo_stack = []
        self._doc_name = f"{os.path.basename(getattr(src, 'path', '') or 'Animation')} frame {index + 1}"
        self._video_frame_version = getattr(self.engine, "version", 0)
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview(0)
        self.canvas.fit_to_window()
        self._video_slider_guard = True
        self.video_slider.setValue(index)
        self._video_slider_guard = False
        self.video_label.setText(f"Frame {index + 1} / {self._frame_count()}")
        self.video_panel.setVisible(True)
        self._update_filmstrip()
        self._update_onion()

    def video_step(self, step):
        """Move to another frame. The edit stays with the frame you leave."""
        if self._frame_source() is None:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(self.video_index + int(step))

    def toggle_play(self):
        """Play the frames at the frame rate, or stop the playback."""
        if self._frame_source() is None or not self.frame_items:
            return
        if self.play_timer.isActive():
            self.stop_play()
            return
        fps = float(self.video_fps.value()) or 12.0
        fps = max(1.0, min(60.0, fps))
        self._video_keep()
        self.play_timer.start(max(16, int(round(1000.0 / fps))))
        self.btn_video_play.setText("Stop")
        self.btn_video_play.setToolTip("Stop the playback")
        self.status_label.setText(f"Playing {self._frame_count()} frames at {fps:.2f} fps.")

    def stop_play(self):
        timer = getattr(self, "play_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if getattr(self, "btn_video_play", None) is not None:
            self.btn_video_play.setText("Play")
            self.btn_video_play.setToolTip("Play the frames at this frame rate")

    def _play_next(self):
        """Show the next frame while playing."""
        if self._frame_source() is None or not self.frame_items:
            self.stop_play()
            return
        nxt = self.video_index + 1
        if nxt >= self._frame_count():
            nxt = 0
        self._video_keep()
        self._video_show_frame(nxt)

    def _video_seek(self, value):
        if self._frame_source() is None or self._video_slider_guard:
            return
        if int(value) == self.video_index:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(int(value))

    def _frame_thumb(self, index):
        """Small picture of one frame, kept for the film strip."""
        if self._frame_source() is None or index < 0 or index >= self._frame_count():
            return None
        cached = self._thumb_cache.get(index)
        if cached is not None:
            return cached
        arr = self._frame_rgb_at(index)
        if arr is None:
            return None
        pix = self._numpy_to_pixmap(np.ascontiguousarray(arr))
        pix = pix.scaled(80, 54, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
        self._thumb_cache[index] = pix
        return pix

    def _update_filmstrip(self):
        """Show the frames around the current one, current frame in the middle."""
        src = self._frame_source()
        if src is None or not getattr(self, "thumb_buttons", None):
            return
        if self._thumb_source is not src or self._thumb_count != self._frame_count():
            self._thumb_cache = {}
            self._thumb_source = src
            self._thumb_count = self._frame_count()
        centre = len(self.thumb_buttons) // 2
        for slot, thumb in enumerate(self.thumb_buttons):
            index = self.video_index - centre + slot
            inside = 0 <= index < self._frame_count()
            pix = self._frame_thumb(index) if inside else None
            thumb.setProperty("base_pix", pix if pix is not None else QPixmap())
            if not self.strip_move_mode:
                thumb.setIcon(QIcon(pix) if pix is not None else QIcon())
            thumb.setEnabled(inside)
            thumb.setChecked(index == self.video_index)
            thumb.setToolTip(f"Frame {index + 1}" if inside else "")
        self._strip_refresh_selection()

    def _filmstrip_pick(self, slot):
        """Jump to the frame shown in that film strip slot."""
        src = self._frame_source()
        if src is None:
            return
        centre = len(self.thumb_buttons) // 2
        target = self.video_index - centre + slot
        if target < 0 or target >= self._frame_count() or target == self.video_index:
            return
        self.stop_play()
        self._video_keep()
        self._video_show_frame(target)

    def _slot_to_frame(self, slot):
        """Frame shown in a strip slot, or None if the slot is empty."""
        if slot is None or slot < 0 or not self.thumb_buttons:
            return None
        centre = len(self.thumb_buttons) // 2
        index = self.video_index - centre + slot
        if 0 <= index < self._frame_count():
            return index
        return None

    def _strip_slot_at_global(self, here):
        """Strip slot that covers one screen point, or -1."""
        for slot, thumb in enumerate(getattr(self, "thumb_buttons", [])):
            if thumb.isVisible() and thumb.rect().contains(thumb.mapFromGlobal(here)):
                return slot
        return -1

    def _strip_event(self, thumb, event):
        """Press, hold and drag on a film strip frame. None means: let it pass."""
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            slot = self.thumb_buttons.index(thumb)
            index = self._slot_to_frame(slot)
            if index is None:
                return None
            self._strip_slot = slot
            self._strip_anchor = index
            self._strip_press_global = event.globalPosition().toPoint()
            self.strip_drag = False
            self._strip_from_selected = (self.strip_move_mode
                                         and index in self.strip_sel)
            if not self.strip_move_mode:
                self.hold_timer.start()
            return True if self.strip_move_mode else None
        if kind == QEvent.Type.MouseMove and self._strip_press_global is not None:
            if not self.strip_move_mode:
                self.hold_timer.stop()
                return None
            here = event.globalPosition().toPoint()
            if (here - self._strip_press_global).manhattanLength() >= 10:
                self.strip_drag = True
            if self.strip_drag and not self._strip_from_selected:
                target = self._slot_to_frame(self._strip_slot_at_global(here))
                if target is not None and self._strip_anchor is not None:
                    low, high = sorted((self._strip_anchor, target))
                    self.strip_sel = set(range(low, high + 1))
                    self._strip_refresh_selection()
            elif self.strip_drag:
                # The chosen frames follow the mouse until they are dropped.
                self._strip_carry(here)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.hold_timer.stop()
            pressed = self._strip_slot
            dragged = self.strip_drag
            just_held = getattr(self, "_strip_just_held", False)
            self._strip_just_held = False
            self._strip_press_global = None
            self.strip_drag = False
            if not self.strip_move_mode:
                return None
            slot = self._strip_slot_at_global(event.globalPosition().toPoint())
            self._strip_drop_carry()
            if dragged and self._strip_from_selected and slot >= 0:
                self._strip_reorder(self._slot_to_frame(slot))
            elif not dragged and not just_held:
                index = self._slot_to_frame(pressed)
                if index is not None:
                    if index in self.strip_sel:
                        self.strip_sel.discard(index)
                    else:
                        self.strip_sel.add(index)
                    self._strip_refresh_selection()
                    if not self.strip_sel:
                        self._strip_exit_move()
            return True
        return None

    def _strip_enter_move(self):
        """After a long press: moving mode with a small shake."""
        self.hold_timer.stop()
        if self._frame_source() is None or not self.frame_items:
            return
        self.stop_play()
        self.strip_move_mode = True
        self._strip_just_held = True
        index = self._slot_to_frame(self._strip_slot)
        if index is not None:
            self.strip_sel = {index}
        self._strip_anchor = index
        self._strip_refresh_selection()
        self.shake_timer.start()
        # Escape leaves moving mode while it is on.
        self._esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc_shortcut.activated.connect(self._strip_exit_move)
        self.status_label.setText(
            "Move mode: drag a chosen frame to move it, drag over other frames to pick more, "
            "Esc to stop.")

    def _strip_exit_move(self):
        self.hold_timer.stop()
        self.shake_timer.stop()
        self._strip_drop_carry()
        shortcut = getattr(self, "_esc_shortcut", None)
        if shortcut is not None:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
            self._esc_shortcut = None
        self.strip_move_mode = False
        self.strip_sel = set()
        self.strip_drag = False
        self._strip_press_global = None
        self._strip_refresh_selection()
        self._update_filmstrip()

    def _shake_tick(self):
        """Nudge the frame pictures a little, so moving mode is easy to see."""
        if not self.strip_move_mode:
            self.shake_timer.stop()
            return
        self._shake_phase = 1 - self._shake_phase
        turn = QTransform().rotate(1.5 if self._shake_phase else -1.5)
        for thumb in self.thumb_buttons:
            base = thumb.property("base_pix")
            if isinstance(base, QPixmap) and not base.isNull():
                thumb.setIcon(QIcon(base.transformed(
                    turn, Qt.TransformationMode.SmoothTransformation)))
            else:
                thumb.setIcon(QIcon())

    def _strip_carry_pixmap(self, index):
        """Picture of the frames being carried, with a count for groups."""
        base = self._frame_thumb(index)
        canvas = QPixmap(92, 68)
        canvas.fill(QColor(24, 24, 27, 230))
        painter = QPainter(canvas)
        painter.setPen(QPen(QColor("#f59e0b"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(1, 1, 89, 65)
        if base is not None:
            small = base.scaled(82, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((92 - small.width()) // 2, (68 - small.height()) // 2, small)
        count = len(self.strip_sel)
        if count > 1:
            painter.setBrush(QColor("#2563eb"))
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawEllipse(66, 42, 22, 20)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(QRect(66, 42, 22, 20), Qt.AlignmentFlag.AlignCenter, str(count))
        painter.end()
        return canvas

    def _strip_carry(self, global_pos):
        """Move the floating picture of the chosen frames to the mouse."""
        index = self._strip_anchor
        if index is None or index >= self._frame_count():
            index = min(self.strip_sel) if self.strip_sel else None
        if index is None:
            return
        if self.drag_ghost is None:
            self.drag_ghost = QLabel(self)
            self.drag_ghost.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.drag_ghost.setFixedSize(92, 68)
        self.drag_ghost.setPixmap(self._strip_carry_pixmap(index))
        spot = self.mapFromGlobal(global_pos)
        self.drag_ghost.move(spot.x() - 46, spot.y() - 40)
        self.drag_ghost.show()
        self.drag_ghost.raise_()
        self._strip_drop_marker(self._strip_slot_at_global(global_pos))

    def _strip_drop_marker(self, slot):
        """Mark the slot where the frames will land."""
        if slot == getattr(self, "_drop_slot", -1):
            return
        self._drop_slot = slot
        self._strip_refresh_selection()
        if 0 <= slot < len(self.thumb_buttons):
            self.thumb_buttons[slot].setStyleSheet(
                "QPushButton { border: 2px dashed #2563eb; background: #1e3a8a; }")

    def _strip_drop_carry(self):
        """Put the carried picture away after the drop."""
        if self.drag_ghost is not None:
            self.drag_ghost.hide()
            self.drag_ghost.deleteLater()
            self.drag_ghost = None
        self._drop_slot = -1
        self._strip_refresh_selection()

    def _strip_refresh_selection(self):
        centre = len(getattr(self, "thumb_buttons", [])) // 2
        for slot, thumb in enumerate(getattr(self, "thumb_buttons", [])):
            index = self.video_index - centre + slot
            chosen = self.strip_move_mode and index in self.strip_sel
            thumb.setStyleSheet("QPushButton { border: 2px solid #f59e0b; }" if chosen else "")

    def _strip_reorder(self, target):
        """Put the chosen frames where the cursor is."""
        sel = sorted(i for i in self.strip_sel if 0 <= i < self._frame_count())
        if not sel or target is None:
            return
        if len(sel) == 1 and sel[0] == target:
            return
        self.stop_play()
        self._video_keep()
        moving = [self.frame_items[i] for i in sel]
        chosen = set(sel)
        rest = [item for i, item in enumerate(self.frame_items) if i not in chosen]
        at = target - sum(1 for i in sel if i < target)
        at = max(0, min(at, len(rest)))
        first = at
        for item in moving:
            rest.insert(at, item)
            at += 1
        self.frame_items = rest
        self._thumb_cache = {}
        self._thumb_count = -1
        self.video_slider.setRange(0, max(0, self._frame_count() - 1))
        self._video_show_frame(first)
        self.strip_sel = set(range(first, first + len(moving)))
        self._strip_refresh_selection()
        self.status_label.setText(
            f"Moved {len(moving)} frame(s) to position {first + 1} of {self._frame_count()}.")

    def _filmstrip_menu(self, slot, pos):
        """Right-click menu for one frame in the film strip."""
        if self._frame_source() is None:
            return
        centre = len(self.thumb_buttons) // 2
        index = self.video_index - centre + slot
        if index < 0 or index >= self._frame_count():
            return
        menu = self._frame_menu(index)
        menu.exec(self.thumb_buttons[slot].mapToGlobal(pos))
        menu.deleteLater()

    def _frame_menu(self, index):
        """The actions offered for one frame."""
        menu = QMenu(self)
        edit = menu.addAction("Edit This Frame")
        edit.triggered.connect(lambda: self._filmstrip_edit(index))
        copy = menu.addAction("Copy This Frame After It")
        copy.triggered.connect(lambda: self._frame_duplicate(index))
        blank = menu.addAction("Insert Blank Frame After")
        blank.triggered.connect(lambda: self._frame_insert_after(index))
        remove = menu.addAction("Delete This Frame")
        remove.triggered.connect(lambda: self._frame_delete(index))
        menu.addSeparator()
        info = menu.addAction("Frame Info...")
        info.triggered.connect(lambda: self._show_frame_info(index))
        return menu

    def _filmstrip_edit(self, index):
        """Put that frame on the canvas so it can be changed."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        self.stop_play()
        if index != self.video_index:
            self._video_keep()
            self._video_show_frame(index)
        self.status_label.setText(
            f"Editing frame {index + 1} of {self._frame_count()}.")

    def _frame_picture(self, index):
        """uint8 RGB picture of a frame, with the canvas edit if it is that frame."""
        if index == self.video_index and getattr(self.engine, "version", 0) != self._video_frame_version:
            self._video_keep()
            return self._video_capture()
        return self._frame_rgb_at(index)

    def _frame_duplicate(self, index):
        """Copy one frame and put the copy right after it."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        self.stop_play()
        arr = self._frame_picture(index)
        if arr is None:
            return
        at = index + 1
        self.frame_items.insert(at, ("img", np.ascontiguousarray(np.array(arr, copy=True))))
        self._after_frames_change(at, f"Copied frame {index + 1}.")

    def _frame_insert_after(self, index):
        """Put a plain white frame after one frame."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        w, h = self.engine.canvas_size or (0, 0)
        if not w or not h:
            return
        self.stop_play()
        self._video_keep()
        blank = np.full((h, w, 3), 255, np.uint8)
        at = index + 1
        self.frame_items.insert(at, ("img", blank))
        self._after_frames_change(at, f"Added a frame after {index + 1}.")

    def _frame_delete(self, index):
        """Remove one frame from the animation or video."""
        if self._frame_source() is None or not 0 <= index < self._frame_count():
            return
        if self._frame_count() <= 1:
            QMessageBox.information(
                self, "Frames", "An animation must keep at least one frame.")
            return
        ans = QMessageBox.question(
            self, "Delete Frame",
            f"Delete frame {index + 1} of {self._frame_count()}?")
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.stop_play()
        self._video_keep()
        del self.frame_items[index]
        at = min(index, self._frame_count() - 1)
        self._after_frames_change(at, f"Deleted frame {index + 1}.")

    def _frame_info_text(self, index):
        """Words about one frame: size, source and timing."""
        arr = self._frame_rgb_at(index)
        if arr is None:
            return None
        src = self._frame_source()
        h, w = arr.shape[:2]
        kind = self.frame_items[index][0]
        how = ("made in OmniPixel (edited, copied or new)" if kind == "img"
               else "read from the file")
        fps = float(self.video_fps.value()) if hasattr(self, "video_fps") else 0.0
        if fps <= 0:
            fps = float(getattr(src, "fps", 0) or 0)
        path = getattr(src, "path", "") or ""
        lines = [f"Frame {index + 1} of {self._frame_count()}",
                 f"Pixel size: {w} x {h}",
                 f"Picture: {how}",
                 f"Rate: {fps:.2f} fps"]
        if fps > 0:
            lines.append(f"Time in the animation: {index / fps:.2f} s")
        lines.append(f"File: {os.path.basename(path) if path else 'new animation'}")
        if kind == "img":
            kb = arr.nbytes / 1024.0
            lines.append(f"Picture memory: {kb / 1024:.1f} MB" if kb >= 1024
                         else f"Picture memory: {kb:.0f} KB")
        return "\n".join(lines)

    def _show_frame_info(self, index):
        """Show the frame facts in a small window."""
        text = self._frame_info_text(index)
        if text is None:
            QMessageBox.information(self, "Frame Info", "That frame has no picture.")
            return
        QMessageBox.information(self, "Frame Info", text)

    def _video_capture(self):
        """The picture on the canvas now, as uint8 RGB."""
        if not self.engine.layers:
            return None
        img = self.engine.render(1.0)
        if img is None:
            return None
        if img.dtype != np.uint8:
            img = np.clip(img * 255.0, 0, 255).astype(np.uint8)
        return np.ascontiguousarray(img)

    def _video_keep(self):
        """Store this frame if it was edited."""
        src = self._frame_source()
        if src is None or not self.engine.layers:
            return
        if getattr(self.engine, "version", 0) == self._video_frame_version:
            return
        arr = self._video_capture()
        if arr is None:
            return
        h, w = arr.shape[:2]
        if src.width and src.height and (h, w) != (src.height, src.width):
            arr = cv2.resize(arr, (src.width, src.height), interpolation=cv2.INTER_AREA)
        if self.video_index < len(self.frame_items):
            self.frame_items[self.video_index] = ("img", np.ascontiguousarray(arr))
        self._thumb_cache.pop(self.video_index, None)
        self._update_filmstrip()

    def add_frame(self):
        """Put a plain white frame after the current one."""
        if self._frame_source() is None or not self.frame_items:
            return
        w, h = self.engine.canvas_size or (0, 0)
        if not w or not h:
            return
        self.stop_play()
        self._video_keep()
        blank = np.full((h, w, 3), 255, np.uint8)
        at = self.video_index + 1
        self.frame_items.insert(at, ("img", blank))
        self._after_frames_change(at, "Added a frame.")

    def copy_frame(self):
        """Copy the current frame and put the copy right after it."""
        if self._frame_source() is None or not self.frame_items:
            return
        self.stop_play()
        edited = getattr(self.engine, "version", 0) != self._video_frame_version
        self._video_keep()
        arr = self._video_capture() if edited else self._frame_rgb_at(self.video_index)
        if arr is None:
            return
        at = self.video_index + 1
        self.frame_items.insert(at, ("img", np.ascontiguousarray(arr.copy())))
        self._after_frames_change(at, "Copied the frame.")

    def _after_frames_change(self, index, message):
        """Renumber the frame bar after frames are added."""
        if self.strip_move_mode:
            self._strip_exit_move()
        self._thumb_cache = {}
        self._thumb_count = -1
        self.video_slider.setRange(0, max(0, self._frame_count() - 1))
        self._video_show_frame(index)
        self.status_label.setText(
            f"{message} Frame {self.video_index + 1} of {self._frame_count()}.")

    def _video_save_frame(self):
        self.stop_play()
        if self._frame_source() is None:
            QMessageBox.information(self, "Frames", "Open an animation or a video first.")
            return
        arr = self._video_capture()
        if arr is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Frame",
            os.path.join(data_subfolder("exports"),
                         f"frame_{self.video_index + 1:05d}.png"),
            "PNG (*.png);;JPEG (*.jpg);;WebP (*.webp)")
        if not path:
            return
        try:
            save_image_pil(Image.fromarray(arr), path)
            self.status_label.setText(f"Saved {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.critical(self, "Video", f"Could not save the frame:\n{exc}")

    def _video_export(self):
        """Write the video again, with the edited frames in their place."""
        if self.anim is not None:
            self._export_animation()
            return
        if self.video is None:
            QMessageBox.information(self, "Frames", "Open an animation or a video first.")
            return
        self.stop_play()
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Video",
            os.path.join(data_subfolder("exports"), "edited_video.mp4"),
                                              "MP4 video (*.mp4);;AVI video (*.avi)")
        if not path:
            return
        self._video_keep()
        w, h = self.video.width, self.video.height
        if not w or not h:
            QMessageBox.warning(self, "Video", "The video size is not known.")
            return
        fps = float(self.video_fps.value())
        if fps <= 0:
            fps = self.video.fps
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        if not writer.isOpened():
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
        if not writer.isOpened():
            QMessageBox.critical(self, "Video", "Could not start the video writer.")
            return
        total = self._frame_count()
        written = 0
        for i in range(total):
            arr = self._frame_rgb_at(i)
            if arr is None:
                continue
            if arr.shape[1] != w or arr.shape[0] != h:
                arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
            writer.write(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
            written += 1
            if i % 25 == 0:
                QApplication.processEvents()
        writer.release()
        self.status_label.setText(
            f"Exported {written} frames at {fps:.2f} fps to {os.path.basename(path)}")

    def _export_animation(self):
        """Write the animation again in the chosen file type."""
        src = self.anim
        if src is None:
            return
        self.stop_play()
        kind = getattr(self, "anim_export_type", "gif")
        if kind not in ANIMATION_TYPE_LABELS:
            kind = "gif"
        ext = "." + kind
        path, chosen = QFileDialog.getSaveFileName(
            self, "Export Animation",
            os.path.join(data_subfolder("exports"), "animation" + ext),
            f"{ANIMATION_TYPE_LABELS[kind]} (*{ext});;All Files (*)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            if chosen and "(" in chosen:
                guess = chosen.split("(")[-1].strip(" )").lstrip("*")
                if guess and guess.startswith("."):
                    kind = guess[1:].lower()
            path += "." + kind
        else:
            found = os.path.splitext(path)[1].lower().lstrip(".")
            if found in ANIMATION_TYPE_LABELS:
                kind = found
        self._video_keep()
        fps = float(self.video_fps.value())
        if fps <= 0:
            fps = src.fps
        delay = max(10, int(round(1000.0 / max(1.0, fps))))
        w, h = src.width, src.height
        arrays = []
        for i in range(self._frame_count()):
            arr = self._frame_rgb_at(i)
            if arr is None:
                continue
            if arr.shape[1] != w or arr.shape[0] != h:
                arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
            arrays.append(np.ascontiguousarray(arr))
        if not arrays:
            QMessageBox.warning(self, "Animation", "No frames to write.")
            return
        if kind not in ("gif", "webp"):
            if not self._write_video_frames(path, arrays, w, h, fps):
                QMessageBox.critical(
                    self, "Animation",
                    f"Could not write a {kind.upper()} file with this codec.\n"
                    "Try MP4 or AVI.")
                return
            self.status_label.setText(
                f"Exported {len(arrays)} frames at {fps:.2f} fps to {os.path.basename(path)}")
            return
        frames = [Image.fromarray(arr) for arr in arrays]
        try:
            if kind == "webp":
                images = [f.convert("RGBA") for f in frames]
                images[0].save(path, format="WEBP", save_all=True,
                               append_images=images[1:], duration=delay, loop=0, quality=90)
            else:
                white = Image.new("RGBA", (w, h), (255, 255, 255, 255))
                images = [Image.alpha_composite(white, f.convert("RGBA")).convert("RGB")
                          for f in frames]
                images[0].save(path, format="GIF", save_all=True,
                               append_images=images[1:], duration=delay, loop=0,
                               optimize=False)
        except Exception as exc:
            QMessageBox.critical(self, "Animation", f"Could not write the animation:\n{exc}")
            return
        self.status_label.setText(
            f"Exported {len(arrays)} frames at {fps:.2f} fps to {os.path.basename(path)}")

    @staticmethod
    def _write_video_frames(path, arrays, w, h, fps):
        """Write RGB frames to a video file. Tries a few codecs."""
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        codecs = {"avi": ("MJPG", "XVID", "mp4v"),
                  "mov": ("mp4v", "avc1", "MJPG"),
                  "webm": ("VP80", "VP90", "mp4v"),
                  "wmv": ("WMV2", "mp4v"),
                  "mkv": ("mp4v", "XVID", "MJPG"),
                  "mpg": ("mp4v", "MJPG"),
                  "mpeg": ("mp4v", "MJPG")}
        writer = None
        for tag in codecs.get(ext, ("mp4v", "avc1", "MJPG")):
            try:
                writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*tag), fps, (w, h))
            except Exception:
                writer = None
            if writer is not None and writer.isOpened():
                break
            if writer is not None:
                writer.release()
            writer = None
        if writer is None:
            return False
        try:
            for arr in arrays:
                if arr.shape[1] != w or arr.shape[0] != h:
                    arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
                writer.write(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        finally:
            writer.release()
        return os.path.exists(path) and os.path.getsize(path) > 0

    # ---------- tool / color ----------
    BRUSH_TOOLS = {"brush", "eraser", "magic_eraser", "clone", "heal", "smudge",
                   "blur", "sharpen", "dodge", "burn", "sponge"}
    # These tools paint through _paint_dab and read brush_hardness. The magic
    # eraser is in BRUSH_TOOLS but erases a color area without a brush tip.
    HARDNESS_TOOLS = {"brush", "eraser", "clone", "heal", "smudge", "blur",
                      "sharpen", "dodge", "burn", "sponge"}
    PEN_TOOLS = {"pen", "freeform_pen", "path_select"}

    def _update_tool_options(self, key):
        """Show each tool option only for the tools that use it."""
        for widget in getattr(self, "brush_option_widgets", []):
            widget.setVisible(key in self.BRUSH_TOOLS)
        for widget in getattr(self, "hardness_option_widgets", []):
            widget.setVisible(key in self.HARDNESS_TOOLS)
        for widget in getattr(self, "pen_option_widgets", []):
            widget.setVisible(key in self.PEN_TOOLS)
        for widget in getattr(self, "crop_option_widgets", []):
            widget.setVisible(key == "crop")

    def _select_tool(self, key):
        self.canvas.active_tool = key
        self._update_tool_options(key)
        if key not in ("brush", "eraser", "clone", "heal", "smudge", "blur",
                       "sharpen", "dodge", "burn", "sponge", "text",
                       "bucket", "eyedropper", "gradient", "line", "shape"):
            self.canvas.selection_rect = None
        self.status_label.setText(TOOL_TIPS.get(key, ""))
        if key == "pan":
            cursor = Qt.CursorShape.OpenHandCursor
        elif key == "move":
            cursor = Qt.CursorShape.SizeAllCursor
        elif key == "path_select":
            cursor = Qt.CursorShape.ArrowCursor
        else:
            cursor = Qt.CursorShape.CrossCursor
        self.canvas.setCursor(cursor)
        self.canvas.update()

    def _pick_foreground(self):
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self, "Foreground Color")
        if color.isValid():
            self.canvas.brush_color = (color.red(), color.green(), color.blue())
            self.update_swatches()

    def _pick_pen_color(self):
        """Choose the color that the pen fill and stroke use."""
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self,
                                      "Pen Color")
        if color.isValid():
            self.canvas.brush_color = (color.red(), color.green(), color.blue())
            self.update_swatches()
            self.status_label.setText(
                "Pen color set to #%02x%02x%02x." % self.canvas.brush_color)

    def _pick_background(self):
        color = QColorDialog.getColor(QColor(*self.canvas.bg_color), self, "Background Color")
        if color.isValid():
            self.canvas.bg_color = (color.red(), color.green(), color.blue())
            self.update_swatches()

    def _swap_colors(self):
        self.canvas.brush_color, self.canvas.bg_color = \
            self.canvas.bg_color, self.canvas.brush_color
        self.update_swatches()

    def update_swatches(self):
        fg = "#%02x%02x%02x" % self.canvas.brush_color
        bg = "#%02x%02x%02x" % self.canvas.bg_color
        self.btn_fg.setStyleSheet(f"background-color: {fg}; border: 2px solid #f4f4f5;")
        self.btn_bg.setStyleSheet(f"background-color: {bg}; border: 1px solid #3f3f46;")
        if hasattr(self, "btn_pen_color"):
            self.btn_pen_color.setStyleSheet(
                f"QPushButton {{ border-left: 10px solid {fg}; padding-left: 8px; }}")
        if hasattr(self, "recent_buttons"):
            self._push_recent_color(self.canvas.brush_color)

    def set_brush_size(self, val):
        val = max(1, min(400, int(val)))
        self.canvas.brush_size = val
        self.slider_brush.blockSignals(True)
        self.slider_brush.setValue(val)
        self.slider_brush.blockSignals(False)
        self.lbl_brush_size.setText(f"Size: {val}px")
        self.canvas.update()

    def _change_hardness(self, val):
        self.canvas.brush_hardness = val / 100.0
        self.lbl_hardness.setText(f"Hardness: {val}%")

    def _change_flow(self, val):
        self.canvas.brush_opacity = val / 100.0
        self.lbl_flow.setText(f"Opacity: {val}%")

    def update_zoom_label(self):
        if self.canvas.fit_mode:
            self.zoom_label.setText("Zoom: fit")
        else:
            self.zoom_label.setText(f"Zoom: {int(self.canvas.view_scale * 100)}%")

    # ---------- history ----------
    def _snapshot_state(self):
        c = getattr(self, "canvas", None)
        paths = [] if c is None else [
            {"nodes": [{"p": tuple(n["p"]),
                        "in": None if n.get("in") is None else tuple(n["in"]),
                        "out": None if n.get("out") is None else tuple(n["out"])}
                       for n in path["nodes"]],
             "closed": bool(path.get("closed")),
             "done": bool(path.get("done"))}
            for path in c.pen_paths
        ]
        active_path = -1 if c is None else c.pen_active
        pts = [] if c is None else [tuple(p) for p in c.path_points]
        layers = []
        previous = self.history[-1]["layers"] if self.history else []
        share = (self.engine.canvas_size or (0, 0))[0] * (self.engine.canvas_size or (0, 0))[1] < 40_000_000
        for i, layer in enumerate(self.engine.layers):
            old = previous[i] if (share and i < len(previous)) else None
            share_rgba = share_mask = None
            if old is not None and old.name == layer.name:
                # Exact version numbers: an unchanged layer shares its array.
                if (old.rgba is layer.rgba
                        and int(getattr(old, "version", 0)) ==
                        int(getattr(layer, "version", 0))):
                    share_rgba = old.rgba
                elif (int(getattr(old, "version", -1)) ==
                      int(getattr(layer, "version", -2))
                      and _small_signature(old.rgba) == _small_signature(layer.rgba)):
                    # First snapshot: the older copy shares the same version.
                    share_rgba = old.rgba
                if (_small_signature(old.mask) == _small_signature(layer.mask)):
                    share_mask = old.mask
            layers.append(layer.clone(share_rgba=share_rgba, share_mask=share_mask))
        return {
            "layers": layers,
            "params": dict(self.engine.params),
            "canvas": self.engine.canvas_size,
            "active": self.engine.active_layer_idx,
            "selection": None if self.engine.selection is None else self.engine.selection.copy(),
            "pen_paths": paths,
            "pen_active": active_path,
            "path_points": pts,
        }

    def _push_history(self):
        """Remember the current document state before a change is made."""
        if not self.engine.layers:
            return
        self.history.append(self._snapshot_state())
        if len(self.history) > 40:
            self.history.pop(0)
        self.redo_stack.clear()
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self._dirty = True

    def _restore(self, state):
        self.engine.layers = [l.clone() for l in state["layers"]]
        self.engine.params = dict(state["params"])
        self.engine.canvas_size = state["canvas"]
        self.engine.active_layer_idx = min(state["active"], max(0, len(self.engine.layers) - 1))
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.engine.selection = None if state["selection"] is None else state["selection"].copy()
        c = getattr(self, "canvas", None)
        if c is not None:
            raw_paths = state.get("pen_paths")
            if raw_paths is None:
                old = state.get("pen", [])
                raw_paths = ([{"nodes": old, "closed": False, "done": False}]
                             if old else [])
            c.pen_paths = [
                {"nodes": [{"p": tuple(n["p"]),
                            "in": None if n.get("in") is None else tuple(n["in"]),
                            "out": None if n.get("out") is None else tuple(n["out"])}
                           for n in path.get("nodes", [])],
                 "closed": bool(path.get("closed")),
                 "done": bool(path.get("done"))}
                for path in raw_paths]
            active = state.get("pen_active", -1)
            if not (isinstance(active, int) and 0 <= active < len(c.pen_paths)):
                active = len(c.pen_paths) - 1 if c.pen_paths else -1
            c.pen_active = active
            c.path_points = [tuple(p) for p in state.get("path_points", [])]
            c.pen_selected = None
            c.pen_drag_index = None
            c.pen_handle_drag = None
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview()

    def _mark_timeline_dirty(self):
        """A timeline key is unsaved work in this project."""
        self._dirty = True
        if self.docs and 0 <= self.current_doc < len(self.docs):
            doc = self.docs[self.current_doc]
            doc.dirty = True
            doc.timeline = getattr(self, "timeline", None)
            doc.autosaved_version = -1
        self._update_title()

    def _mark_3d_dirty(self):
        """A change in the 3D tab means the tab has unsaved work."""
        self._dirty = True
        if self.docs and 0 <= self.current_doc < len(self.docs):
            self.docs[self.current_doc].dirty = True
        self._update_title()

    def _show_loaded_scene(self):
        """A project file can hold a 3D scene. Show it, or show the picture."""
        scene_data = getattr(self.engine, "last_scene", None)
        if scene_data:
            self._doc_kind = "3d"
            self.view3d.set_scene(Scene3D.from_dict(scene_data))
            self.center_stack.setCurrentWidget(self.view3d)
        else:
            self._doc_kind = "image"
            self.center_stack.setCurrentWidget(self.canvas)
        is_3d = self._doc_kind == "3d"
        for widget in (getattr(self, "tool_dock_widget", None),
                       getattr(self, "tool_dock", None),
                       getattr(self, "top_bar_widget", None),
                       getattr(self, "right_scroll", None)):
            if widget is not None:
                widget.setVisible(not is_3d)

    def undo(self):
        if getattr(self, "_doc_kind", "image") == "3d":
            self.view3d.undo()
            return
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.undo()
            return
        if not self.history:
            return
        self.redo_stack.append(self._snapshot_state())
        self._restore(self.history.pop())
        self.status_label.setText("Undo")

    def redo(self):
        if getattr(self, "_doc_kind", "image") == "3d":
            self.view3d.redo()
            return
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.redo()
            return
        if not self.redo_stack:
            return
        self.history.append(self._snapshot_state())
        self._restore(self.redo_stack.pop())
        self.status_label.setText("Redo")

    def _sync_controls(self):
        for key, (slider, default, scale) in self.sliders.items():
            val = int(round(self.engine.params.get(key, default * scale) / scale))
            slider.blockSignals(True)
            slider.setValue(max(slider.minimum(), min(slider.maximum(), val)))
            slider.blockSignals(False)
            label = self.slider_labels.get(key)
            if label is not None:
                label.setText(f"{label._base_text}: {val * scale:.2f}")
        for key, cb in self.checkboxes.items():
            cb.blockSignals(True)
            cb.setChecked(bool(self.engine.params.get(key, False)))
            cb.blockSignals(False)
        self._update_brand_export_actions()

    # ---------- sliders ----------
    def _add_slider(self, layout, label_text, key, min_v, max_v, default_v, scale):
        lbl = QLabel(f"{label_text}: {default_v * scale:.2f}")
        lbl._base_text = label_text
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setMinimum(min_v)
        slider.setMaximum(max_v)
        slider.setValue(default_v)
        slider.sliderPressed.connect(self._push_history)

        def on_change(val, k=key, s=scale, lb=lbl, name=label_text):
            real_val = val * s
            lb.setText(f"{name}: {real_val:.2f}")
            self.engine.params[k] = real_val
            self.update_preview()

        slider.valueChanged.connect(on_change)
        self.sliders[key] = (slider, default_v, scale)
        self.slider_labels[key] = lbl
        layout.addWidget(lbl)
        layout.addWidget(slider)

    def _toggle_param(self, key, state):
        self.engine.params[key] = state
        self.update_preview()

    def reset_edits(self):
        self._push_history()
        for key, (slider, default_v, scale) in self.sliders.items():
            slider.setValue(default_v)
        for key, cb in self.checkboxes.items():
            cb.setChecked(False)
        self.engine.params = dict(DEFAULT_PARAMS)
        self._sync_controls()
        self.update_preview()

    # ---------- layers ----------
    @staticmethod
    def _layer_row_text(layer, eye):
        mask_tag = " ◐" if layer.mask is not None else ""
        lock_tag = " 🔒" if layer.locked else ""
        fx_tag = " fx" if layer_has_effects(layer) else ""
        clip_tag = " ↳" if layer.clipped else ""
        group_tag = f" [{layer.group}]" if layer.group else ""
        return (f"{eye} {layer.name}{mask_tag}{lock_tag}{fx_tag}{clip_tag}{group_tag} "
                f"({layer.blend_mode})")

    def refresh_layer_list(self):
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for idx in range(len(self.engine.layers) - 1, -1, -1):
            layer = self.engine.layers[idx]
            eye = "[👁]" if layer.visible else "[  ]"
            item = QListWidgetItem(self._layer_row_text(layer, eye))
            item.setData(Qt.ItemDataRole.UserRole, idx)
            item.setData(Qt.ItemDataRole.UserRole + 1, eye)
            self.layer_list.addItem(item)
            if idx == self.engine.active_layer_idx:
                self.layer_list.setCurrentItem(item)
        self.layer_list.blockSignals(False)
        self._refresh_group_controls()

    def _on_layer_selected(self, row):
        item = self.layer_list.item(row)
        if item is None:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None or idx >= len(self.engine.layers):
            return
        self.engine.active_layer_idx = idx
        layer = self.engine.layers[idx]
        self.combo_blend.blockSignals(True)
        self.combo_blend.setCurrentText(layer.blend_mode)
        self.combo_blend.blockSignals(False)
        self.slider_layer_op.blockSignals(True)
        self.slider_layer_op.setValue(int(layer.opacity * 100))
        self.lbl_layer_op.setText(f"{int(layer.opacity * 100)}%")
        self.slider_layer_op.blockSignals(False)
        self._refresh_group_controls()

    def _on_blend_changed(self, mode):
        if not self.engine.layers:
            return
        self.engine.active_layer().blend_mode = mode
        self.refresh_layer_list()
        self.update_preview()

    def _on_opacity_changed(self, val):
        if not self.engine.layers:
            return
        self.engine.active_layer().opacity = val / 100.0
        self.lbl_layer_op.setText(f"{val}%")
        self.update_preview()

    def _create_blank_layer(self):
        self._push_history()
        self.engine.add_blank_layer()
        self.refresh_layer_list()
        self.update_preview()

    def record_audio(self):
        """Show the audio editor and record a take into it."""
        if getattr(self, "_doc_kind", "image") != "audio":
            self.open_audio_editor()
        self.audio_editor.open_record_dialog()

    def _new_adjustment_layer(self, kind):
        """Add a live adjustment layer and open its settings."""
        if self.engine.canvas_size is None:
            self.engine.canvas_size = (1280, 800)
            self.engine.add_blank_layer()
        self._push_history()
        layer = self.engine.add_adjustment_layer(kind)
        self.refresh_layer_list()
        self._edit_adjustment(layer)
        self.update_preview()
        self.status_label.setText(
            f"Added a {layer.name} adjustment layer. It changes the layers under it.")

    def _edit_active_adjustment(self):
        layer = self.engine.active_layer()
        if layer is None or not is_adjustment(layer):
            self.status_label.setText("Pick an adjustment layer in the list first.")
            return
        self._edit_adjustment(layer)

    def _edit_adjustment(self, layer):
        """Open the settings of an adjustment layer and keep the result."""
        dialog = AdjustmentLayerDialog(layer.adjust, layer.name, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        self._push_history()
        layer.adjust = dialog.result_adjustment()
        layer.name = dialog.result_name(layer.name)
        self.engine._cached_composite = None
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(f"The {layer.name} layer changed. The pixels below are safe.")
        return True

    def _on_layer_double_clicked(self, item):
        index = item.data(Qt.ItemDataRole.UserRole)
        if index is None or index >= len(self.engine.layers):
            return
        self.engine.active_layer_idx = int(index)
        layer = self.engine.layers[int(index)]
        if is_adjustment(layer):
            self._edit_adjustment(layer)
        elif layer.text_info:
            self.edit_text_layer()

    def _solid_layer(self):
        color = QColorDialog.getColor(QColor(*self.canvas.brush_color), self, "Solid Color Layer")
        if color.isValid():
            self._push_history()
            self.engine.add_solid_layer((color.red(), color.green(), color.blue()))
            self.refresh_layer_list()
            self.update_preview()

    def _duplicate_layer(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        dup = layer.clone()
        dup.name = f"{layer.name} copy"
        self.engine.layers.insert(self.engine.active_layer_idx + 1, dup)
        self.engine.active_layer_idx += 1
        self.refresh_layer_list()
        self.update_preview()

    def _set_layer_visible(self, layer):
        """Flip one layer and let undo bring the old state back."""
        self._push_history()
        layer.visible = not layer.visible
        self.update_preview()
        self.status_label.setText(
            f"{layer.name}: {'shown' if layer.visible else 'hidden'}")

    def _toggle_layer_visibility(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._set_layer_visible(layer)
        self.refresh_layer_list()

    def _toggle_layer_from_eye(self, index):
        """Click on a layer eye: show or hide that layer, keep the selection."""
        if not (0 <= index < len(self.engine.layers)):
            return
        layer = self.engine.layers[index]
        self._set_layer_visible(layer)
        # Change only this row, so the list keeps its place and scroll position.
        eye = "[👁]" if layer.visible else "[  ]"
        for row in range(self.layer_list.count()):
            item = self.layer_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == index:
                item.setData(Qt.ItemDataRole.UserRole + 1, eye)
                item.setText(self._layer_row_text(layer, eye))
                break

    def _delete_layer(self):
        if len(self.engine.layers) <= 1:
            return
        self._push_history()
        self.engine.layers.pop(self.engine.active_layer_idx)
        self.engine.active_layer_idx = max(0, self.engine.active_layer_idx - 1)
        self.refresh_layer_list()
        self.update_preview()

    def _move_layer(self, direction):
        i = self.engine.active_layer_idx
        j = i + direction
        if 0 <= j < len(self.engine.layers):
            self._push_history()
            self.engine.layers[i], self.engine.layers[j] = \
                self.engine.layers[j], self.engine.layers[i]
            self.engine.active_layer_idx = j
            self.refresh_layer_list()
            self.update_preview()

    def _merge_down(self):
        self._push_history()
        if self.engine.merge_down():
            self.refresh_layer_list()
            self.update_preview()
            self.status_label.setText("Merged layer down.")
        else:
            QMessageBox.information(self, "Merge Down", "Select a layer above the background.")

    def _flatten(self):
        self._push_history()
        self.engine.flatten_to_layer()
        self.refresh_layer_list()
        self.update_preview()

    def _add_mask(self):
        self._push_history()
        self.engine.add_mask_from_selection()
        self.refresh_layer_list()
        self.update_preview()

    def _remove_mask(self):
        self._push_history()
        self.engine.remove_mask()
        self.refresh_layer_list()
        self.update_preview()

    def _apply_mask(self):
        self._push_history()
        self.engine.apply_mask()
        self.refresh_layer_list()
        self.update_preview()

    def _toggle_lock(self):
        layer = self.engine.active_layer()
        if layer is not None:
            layer.locked = not layer.locked
            self.refresh_layer_list()

    # ---------- selection helpers ----------
    def after_selection_change(self):
        self.selection_outline = []
        if self.engine.selection is not None:
            mask = (self.engine.selection > 0.5).astype(np.uint8) * 255
            try:
                cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for c in cnts:
                    if cv2.contourArea(c) < 3:
                        continue
                    approx = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
                    self.selection_outline.append(approx.tolist())
            except Exception:
                pass
        self.canvas.selection_rect = None
        self.canvas.update()

    def _select_all(self):
        self.engine.select_all()
        self.after_selection_change()
        self.status_label.setText("Selected all pixels.")

    def _deselect(self):
        self.engine.clear_selection()
        self.after_selection_change()

    def _invert_selection(self):
        self.engine.invert_selection()
        self.after_selection_change()

    def _feather_dialog(self):
        val, ok = QInputDialog.getInt(self, "Feather Selection", "Radius (px):", 5, 1, 200)
        if ok and self.engine.selection is not None:
            self._push_history()
            self.engine.feather_selection(val)
            self.after_selection_change()

    def _grow(self, px):
        if self.engine.selection is not None:
            self._push_history()
            self.engine.grow_selection(px)
            self.after_selection_change()

    def _select_subject(self):
        if not self.engine.layers:
            return
        self._push_history()
        self.status_label.setText("Selecting subject... please wait.")
        QApplication.processEvents()
        try:
            self.engine.select_subject()
            self.after_selection_change()
            self.status_label.setText("Subject selected.")
        except Exception as e:
            QMessageBox.warning(self, "Select Subject", f"Could not select subject:\n{e}")

    def _apply_crop(self):
        rect = self.canvas.selection_rect
        if rect is None:
            bounds = self.engine.selection_bounds()
            rect = bounds
        if rect is None:
            QMessageBox.information(self, "Crop",
                                    "Drag a box with the Crop tool or make a selection first.")
            return
        x1, y1, x2, y2 = [int(v) for v in rect]
        if x2 - x1 < 5 or y2 - y1 < 5:
            return
        self._push_history()
        cw, ch = self.engine.canvas_size
        x1, x2 = max(0, x1), min(cw, x2)
        y1, y2 = max(0, y1), min(ch, y2)
        for layer in self.engine.layers:
            layer.rgba = np.ascontiguousarray(layer.rgba[y1:y2, x1:x2])
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(layer.mask[y1:y2, x1:x2])
            touch_layer(layer, full=True)
        self.engine.canvas_size = (x2 - x1, y2 - y1)
        self.engine.selection = None
        self.canvas.selection_rect = None
        self.after_selection_change()
        self.update_preview()

    def _magic_remove_bg(self):
        if not self.engine.layers:
            return
        self._push_history()
        layer = self.engine.active_layer()
        rgb_u8 = (np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8)
        h, w = rgb_u8.shape[:2]
        bounds = self.canvas.selection_rect or self.engine.selection_bounds()
        if bounds is not None:
            x1, y1, x2, y2 = [int(v) for v in bounds]
            rect = (max(0, x1), max(0, y1), max(1, x2 - x1), max(1, y2 - y1))
        else:
            rect = (int(w * 0.05), int(h * 0.05), int(w * 0.9), int(h * 0.9))
        mask = np.zeros((h, w), np.uint8)
        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        cv2.grabCut(rgb_u8, mask, rect, bgd_model, fgd_model, 3, cv2.GC_INIT_WITH_RECT)
        fg_mask = np.where((mask == 2) | (mask == 0), 0.0, 1.0).astype(np.float32)
        fg_mask = cv2.GaussianBlur(fg_mask, (5, 5), 0)
        sel = self.engine.selection_at(h, w)
        if sel is not None:
            fg_mask *= np.clip(sel, 0, 1)
        layer.rgba[:, :, 3] *= fg_mask
        touch_layer(layer, full=True)
        self.update_preview()
        self.status_label.setText("Magic Cutout applied to the active layer.")

    def open_converter(self):
        ConverterDialog(self).exec()

    def open_audio_converter(self):
        AudioConverterDialog(self).exec()

    def open_video_converter(self):
        VideoConverterDialog(self).exec()

    def open_object_converter(self):
        """Turn the picture into a 3D object file (OBJ with texture, or STL)."""
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        try:
            probe = self.engine.render_rgba(preview_scale=0.25)
            # A soft photo edge must not count: ask for a real share of clear pixels.
            clear_share = float((probe[:, :, 3] < 250).mean()) if probe is not None else 0.0
            has_clear = clear_share >= 0.02
        except Exception:
            has_clear = False
        dlg = ObjectExportDialog(cw, ch, has_clear=has_clear, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        values = dlg.result_values()
        if values["format"] == "stl":
            filters = "STL Mesh (*.stl)"
            start = os.path.join(data_subfolder("exports"), "omnipixel_object.stl")
        else:
            filters = "Wavefront OBJ (*.obj)"
            start = os.path.join(data_subfolder("exports"), "omnipixel_object.obj")
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D Object", start, filters)
        if not path:
            return
        want = ".stl" if values["format"] == "stl" else ".obj"
        if not path.lower().endswith(want):
            path += want
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rgba = self.engine.render_rgba(preview_scale=1.0)
            if rgba is None:
                return
            rgb = rgba[:, :, :3]
            source = values["source"]
            if source == "bright" and not values.get("flat", False) and rgba[:, :, 3].min() < 250:
                # A one-colour picture with clear parts: the clear shape is the height.
                probe = object_height_map(rgb, values["cells"], "bright", rgba[:, :, 3])
                if float(probe.max() - probe.min()) < 0.02:
                    source = "alpha"
            cut_lost = False
            if values.get("cut", False):
                grid_cols, grid_rows = object_grid_size(rgb.shape[1], rgb.shape[0], values["cells"])
                cut_lost = object_cut_mask(rgba[:, :, 3], grid_cols, grid_rows) is None
            verts, faces, uvs, size = build_relief_mesh(
                rgb, cells=values["cells"], depth=values["depth"],
                width_mm=values["width"], base_mm=values["base"],
                source=source, invert=values["invert"],
                close_bottom=values["bottom"], flat=values.get("flat", False),
                alpha=rgba[:, :, 3], stretch=values.get("stretch", True),
                cutout=values.get("cut", False),
                same_thickness=values.get("same", False))
            if want == ".stl":
                write_stl_file(path, verts, faces)
                made = [path]
            else:
                texture_name = None
                if values["texture"]:
                    base = os.path.splitext(path)[0]
                    texture_name = os.path.basename(base) + "_texture.png"
                    folder = os.path.dirname(path) or "."
                    Image.fromarray(np.ascontiguousarray(rgba)).save(
                        os.path.join(folder, texture_name))
                # A flat slab needs sharp edges, so it never uses smooth shading.
                write_obj_file(path, verts, faces, uvs, texture_file=texture_name,
                               smooth=values["smooth"] and not values.get("flat", False))
                made = [path, os.path.splitext(path)[0] + ".mtl"]
                if texture_name:
                    made.append(os.path.join(os.path.dirname(path) or ".", texture_name))
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "3D Object", f"Could not write the object:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        names = "\n".join(os.path.basename(p) for p in made)
        self.status_label.setText(
            f"3D object: {len(verts)} vertices, {len(faces)} faces, "
            f"{size[0]:.1f} x {size[1]:.1f} mm.")
        shape_note = ""
        if values.get("flat", False):
            if values.get("cut", False) and not cut_lost:
                shape_note = "\n\nThe object is a plate in the outline of the picture."
            else:
                shape_note = ("\n\nThe object is a flat rectangle plate. A slicer "
                              "shows it as a plain box. Untick Flat top for a relief.")
        if values.get("same", False):
            if values.get("flat", False):
                shape_note += ("\n\nThe plate has the same thickness everywhere: "
                               "the Thickness value.")
            else:
                shape_note += ("\n\nThe object has the same thickness everywhere. "
                               "The back follows the top.")
        elif values.get("flat", False):
            shape_note += (f"\n\nThe plate is "
                           f"{values['base'] + values['depth']:.2f} mm thick.")
        if values.get("cut", False) and cut_lost:
            shape_note += ("\n\nThis picture has no clear shape to cut away, so the "
                           "object is the full rectangle.")
        QMessageBox.information(
            self, "3D Object Saved",
            f"Wrote {len(verts)} vertices and {len(faces)} faces.\n\n{names}\n\n"
            f"Size: {size[0]:.1f} x {size[1]:.1f} mm.{shape_note}")

    def remove_background(self):
        if not self.engine.layers:
            return
        BackgroundRemoverDialog(self).exec()

    def _fill_fg(self):
        self._push_history()
        self.engine.fill_selection(self.canvas.brush_color)
        self.update_preview()

    def _fill_bg(self):
        self._push_history()
        self.engine.fill_selection(self.canvas.bg_color)
        self.update_preview()

    def _content_aware(self):
        if self.engine.selection is None:
            QMessageBox.information(self, "Content-Aware Fill", "Make a selection first.")
            return
        self._push_history()
        self.engine.content_aware_fill()
        self.update_preview()
        self.status_label.setText("Content-aware fill applied.")

    def _stroke_selection(self):
        width, ok = QInputDialog.getInt(self, "Stroke Selection", "Width (px):", 3, 1, 100)
        if ok:
            self._push_history()
            self.engine.stroke_selection(self.canvas.brush_color, width)
            self.update_preview()

    def _patch_on_canvas(self, patch, name=None):
        """Make a full-canvas layer from a patch, at the patch's own place."""
        if patch is None or self.engine.canvas_size is None:
            return None
        cw, ch = self.engine.canvas_size
        rgba = patch["rgba"]
        x, y = int(patch["x"]), int(patch["y"])
        ph, pw = rgba.shape[:2]
        dx1, dy1 = max(0, x), max(0, y)
        dx2, dy2 = min(cw, x + pw), min(ch, y + ph)
        if dx2 <= dx1 or dy2 <= dy1:
            return None
        full = np.zeros((ch, cw, 4), dtype=np.float32)
        full[dy1:dy2, dx1:dx2] = rgba[dy1 - y:dy2 - y, dx1 - x:dx2 - x]
        return Layer(name or patch.get("name") or "Pasted Selection", full)

    def _cut_to_layer(self):
        """Cut the selected pixels from the layer and put them on a new layer."""
        layer = self.engine.active_layer()
        if layer is None:
            return
        if self.engine.selection is None:
            self.status_label.setText(
                "Select an area with the marquee, ellipse or lasso first. "
                "Ctrl+X then cuts it to a new layer.")
            return
        if layer.locked:
            self.status_label.setText("The layer is locked. Nothing was cut.")
            return
        patch = self.engine.selection_patch()
        if patch is None or float(patch["rgba"][:, :, 3].max()) <= 0.002:
            self.status_label.setText("The selected area is clear. Nothing was cut.")
            return
        # A clipped layer shows only the part that the layer below lets through.
        # Keep that part, so the cut cannot reveal hidden pixels.
        clip_a = self.engine.clip_alpha_for(self.engine.active_layer_idx)
        if clip_a is not None:
            ph, pw = patch["rgba"].shape[:2]
            x, y = int(patch["x"]), int(patch["y"])
            patch["rgba"][:, :, 3] *= clip_a[y:y + ph, x:x + pw]
            if float(patch["rgba"][:, :, 3].max()) <= 0.002:
                self.status_label.setText(
                    "None of the selected pixels are visible. Nothing was cut.")
                return
        src_name = layer.name[6:] if layer.name.startswith("Text: ") else layer.name
        new = self._patch_on_canvas(patch, name=f"{src_name} Cut")
        if new is None:
            self.status_label.setText("The selection is outside the canvas. Nothing was cut.")
            return
        # Keep the pixels for Ctrl+V, as a normal cut does.
        self.clip_layer = None
        self.clip_patch = patch
        self._push_history()
        self.engine.clear_active_pixels()
        if layer.text_info is not None:
            # The text layer is now raster: a later text edit must not fill the hole.
            layer.text_info = None
            layer.name = f"{src_name} (raster)"
        new.visible = layer.visible
        new.opacity = layer.opacity
        new.blend_mode = layer.blend_mode
        new.group = layer.group
        if layer.effects is not None:
            new.effects = copy.deepcopy(layer.effects)
        idx = self.engine.active_layer_idx + 1
        self.engine.layers.insert(idx, new)
        self.engine.active_layer_idx = idx
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(
            f"Cut the selection to a new layer, '{new.name}'. "
            "Use the Move tool to shift it.")

    def copy_layer(self, quiet=False):
        """Copy the selection, or the whole layer when nothing is selected."""
        layer = self.engine.active_layer()
        if layer is None:
            return False
        if self.engine.selection is not None:
            patch = self.engine.selection_patch()
            if patch is None:
                if not quiet:
                    self.status_label.setText("The selection has no pixels to copy.")
                return False
            self.clip_layer = None
            self.clip_patch = patch
            if not quiet:
                h, w = patch["rgba"].shape[:2]
                self.status_label.setText(
                    f"Copied the selection ({w} x {h} px). "
                    "Ctrl+V puts it back in the same place.")
            return True
        self.clip_layer = layer.clone()
        self.clip_patch = None
        if not quiet:
            self.status_label.setText(f"Copied {layer.name}")
        return True

    def paste_layer(self):
        """Paste the clipboard as a new layer. A selection goes back in place."""
        if not self.engine.layers or self.engine.canvas_size is None:
            return
        if self.clip_patch is not None:
            new = self._patch_on_canvas(self.clip_patch)
            if new is None:
                self.status_label.setText(
                    "The copied part is outside this canvas. Nothing was pasted.")
                return
            self._push_history()
            self.engine.layers.append(new)
            self.engine.active_layer_idx = len(self.engine.layers) - 1
            self.refresh_layer_list()
            self.update_preview()
            self.status_label.setText(
                f"Pasted the selection as '{new.name}'. The Move tool can shift it.")
            return
        if self.clip_layer is None:
            return
        self._push_history()
        new = self.clip_layer.clone()
        new.name = f"{new.name} (pasted)"
        cw, ch = self.engine.canvas_size
        if new.rgba.shape[:2] != (ch, cw):
            new.rgba = cv2.resize(new.rgba, (cw, ch), interpolation=cv2.INTER_AREA)
            new.mask = None
            touch_layer(new, full=True)
        self.engine.layers.append(new)
        self.engine.active_layer_idx = len(self.engine.layers) - 1
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(f"Pasted {new.name}.")

    # ---------- image ops ----------
    def _image_size(self):
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        dlg = CanvasSizeDialog("Image Size", cw, ch, self,
                               note="The whole image resizes. All layers change.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        w, h = dlg.size()
        if (w, h) == (cw, ch):
            return
        if w * h > 120_000_000:
            QMessageBox.warning(self, "Image Size",
                                "That size is too large. Use 12000 x 10000 or less.")
            return
        self._push_history()
        self.engine.resize_image(w, h)
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self.status_label.setText(f"Image size: {w} x {h} px")

    def _canvas_size(self):
        if not self.engine.layers:
            return
        cw, ch = self.engine.canvas_size
        dlg = CanvasSizeDialog("Canvas Size", cw, ch, self,
                               note="The canvas changes. The pixels keep their size.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        w, h = dlg.size()
        if (w, h) == (cw, ch):
            return
        if w * h > 120_000_000:
            QMessageBox.warning(self, "Canvas Size",
                                "That size is too large. Use 12000 x 10000 or less.")
            return
        self._push_history()
        self.engine.resize_canvas(w, h)
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self.status_label.setText(f"Canvas size: {w} x {h} px")

    def _rotate(self, k):
        if not self.engine.layers:
            return
        self._push_history()
        self.engine.rotate_canvas(k)
        self._record({"op": "rotate", "k": int(k)})
        self.after_selection_change()
        self.update_preview()

    def _flip_canvas(self, horizontal):
        if not self.engine.layers:
            return
        self._push_history()
        self.engine.flip_canvas(horizontal)
        self._record({"op": "flip_canvas", "h": bool(horizontal)})
        self.after_selection_change()
        self.update_preview()

    def _flip_layer(self, horizontal):
        layer = self.engine.active_layer()
        if layer is None:
            return
        self._push_history()
        axis = 1 if horizontal else 0
        layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
        if layer.mask is not None:
            layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
        touch_layer(layer, full=True)
        self._record({"op": "flip_layer", "h": bool(horizontal)})
        self.update_preview()

    def _trim(self):
        self._push_history()
        self.engine.trim()
        self._record({"op": "trim"})
        self.refresh_layer_list()
        self.update_preview()

    def _free_transform(self):
        layer = self.engine.active_layer()
        if layer is None:
            return
        dlg = AdjustDialog("Free Transform", [
            ("scale", "Scale (%)", 5.0, 400.0, 100.0),
            ("angle", "Rotate (degrees)", -180.0, 180.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.result_values()
            self._push_history()
            self.engine.transform_layer(vals["scale"] / 100.0, vals["angle"])
            self.update_preview()

    # ---------- adjustments ----------
    def _adjust(self, kind):
        self._push_history()
        self.engine.adjust_active_layer(kind)
        self._record({"op": "adjust", "kind": kind})
        self.update_preview()

    def _brightness_contrast(self):
        dlg = AdjustDialog("Brightness / Contrast", [
            ("brightness", "Brightness (-1..1)", -1.0, 1.0, 0.0),
            ("contrast", "Contrast (-1..1)", -1.0, 1.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("brightness_contrast", **dlg.result_values())
            self.update_preview()

    def _hue_sat(self):
        dlg = AdjustDialog("Hue / Saturation", [
            ("hue", "Hue shift (deg)", -180.0, 180.0, 0.0),
            ("sat", "Saturation (-1..2)", -1.0, 2.0, 0.0),
            ("light", "Lightness (-1..2)", -1.0, 2.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("hue_sat", **dlg.result_values())
            self.update_preview()

    def _color_balance(self):
        dlg = AdjustDialog("Color Balance", [
            ("cyan_red", "Cyan ← → Red", -1.0, 1.0, 0.0),
            ("magenta_green", "Magenta ← → Green", -1.0, 1.0, 0.0),
            ("yellow_blue", "Yellow ← → Blue", -1.0, 1.0, 0.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("color_balance", **dlg.result_values())
            self.update_preview()

    def _levels(self):
        dlg = AdjustDialog("Levels", [
            ("black", "Black point (0..1)", 0.0, 0.98, 0.0),
            ("white", "White point (0.02..1)", 0.02, 1.0, 1.0),
        ], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_history()
            self.engine.adjust_active_layer("levels", **dlg.result_values())
            self.update_preview()

    def _posterize_dialog(self):
        levels, ok = QInputDialog.getInt(self, "Posterize", "Levels:", 6, 2, 64)
        if ok:
            self._push_history()
            self.engine.adjust_active_layer("posterize", levels=levels)
            self.update_preview()

    def _threshold_dialog(self):
        level, ok = QInputDialog.getDouble(self, "Threshold", "Threshold (0..1):", 0.5, 0.0, 1.0, 2)
        if ok:
            self._push_history()
            self.engine.adjust_active_layer("threshold", level=level)
            self.update_preview()

    # ---------- filters ----------
    def _filter(self, key, ask_amount):
        if not self.engine.layers:
            return
        amount = 1.0
        if ask_amount:
            default = {"oil": 0.4, "cartoon": 7.0, "sketch": 0.6, "pixelate": 0.25,
                       "noise": 0.3, "median": 0.4, "reduce_noise": 0.5}.get(key, 0.5)
            amount, ok = QInputDialog.getDouble(self, "Filter Amount", "Amount (0.1 - 2.0):",
                                                default, 0.05, 3.0, 2)
            if not ok:
                return
        self._push_history()
        self.status_label.setText(f"Applying filter: {key}...")
        QApplication.processEvents()
        self.engine.apply_filter_to_active(key, amount)
        self._record({"op": "filter", "key": key, "amount": float(amount)})
        self.update_preview()
        self.status_label.setText(f"Filter applied: {key}")

    # ---------- view ----------
    def toggle_split_view(self, checked):
        self.canvas.set_split_mode(checked)
        self.btn_split.blockSignals(True)
        self.btn_split.setChecked(checked)
        self.btn_split.blockSignals(False)
        if hasattr(self, "split_action"):
            self.split_action.blockSignals(True)
            self.split_action.setChecked(checked)
            self.split_action.blockSignals(False)

    def _toggle_checker(self, checked):
        self.canvas.show_checker = checked
        self.canvas.update()

    def _toggle_pixel_grid(self, checked):
        self.canvas.show_pixel_grid = bool(checked)
        if getattr(self, "docs", None) and 0 <= self.current_doc < len(self.docs):
            self.docs[self.current_doc].pixel_grid = bool(checked)
        self.canvas.update()

    # ---------- files ----------
    def new_blank_canvas(self):
        dlg = CanvasSizeDialog("New Canvas", 1280, 800, self,
                               note="Choose the width and height of the new canvas.")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        width, height = dlg.size()
        # A new picture gets its own tab, so the open picture stays as it is.
        self.add_tab()
        self._make_new_document(width, height)

    # ---------- project tabs ----------
    def _capture_doc(self):
        """Take a copy of the state of the project on screen."""
        doc = DocumentState()
        doc.engine = self.engine
        doc.timeline = getattr(self, "timeline", None) or AnimationTimeline()
        doc.history = self.history
        doc.redo_stack = self.redo_stack
        doc.doc_name = self._doc_name
        doc.dirty = self._dirty
        doc.selection_outline = self.selection_outline
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            doc.zoom = canvas.zoom
            doc.fit_mode = canvas.fit_mode
            doc.pan = QPointF(canvas.pan)
            doc.rotation = getattr(canvas, "rotation", 0.0)
            doc.pen_paths = copy.deepcopy(canvas.pen_paths)
            doc.pen_active = canvas.pen_active
            doc.path_points = [tuple(p) for p in canvas.path_points]
            doc.pixel_grid = bool(getattr(canvas, "show_pixel_grid", False))
        doc.frame_mode = self.frame_mode
        doc.frame_items = self.frame_items
        doc.video_index = self.video_index
        doc.video = self.video
        doc.anim = self.anim
        doc.anim_export_type = self.anim_export_type
        doc.fps = float(self.video_fps.value()) if hasattr(self, "video_fps") else 12.0
        doc.video_frame_version = self._video_frame_version
        doc.autosaved_version = getattr(self, "_autosaved_version", -1)
        doc.kind = getattr(self, "_doc_kind", "image")
        if doc.kind == "3d" and hasattr(self, "view3d"):
            doc.scene = self.view3d.scene
        elif doc.kind == "audio" and hasattr(self, "audio_editor"):
            doc.audio = self.audio_editor.snapshot()
            doc.dirty = self.audio_editor.dirty
        elif doc.kind == "video" and hasattr(self, "video_workspace"):
            doc.video_project = self.video_workspace.project
            doc.video_playhead = self.video_workspace.playhead
            doc.dirty = bool(self._dirty)
        return doc

    def _apply_doc(self, doc):
        """Put one project back on screen."""
        self.stop_play()
        if hasattr(self, "video_workspace"):
            self.video_workspace.stop_play()
        kind = getattr(doc, "kind", "image")
        self._doc_kind = kind
        self._set_freecad_menus(kind == "3d")
        self._set_audio_menus(kind == "audio")
        self._set_video_menus(kind == "video")
        self._apply_kind_menus(kind)
        stack = getattr(self, "center_stack", None)
        if stack is not None:
            if kind == "video" and hasattr(self, "video_workspace"):
                if stack.indexOf(self.video_workspace) < 0:
                    stack.addWidget(self.video_workspace)
                self.video_workspace.set_project(
                    getattr(doc, "video_project", None),
                    getattr(doc, "video_playhead", 0))
                stack.setCurrentWidget(self.video_workspace)
            else:
                if (hasattr(self, "video_workspace")
                        and stack.indexOf(self.video_workspace) >= 0):
                    stack.removeWidget(self.video_workspace)
                if kind == "3d" and hasattr(self, "view3d"):
                    self.view3d.set_scene(getattr(doc, "scene", None))
                    stack.setCurrentWidget(self.view3d)
                elif kind == "audio" and hasattr(self, "audio_editor"):
                    self.audio_editor.restore(getattr(doc, "audio", None))
                    self.audio_editor.refresh_output_devices()
                    stack.setCurrentWidget(self.audio_editor)
                else:
                    stack.setCurrentWidget(self.canvas)
        for widget, show in ((getattr(self, "tool_dock_widget", None), kind == "image"),
                             (getattr(self, "tool_dock", None), kind == "image"),
                             (getattr(self, "top_bar_widget", None), kind == "image"),
                             (getattr(self, "right_scroll", None), kind == "image"),
                             (getattr(self, "bottom_bar_widget", None), kind == "image")):
            if widget is not None:
                widget.setVisible(show)
        self.engine = doc.engine
        try:
            self._preview_engine_box["engine"] = None
        except Exception:
            pass
        if hasattr(self, "canvas"):
            self.canvas.show_pixel_grid = bool(getattr(doc, "pixel_grid", False))
            if hasattr(self, "pixel_grid_action"):
                self.pixel_grid_action.setChecked(self.canvas.show_pixel_grid)
        self.timeline = getattr(doc, "timeline", None) or AnimationTimeline()
        dialog = getattr(self, "timeline_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.refresh_state()
        self.history = doc.history
        self.redo_stack = doc.redo_stack
        self._doc_name = doc.doc_name
        self._dirty = doc.dirty
        self.selection_outline = doc.selection_outline
        self.frame_mode = doc.frame_mode
        self.frame_items = doc.frame_items
        self.video_index = doc.video_index
        self.video = doc.video
        self.anim = doc.anim
        self.anim_export_type = doc.anim_export_type
        self._video_frame_version = doc.video_frame_version
        self._autosaved_version = getattr(doc, "autosaved_version", -1)
        self._thumb_cache = {}
        self._thumb_source = None
        self._thumb_count = -1
        self.canvas.selection_rect = None
        self.canvas.rotation = getattr(doc, "rotation", 0.0)
        self.canvas.zoom = max(0.02, min(32.0, doc.zoom))
        self.canvas.fit_mode = doc.fit_mode
        self.canvas.pan = QPointF(doc.pan)
        self.canvas.pen_paths = copy.deepcopy(
            getattr(doc, "pen_paths", []) or [])
        self.canvas.pen_active = getattr(doc, "pen_active", -1)
        if not (0 <= self.canvas.pen_active < len(self.canvas.pen_paths)):
            self.canvas.pen_active = (len(self.canvas.pen_paths) - 1
                                      if self.canvas.pen_paths else -1)
        self.canvas.path_points = [tuple(p) for p in
                                   (getattr(doc, "path_points", []) or [])]
        self.canvas.pen_selected = None
        self.canvas.pen_drag_index = None
        self.canvas.pen_handle_drag = None
        self.video_fps.setValue(min(60.0, max(1.0, doc.fps)))
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        if kind == "image" and self._frame_source() is not None and self.frame_items:
            self.video_slider.setRange(0, max(0, self._frame_count() - 1))
            self.video_slider.setValue(min(self.video_index, self._frame_count() - 1))
            self.video_label.setText(
                f"Frame {self.video_index + 1} / {self._frame_count()}")
            self.video_panel.setVisible(True)
            self._update_filmstrip()
            self._update_onion()
        else:
            self.video_panel.setVisible(False)
            self.canvas.onion_pixmaps = []
        self.update_preview(0)
        self.canvas.update()
        self.update_zoom_label()
        self._sync_tab_name()
        self._update_title()

    def _blank_doc(self, width=1280, height=800):
        """A fresh, empty project."""
        doc = DocumentState()
        engine = PhotoshopEngine()
        engine.canvas_size = (int(width), int(height))
        bg = np.ones((int(height), int(width), 4), dtype=np.float32)
        engine.layers = [Layer("Background", bg)]
        engine.active_layer_idx = 0
        engine.groups = []
        engine.params = dict(DEFAULT_PARAMS)
        engine.selection = None
        doc.engine = engine
        doc.timeline = AnimationTimeline()
        return doc

    def menu_3d(self, workbench, command):
        """Run a 3D command from the menu bar, on the 3D tab."""
        try:
            if not hasattr(self, "view3d"):
                self.status_label.setText("The 3D editor is not ready yet.")
                return
            doc = None
            if getattr(self, "docs", None):
                doc = self.docs[self.current_doc]
            if doc is None or getattr(doc, "kind", "image") != "3d":
                self._open_object_editor()
            self.center_stack.setCurrentWidget(self.view3d)
            self.view3d.workbench_combo.setCurrentText(workbench)
            command() if callable(command) else getattr(self.view3d, command)()
        except Exception as exc:
            self.status_label.setText(f"The 3D command did not run: {exc}")

    def open_object_editor(self):
        """Open the 3D object editor in a new tab."""
        return self._open_object_editor()

    def _open_video_editor(self, project=None, path=None):
        """Open the video studio in a new tab, with no file dialog first."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return None
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc(640, 480)
        doc.kind = "video"
        project = project if project is not None else VideoProject()
        if project.title in ("", "Untitled Video"):
            count = sum(1 for d in self.docs
                        if getattr(d, "kind", "image") == "video") + 1
            project.title = f"Video {count}"
        doc.video_project = project
        doc.doc_name = project.title
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.setTabText(index, doc.title())
        self._set_video_menus(True)
        if path:
            self.video_workspace.open_videos([path])
        self.status_label.setText(
            "Video tab. Add a video, add a picture, or record the screen. "
            "The timeline is under the preview.")
        return self.video_workspace

    # ---------- shared media, brand and studio tools ----------
    def _save_media(self):
        save_media_list(getattr(self, "media_files", []))

    def _remember_media(self, path):
        """Put a file at the top of the shared media bin."""
        if not path:
            return
        path = os.path.abspath(str(path))
        files = [p for p in getattr(self, "media_files", []) if p != path]
        files.insert(0, path)
        self.media_files = files[:80]
        self._save_media()

    def _forget_media(self, path):
        try:
            path = os.path.abspath(str(path))
        except Exception:
            return
        self.media_files = [p for p in getattr(self, "media_files", []) if p != path]
        self._save_media()

    def _open_image_tab(self, path):
        """Open a picture in a new image tab."""
        try:
            self.add_tab()
            self.engine.load_base_image(path)
            self.engine.params = dict(DEFAULT_PARAMS)
            self._doc_name = os.path.basename(path)
            self.history = []
            self.redo_stack = []
            self.canvas._clear_path()
            self._push_history()
            self._sync_controls()
            self.refresh_layer_list()
            self.after_selection_change()
            self.update_preview()
            self.canvas.fit_to_window()
            self._remember_media(path)
            self._sync_tab_name()
            self.status_label.setText(f"Opened {os.path.basename(path)} in a new tab.")
        except Exception as exc:
            QMessageBox.critical(self, "Open Picture", f"Could not open the file:\n{exc}")

    def _open_media_path(self, path):
        """Open any media file in the editor that fits it."""
        if not path or not os.path.isfile(path):
            return False
        kind = media_kind(path)
        self._remember_media(path)
        if kind == "video":
            return bool(self._open_video_editor(path=path))
        if kind == "video-project":
            try:
                project = VideoProject.load(path)
            except Exception as exc:
                QMessageBox.critical(self, "Open Video Project", f"Could not open:\n{exc}")
                return False
            return bool(self._open_video_editor(project=project))
        if kind == "audio":
            return self._open_audio_editor(path) is not None
        if kind == "project":
            self._load_project_file(path)
            return True
        if kind == "image":
            self._open_image_tab(path)
            return True
        QMessageBox.information(self, "Open File", "There is no editor for this file type.")
        return False

    def _add_media_to_video(self, path):
        if getattr(self, "_doc_kind", "image") != "video":
            self._open_video_editor()
        added = self.video_workspace.add_media(path)
        if added and media_kind(str(path)) == "video":
            self._open_new_video_sound_tabs([path])
        return added

    def _add_media_as_layer(self, path):
        if getattr(self, "_doc_kind", "image") != "image":
            self._open_image_tab(path)
            return True
        try:
            self._push_history()
            self.engine.add_image_layer(path)
            self.refresh_layer_list()
            self.update_preview()
            self._remember_media(path)
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Add Layer", f"Could not add the picture:\n{exc}")
            return False

    def open_media_bin(self):
        MediaBinDialog(self, self).exec()

    def _brand_for_studio(self):
        """The brand that the templates, thumbnails and videos use now."""
        return brand_in_use(getattr(self, "brand", None))

    def _brand_current_has_content(self):
        """True when the shown tab has something that can be exported."""
        kind = getattr(self, "_doc_kind", "image")
        if kind == "image":
            engine = getattr(self, "engine", None)
            layers = getattr(engine, "layers", None) or []
            if not layers or not getattr(engine, "canvas_size", None):
                return False
            name = str(getattr(self, "_doc_name", "") or "")
            return not (len(layers) <= 1 and not getattr(self, "_dirty", False)
                        and name.startswith("Untitled"))
        if kind == "video":
            workspace = getattr(self, "video_workspace", None)
            project = getattr(workspace, "project", None) if workspace else None
            try:
                return bool(project is not None and project.has_content())
            except Exception:
                return False
        if kind == "audio":
            editor = getattr(self, "audio_editor", None)
            data = getattr(editor, "data", None) if editor is not None else None
            try:
                return bool(data is not None and len(data) > 0)
            except Exception:
                return False
        if kind == "3d":
            view = getattr(self, "view3d", None)
            scene = getattr(view, "scene", None) if view is not None else None
            return bool(scene is not None and getattr(scene, "objects", None))
        return False

    def _brand_social_pack_ready(self):
        """True when an image tab has a picture for the social pack."""
        return (getattr(self, "_doc_kind", "image") == "image"
                and self._brand_current_has_content())

    def _update_brand_export_actions(self):
        """Show the Brand Kit exports only when there is something to export."""
        actions = getattr(self, "_brand_export_actions", None) or []
        if not actions:
            return
        ready = self._brand_current_has_content()
        social = getattr(self, "_brand_social_pack_action", None)
        social_ready = self._brand_social_pack_ready()
        for action in actions:
            action.setVisible(bool(social_ready if action is social else ready))
        menu = getattr(self, "m_brand", None)
        if menu is not None:
            self._tidy_menu_separators(menu)

    def _brand_menu_title(self, on=None):
        """The Brand Kit menu label, which shows whether the kit is on."""
        if on is None:
            on = bool(getattr(self, "brand", {}).get("enabled", True))
        return "&Brand Kit: On" if on else "&Brand Kit: Off"

    def _sync_brand_toggle(self):
        """Make the Brand Kit menu label and tick match the saved choice."""
        on = bool(self.brand.get("enabled", True))
        action = getattr(self, "brand_toggle_action", None)
        if action is not None:
            action.blockSignals(True)
            action.setChecked(on)
            action.blockSignals(False)
        menu = getattr(self, "m_brand", None)
        if menu is not None:
            menu.setTitle(self._brand_menu_title(on))

    def _refresh_brand_views(self):
        """Draw the open video frame again, with or without the brand."""
        if getattr(self, "_doc_kind", "") != "video":
            return
        workspace = getattr(self, "video_workspace", None)
        if (workspace is not None
                and getattr(workspace, "project", None) is not None):
            try:
                workspace.update_preview()
            except Exception:
                pass

    def _apply_brand(self, brand):
        """Save a brand kit and keep it. The old kit stays if the write fails."""
        old = self.brand
        self.brand = brand
        if save_brand_kit(self.brand):
            self._sync_brand_toggle()
            self._refresh_brand_views()
            on = bool(self.brand.get("enabled", True))
            self.status_label.setText(
                "Brand kit saved. It is on." if on
                else "Brand kit saved. It is off.")
            return True
        self.brand = old
        self._sync_brand_toggle()
        self.status_label.setText("The brand kit could not be written.")
        return False

    def _set_brand_enabled(self, on):
        """Turn the brand kit on or off from the Brand Kit menu."""
        brand = dict(self.brand)
        brand["enabled"] = bool(on)
        if self._apply_brand(brand):
            self.status_label.setText(
                "The brand kit is on." if on else "The brand kit is off.")

    def open_brand_kit(self):
        dialog = BrandKitDialog(self.brand, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if self._apply_brand(dialog.values()):
            # Keep the active channel profile in step with its brand kit.
            try:
                data = creator.normalise_profiles(self.profiles)
                index = int(data["active"])
                data["profiles"][index] = creator.profile_from_brand(
                    self.brand, data["profiles"][index])
                self.profiles = data
                self._save_profiles()
                self._refresh_profile_menu()
            except Exception as exc:
                omp_support.log_error("Sync channel profile", exc)

    # ---------- channel profiles ----------------------------------------
    def _save_profiles(self):
        try:
            self.profiles = creator.save_profiles(self.profiles,
                                                  self.profiles_path)
            return True
        except Exception as exc:
            omp_support.log_error("Save channel profiles", exc)
            self.status_label.setText("The channel profiles could not be written.")
            return False

    def _profile_export_folder(self):
        """The default export folder of the active channel."""
        try:
            profile = creator.active_profile(self.profiles)
        except Exception:
            return data_subfolder("exports")
        folder = os.path.expanduser(str(profile.get("export_folder") or "").strip())
        return folder or data_subfolder("exports")

    def _refresh_profile_menu(self):
        """Tick the active channel in the Brand Kit menu."""
        menu = getattr(self, "_profile_switch_menu", None)
        if menu is None:
            return
        menu.clear()
        try:
            data = creator.normalise_profiles(self.profiles)
        except Exception:
            return
        active_key = data["profiles"][int(data["active"])].get("key")
        for profile in data["profiles"]:
            act = QAction(str(profile.get("name") or "Channel"), self)
            act.setCheckable(True)
            act.setChecked(profile.get("key") == active_key)
            act.triggered.connect(
                lambda checked=False, key=profile.get("key"):
                    self.switch_channel_profile(key))
            menu.addAction(act)
        menu.addSeparator()
        manage = menu.addAction("Manage Channel Profiles...")
        manage.triggered.connect(self.open_channel_profiles)

    def open_channel_profiles(self):
        """Edit the channel profiles and use the active one at once."""
        dialog = creator.ChannelProfilesDialog(self.profiles, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        self.profiles = dialog.values()
        self._save_profiles()
        profile = creator.active_profile(self.profiles)
        brand = creator.brand_from_profile(
            profile, enabled=bool(self.brand.get("enabled", True)))
        self._apply_brand(brand)
        self._refresh_profile_menu()
        self.status_label.setText(
            "Channel profile: %s. Templates, captions, thumbnails and exports "
            "use this look." % (profile.get("name") or "Channel"))
        return True

    def switch_channel_profile(self, key):
        """Make one channel active and apply its look to every studio."""
        try:
            data = creator.normalise_profiles(self.profiles)
            old = creator.active_profile(data)
            old_index = creator.find_profile(data, old.get("key"))
            if old_index >= 0:
                data["profiles"][old_index] = creator.profile_from_brand(
                    self.brand, data["profiles"][old_index])
            new_data, brand = creator.switch_profile(data, key)
            if new_data is None or brand is None:
                return False
            brand["enabled"] = bool(self.brand.get("enabled", True))
            self.profiles = new_data
            self._save_profiles()
            self._apply_brand(brand)
            self._refresh_profile_menu()
            profile = creator.active_profile(self.profiles)
            self.status_label.setText(
                "Channel profile: %s. Templates, captions, thumbnails and "
                "exports use this look." % (profile.get("name") or "Channel"))
            return True
        except Exception as exc:
            omp_support.log_error("Switch channel profile", exc)
            return False

    # ---------- creator starter templates ---------------------------------
    def open_starter_template(self, key):
        """Open a ready-made starter with its frame, rows and text in place."""
        brand = self._brand_for_studio()
        profile = creator.active_profile(self.profiles)
        recipe = creator.starter_recipe(key, brand, profile)
        for field in ("primary", "accent", "background", "font", "handle"):
            if brand.get(field) not in (None, "", []):
                recipe[field] = brand.get(field)
        kind = recipe.get("kind")
        if kind == "video":
            project = VideoProject(int(recipe["width"]),
                                   int(recipe["height"]),
                                   float(recipe.get("fps", 30.0)))
            project.title = str(recipe.get("title") or recipe.get("name")
                                or "Video")
            project.genre = str(recipe.get("genre") or "normal")
            project.target_seconds = float(recipe.get("target_seconds") or 0.0)
            project.audio_rows = int(recipe.get("audio_rows") or 1)
            project.overlay_rows = int(recipe.get("overlay_rows") or 1)
            project.row_names = dict(recipe.get("row_names") or {})
            accent_hex = color_to_hex(brand.get("accent"), "#facc15")
            for cap in recipe.get("captions") or []:
                look = None
                if cap.get("style") == "caption":
                    look = creator.caption_style_look("bold_pop", accent_hex)
                project.add_caption(cap.get("text", ""),
                                    cap.get("start", 0.0),
                                    cap.get("end", 2.5),
                                    cap.get("style", "caption"), 100, look)
            self._open_video_editor(project=project)
            try:
                self.docs[self.current_doc].dirty = True
                self._dirty = True
                self.video_workspace.refresh()
                self._sync_tab_name()
            except Exception:
                pass
            self.status_label.setText(
                "%s starter: %d x %d, %d text item(s), %d audio row(s). "
                "Add the clips and sound to the timeline." %
                (recipe.get("name") or "Video", project.width,
                 project.height, len(project.captions), project.audio_rows))
            return project
        if kind == "picture":
            rgba = creator.build_starter_picture(recipe)
            name = "%s Starter" % (recipe.get("name") or "Picture")
            self._new_picture_tab(rgba, name)
            self.status_label.setText(
                "%s made at %d x %d in a picture tab. Add your picture "
                "under the text layer." %
                (name, recipe["width"], recipe["height"]))
            return rgba
        if kind == "carousel":
            slides = creator.build_carousel_slides(brand, profile)
            for slide in slides:
                self._new_picture_tab(slide["rgba"], slide["name"])
            self.status_label.setText(
                "Carousel starter: %d square slides in their own tabs." %
                len(slides))
            return slides
        return None

    def open_sound_effect_tab(self, key="whoosh"):
        """Open one built-in sound effect in a new audio tab."""
        label = dict(creator.sound_effect_names()).get(
            str(key), str(key).title())
        sound = creator.make_sound_effect(key, 44100)
        editor = self._open_audio_editor(label=label)
        if editor is None:
            return None
        editor.load_data(sound, 44100, None, label)
        self.status_label.setText(
            "%s sound effect in a sound tab. Drag on the wave to edit it."
            % label)
        return editor

    def make_brand_sheet(self):
        """Put a brand sheet picture in a new tab."""
        brand = self._brand_for_studio()
        sheet = build_brand_sheet(brand, 1600, 1000)
        rgba = np.asarray(sheet.convert("RGBA"), np.float32) / 255.0
        name = (str(self.brand.get("studio") or "Brand").strip() or "Brand") + " Sheet"
        self._new_picture_tab(rgba, name)
        self.status_label.setText(
            "Brand sheet made in a picture tab. It shows the colours, the hex "
            "codes, the font and the contrast notes.")

    def make_brand_logo(self):
        """Put a logo mark from the studio initials in a new tab."""
        mark = build_brand_logo_mark(self._brand_for_studio(), 1024)
        rgba = np.asarray(mark, np.float32) / 255.0
        self._new_picture_tab(rgba, "Logo Mark")
        self.status_label.setText(
            "Logo mark made in a picture tab. It uses the studio initials and "
            "the brand colours.")

    def copy_brand_colours(self):
        """Copy the brand hex codes as text."""
        brand = self.brand if isinstance(self.brand, dict) else DEFAULT_BRAND
        text = "  ".join(
            f"{label}: {rgb_to_hex(brand_colour(brand, key)).upper()}"
            for label, key in (("Primary", "primary"), ("Accent", "accent"),
                               ("Background", "background")))
        QApplication.clipboard().setText(text)
        self.status_label.setText("Brand colours copied: " + text + ".")

    def export_brand_kit(self):
        """Write the brand kit to a JSON file."""
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Brand Kit",
            os.path.join(data_subfolder("config"), "brand-kit.json"),
            "Brand kit (*.json)")
        if not path:
            return
        if save_brand_kit(self.brand, path):
            self.status_label.setText(
                "Brand kit exported to " + os.path.basename(path) + ".")
        else:
            QMessageBox.critical(self, "Export Brand Kit",
                                 "The brand kit file could not be written.")

    def import_brand_kit(self):
        """Read a brand kit from a JSON file and make it the live kit."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Brand Kit", data_subfolder("config"),
            "Brand kit (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                found = json.load(handle)
            if not isinstance(found, dict):
                raise ValueError("The file does not hold a brand kit.")
        except Exception as exc:
            QMessageBox.critical(self, "Import Brand Kit",
                                 f"The brand kit could not be read:\n{exc}")
            return
        brand = load_brand_kit(path)
        if self._apply_brand(brand):
            self.status_label.setText(
                "Brand kit imported. It is on." if brand.get("enabled", True)
                else "Brand kit imported. It is off.")

    def reset_brand_kit(self):
        """Put the brand kit back to the starting values."""
        answer = QMessageBox.question(
            self, "Reset Brand Kit",
            "Put the brand kit back to the starting values?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self._apply_brand(copy.deepcopy(DEFAULT_BRAND)):
            self.status_label.setText("Brand kit reset to the starting values.")

    def use_brand_preset(self, name):
        """Change the kit to a starter kit: colours, fonts and voice."""
        wanted = str(name or "").lower()
        if wanted not in [label.lower() for label, _preset in BRAND_PRESETS]:
            self.status_label.setText("That starter kit was not found.")
            return False
        brand = brand_with_preset(self.brand, name)
        if self._apply_brand(brand):
            self.status_label.setText(
                f"Brand kit changed to the {name} starter kit.")
            return True
        return False

    def make_brand_card(self):
        """Put a contact card picture in a new tab."""
        card = build_brand_card(self._brand_for_studio(), 1200, 630)
        rgba = np.asarray(card.convert("RGBA"), np.float32) / 255.0
        self._new_picture_tab(rgba, "Brand Card")
        self.status_label.setText(
            "Brand card made in a picture tab. It shows the logo, name, "
            "tagline, handle and website.")

    def make_brand_pattern(self):
        """Put a tiled brand pattern picture in a new tab."""
        pattern = build_brand_pattern(self._brand_for_studio(), 1600, 1000)
        rgba = np.asarray(pattern.convert("RGBA"), np.float32) / 255.0
        self._new_picture_tab(rgba, "Brand Pattern")
        self.status_label.setText(
            "Brand pattern made in a picture tab. Use it as a backdrop.")

    def make_brand_gradient(self):
        """Put a brand gradient picture in a new tab."""
        gradient = build_brand_gradient(self._brand_for_studio(), 1600, 1000,
                                        "Diagonal")
        rgba = np.asarray(gradient.convert("RGBA"), np.float32) / 255.0
        self._new_picture_tab(rgba, "Brand Gradient")
        self.status_label.setText(
            "Brand gradient made in a picture tab. It blends the primary "
            "and accent colours.")

    def copy_brand_voice(self):
        """Copy the default brand words as text."""
        brand = self.brand if isinstance(self.brand, dict) else DEFAULT_BRAND
        voice = brand_voice(brand)
        text = voice["caption"] or voice["title"]
        QApplication.clipboard().setText(text)
        self.status_label.setText("Brand voice copied: " + text + ".")

    def apply_brand_watermark(self, *_args):
        """Add the brand watermark as its own layer on the open picture."""
        if not self.engine.layers or not self.engine.canvas_size:
            self.status_label.setText("Open a picture first.")
            return False
        width, height = self.engine.canvas_size
        brand = self._brand_for_studio()
        overlay = watermark_overlay_rgba(
            width, height, brand, brand.get("watermark_preset"))
        if float(np.asarray(overlay)[:, :, 3].max()) <= 0.0:
            self.status_label.setText(
                "The watermark is empty. Add a handle or a logo to the kit.")
            return False
        self._push_history()
        self.engine.layers.append(Layer("Brand Watermark", overlay))
        self.engine.active_layer_idx = len(self.engine.layers) - 1
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText(
            "Brand watermark added as a layer. Move it or lower its opacity "
            "like any layer.")
        return True

    def batch_watermark(self, folder=None, output_folder=None, *_args):
        """Put the watermark on every picture in a folder."""
        picked = not isinstance(folder, str) or not folder
        if picked:
            folder = QFileDialog.getExistingDirectory(
                self, "Where are the pictures", data_subfolder("exports"))
        if not isinstance(folder, str) or not folder:
            return []
        brand = self._brand_for_studio()
        out_folder = (output_folder if isinstance(output_folder, str)
                      and output_folder else None)
        written = batch_watermark_folder(
            folder, out_folder, brand, brand.get("watermark_preset"))
        shown = out_folder or os.path.join(folder, "watermarked")
        self.status_label.setText(
            f"Watermarked {len(written)} picture(s) in "
            f"{os.path.basename(shown)}.")
        if picked:
            QMessageBox.information(
                self, "Batch Watermark",
                f"Watermarked {len(written)} picture(s).\n\nFolder: {shown}")
        return written

    def palette_from_picture(self, path=None, *_args):
        """Take the brand colours from a picture file or the open picture."""
        picture = None
        if isinstance(path, (str, os.PathLike)) and str(path):
            try:
                picture = Image.open(path)
            except Exception as exc:
                self.status_label.setText(
                    f"The picture could not be opened: {exc}")
                return False
        elif self.engine.layers and self.engine.canvas_size:
            picture = self._picture_for_create()
        else:
            chosen, _ = QFileDialog.getOpenFileName(
                self, "Pick a Picture", "",
                "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;All Files (*)")
            if not chosen:
                return False
            try:
                picture = Image.open(chosen)
            except Exception as exc:
                self.status_label.setText(
                    f"The picture could not be opened: {exc}")
                return False
        if picture is None:
            self.status_label.setText("Open a picture or pick a picture file first.")
            return False
        try:
            colours = palette_from_image(picture)
            chosen_colours = palette_to_brand(colours)
        except Exception as exc:
            self.status_label.setText(
                f"The colours could not be read: {exc}")
            return False
        brand = dict(self.brand if isinstance(self.brand, dict)
                     else DEFAULT_BRAND)
        brand.update(chosen_colours)
        if self._apply_brand(brand):
            text = "  ".join(
                f"{label}: {rgb_to_hex(brand_colour(brand, key)).upper()}"
                for label, key in (("Primary", "primary"),
                                   ("Accent", "accent"),
                                   ("Background", "background")))
            self.status_label.setText(
                "Brand colours taken from the picture: " + text + ".")
            return True
        return False

    def open_colour_blind(self, *_args):
        """Show the brand sheet under each colour vision type."""
        dialog = ColourBlindDialog(self._brand_for_studio(), self)
        dialog.exec()

    def open_brand_check(self, *_args):
        """Show a short brand check for the kit and the open picture."""
        image = self._picture_for_create() if self.engine.layers else None
        brand = self.brand if isinstance(self.brand, dict) else DEFAULT_BRAND
        dialog = BrandCheckDialog(brand, image, self)
        dialog.exec()

    def make_brand_intro_outro(self, folder=None, *_args):
        """Write a brand intro and outro, and add them to a video tab."""
        if not isinstance(folder, str) or not folder:
            folder = data_subfolder("exports")
        os.makedirs(folder, exist_ok=True)
        brand = self._brand_for_studio()
        workspace = getattr(self, "video_workspace", None)
        project = (getattr(workspace, "project", None)
                   if getattr(self, "_doc_kind", "") == "video" else None)
        width = int(getattr(project, "width", 1920) or 1920) if project is not None else 1920
        height = int(getattr(project, "height", 1080) or 1080) if project is not None else 1080
        intro = build_brand_title_card(brand, width, height, "intro")
        outro = build_brand_title_card(brand, width, height, "outro")
        intro_path = os.path.join(folder, "brand-intro.png")
        outro_path = os.path.join(folder, "brand-outro.png")
        intro.save(intro_path)
        outro.save(outro_path)
        added = False
        if project is not None:
            seconds = 2.0
            frames = max(1, int(round(seconds * float(project.fps or 30.0))))
            try:
                if not any(same_media_path(c.path, intro_path)
                           for c in project.clips):
                    for clip in list(project.clips) + list(project.overlays):
                        clip.start = int(clip.start) + frames
                    for cap in project.captions:
                        cap["start"] = float(cap.get("start", 0)) + seconds
                        cap["end"] = float(cap.get("end", 0)) + seconds
                    for item in project.audio_clips:
                        if item.get("start") is not None:
                            item["start"] = float(item.get("start") or 0) + seconds
                    project.add_image_clip(intro_path, seconds, "main", start=0)
                    added = True
                if not any(same_media_path(c.path, outro_path)
                           for c in project.clips):
                    project.add_image_clip(outro_path, seconds, "main",
                                           start=project.end_frame())
                    added = True
                project.touch()
                if added:
                    self._dirty = True
                if workspace is not None:
                    try:
                        workspace.refresh()
                    except Exception:
                        pass
            except Exception as exc:
                self.status_label.setText(
                    "The intro and outro files were written, but the "
                    f"timeline did not change: {exc}")
                return [intro_path, outro_path]
        if added:
            self.status_label.setText(
                "Brand intro and outro made and added to the video timeline.")
        else:
            self.status_label.setText(
                "Brand intro and outro pictures written to " + folder + ".")
        return [intro_path, outro_path]

    def export_brand_icons(self, folder=None, *_args):
        """Write the logo mark as PNG app icons and a Windows ICO."""
        picked = not isinstance(folder, str) or not folder
        if picked:
            folder = QFileDialog.getExistingDirectory(
                self, "Where to put the app icons", data_subfolder("exports"))
        if not isinstance(folder, str) or not folder:
            return []
        try:
            paths = build_brand_icon_pack(self._brand_for_studio(), folder)
        except Exception as exc:
            QMessageBox.critical(self, "Export App Icons",
                                 f"The icons were not written:\n{exc}")
            return []
        self.status_label.setText(
            f"App icons written: {len(paths)} file(s) in "
            f"{os.path.basename(folder)}.")
        return paths

    # ---------- creation studios ----------
    def _picture_for_create(self):
        """The open picture as a PIL image, or None."""
        try:
            rgba = self.engine.render_rgba(preview_scale=1.0)
            if rgba is None:
                return None
            array = np.asarray(rgba, np.uint8)
            if array.ndim != 3 or array.shape[2] != 4:
                return None
            return Image.fromarray(array, "RGBA")
        except Exception:
            return None

    def _new_picture_tab(self, rgba, name="Picture"):
        """Put a finished picture in a new tab, with its own history."""
        array = np.asarray(rgba, np.float32)
        if array.ndim == 2:
            array = np.dstack([array, array, array,
                               np.ones_like(array)])
        if array.shape[2] == 3:
            array = np.dstack([array, np.ones(array.shape[:2], np.float32)])
        height, width = array.shape[:2]
        self.add_tab()
        self._make_new_document(width, height)
        self.engine.layers = [Layer("Background",
                                    np.ascontiguousarray(array, np.float32))]
        self.engine.active_layer_idx = 0
        self._doc_name = name or "Picture"
        self._dirty = True
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview()
        self.canvas.fit_to_window()
        self.docs[self.current_doc] = self._capture_doc()
        self._sync_tab_name()
        self._update_title()
        return self.engine.layers[0]

    def _add_plan_text_layers(self, plan):
        """Add the words of a layout as editable text layers in a group."""
        items = create_image.plan_texts(plan)
        if not items:
            return 0
        group = self.engine.add_group("Copy")
        for item in items:
            x, y = item["xy"]
            self.engine.add_text_layer(item["text"], item["fill"],
                                       int(item["size"]), (int(x), int(y)),
                                       item["font"])
            self.engine.layers[-1].group = group
        self.refresh_layer_list()
        self.update_preview()
        return len(items)

    def open_layout_studio(self):
        """A page of words and a picture, with editable text and an SVG."""
        dialog = create_image.LayoutStudioDialog(self._brand_for_studio(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        try:
            plan = create_image.make_layout_plan(spec)
            picture = self._picture_for_create() if spec["has_image"] else None
            rgba = create_image.draw_layout(plan, picture,
                                           background_only=spec["editable"])
        except Exception as exc:
            QMessageBox.critical(self, "Layout Studio",
                                 f"The page was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, spec["title"] or "Layout")
        if spec["editable"]:
            self._add_plan_text_layers(plan)
            self._dirty = True
            self.docs[self.current_doc] = self._capture_doc()
        if spec["save_svg"]:
            base = re.sub(r"[^A-Za-z0-9._-]+", "_",
                          spec["title"] or "layout") or "layout"
            path, _ = QFileDialog.getSaveFileName(
                self, "Save the Page as SVG", base + ".svg",
                "Scalable Vector Graphic (*.svg)")
            if path:
                if not path.lower().endswith(".svg"):
                    path += ".svg"
                try:
                    with open(path, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(create_image.layout_svg(plan, picture))
                    self.status_label.setText(
                        f"Layout made, {len(create_image.plan_texts(plan))} "
                        f"editable lines. SVG saved to {path}")
                except Exception as exc:
                    QMessageBox.critical(self, "Layout Studio",
                                         f"The SVG was not written:\n{exc}")
        self.status_label.setText(
            "Layout made. Double-click a text layer to change its words.")

    def open_mockup_studio(self):
        """Put the open picture in a device or print frame."""
        dialog = create_image.MockupStudioDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        picture = self._picture_for_create()
        if picture is None:
            QMessageBox.information(self, "Mockup Studio",
                                    "Open a picture first.")
            return
        try:
            rgba = create_image.build_mockup(
                spec["kind"], picture, spec["width"], spec["height"],
                spec["bg"], spec["shadow"], spec["label"],
                self._brand_for_studio().get("accent") or (37, 99, 235))
        except Exception as exc:
            QMessageBox.critical(self, "Mockup Studio",
                                 f"The mockup was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, spec["kind"] + " Mockup")
        if spec.get("html") and spec["kind"] == "App screen":
            path, _ = QFileDialog.getSaveFileName(
                self, "Save the Web Page", "screen.html",
                "Web Page (*.html)")
            if path:
                if not path.lower().endswith((".html", ".htm")):
                    path += ".html"
                try:
                    with open(path, "w", encoding="utf-8",
                              newline="\n") as fh:
                        fh.write(create_image.build_mockup_html(
                            spec, picture, self._brand_for_studio()))
                    self._remember_media(path)
                    self.status_label.setText(
                        f"{spec['kind']} mockup made, and a web page at {path}")
                    return
                except Exception as exc:
                    QMessageBox.critical(self, "Mockup Studio",
                                         f"The web page was not written:\n{exc}")
        self.status_label.setText(
            f"{spec['kind']} mockup made. Save it with File > Export As.")

    def open_comic_studio(self):
        """A page of empty comic panels."""
        dialog = create_image.ComicStudioDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        try:
            rgba, panels = create_image.build_comic(
                spec["width"], spec["height"], spec["rows"], spec["cols"],
                spec["gutter"], spec["border"],
                caption=spec["caption"], bubble=spec["bubble"])
        except Exception as exc:
            QMessageBox.critical(self, "Comic Studio",
                                 f"The page was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, "Comic Page")
        self.status_label.setText(
            f"Comic page with {len(panels)} panels. Put pictures on it as "
            "layers, then add words with the Text tool.")

    def _brand_palette(self):
        accent = tuple(self._brand_for_studio().get("accent")
                       or (250, 204, 21))
        base = [(18, 18, 20), (245, 245, 245), accent,
                create_image._mix(accent, (18, 18, 20), 0.35),
                create_image._mix(accent, (245, 245, 245), 0.55),
                create_image._mix(accent, (18, 18, 20), 0.70)]
        return base

    def open_pixel_studio(self):
        """A pixel canvas, or the open picture as pixel art."""
        names = list(create_image.PALETTES) + ["Brand colours"]
        dialog = create_image.PixelArtStudioDialog(names, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        width, height = spec["width"], spec["height"]
        palette = None
        if spec["palette"] == "Brand colours":
            palette = self._brand_palette()
        elif spec["palette"]:
            palette = create_image.PALETTES.get(spec["palette"])
        if spec["source"] == "picture":
            picture = self._picture_for_create()
            if picture is None:
                QMessageBox.information(self, "Pixel Art Studio",
                                        "Open a picture first.")
                return
            colours = len(palette) if palette else 24
            rgba = create_image.pixelate(picture, width, height,
                                         colours=colours,
                                         dither=spec["dither"])
            if palette:
                quant = create_image.quantize_to_palette(rgba, palette)
                rgba = np.asarray(quant, np.float32) / 255.0
            name = "Pixel Art"
        else:
            rgba = create_image.blank_rgba(width, height, (255, 255, 255, 255))
            name = "Pixel Canvas"
        self._new_picture_tab(rgba, name)
        self.canvas.show_pixel_grid = True
        if getattr(self, "docs", None):
            self.docs[self.current_doc].pixel_grid = True
        if hasattr(self, "pixel_grid_action"):
            self.pixel_grid_action.setChecked(True)
        zoom = max(2.0, min(18.0, 720.0 / max(1, max(width, height))))
        self.canvas.set_zoom(zoom, fit=False)
        self.canvas.update()
        self.status_label.setText(
            f"{name}: {width} x {height} pixels at {zoom:.0f}x zoom. "
            "Paint with a hard brush, then export as PNG.")

    def open_sprite_sheet(self):
        """Lay the visible layers out as animation frames."""
        dialog = create_image.SpriteSheetDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        frames = [layer.rgba for layer in self.engine.layers
                  if layer.visible and layer.adjust is None]
        if not frames:
            QMessageBox.information(self, "Sprite Sheet",
                                    "There are no visible layers to use.")
            return
        try:
            rgba, columns, rows = create_image.make_sprite_sheet(
                frames, spec["cell_w"], spec["cell_h"], spec["columns"],
                spec["bg"], spec["labels"])
        except Exception as exc:
            QMessageBox.critical(self, "Sprite Sheet",
                                 f"The sheet was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, "Sprite Sheet")
        self.status_label.setText(
            f"Sprite sheet: {len(frames)} frames in {columns} x {rows} "
            "cells. Export it as PNG.")

    def open_tile_set(self):
        """Cut the open picture into tiles, with a JSON manifest."""
        dialog = create_image.TileSetDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        picture = self._picture_for_create()
        if picture is None:
            QMessageBox.information(self, "Tile Set",
                                    "Open a picture first.")
            return
        try:
            tiles, columns, rows = create_image.tile_set(
                create_image.to_rgba_float(picture), spec["tile_w"],
                spec["tile_h"])
        except Exception as exc:
            QMessageBox.critical(self, "Tile Set",
                                 f"The tiles were not made:\n{exc}")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Where to put the tile set", data_subfolder("exports"))
        if not folder:
            return
        written = []
        try:
            sheet = os.path.join(folder, "tileset.png")
            picture.save(sheet)
            written.append(sheet)
            manifest = os.path.join(folder, "tileset.json")
            with open(manifest, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(create_image.tile_manifest(
                    "tileset.png", spec["tile_w"], spec["tile_h"],
                    columns, rows, tiles,
                    "tiles" if spec["each"] else None))
            written.append(manifest)
            if spec["each"]:
                tile_dir = os.path.join(folder, "tiles")
                os.makedirs(tile_dir, exist_ok=True)
                for item in tiles:
                    if item["empty"] and not spec["keep_empty"]:
                        continue
                    array = np.clip(item["rgba"] * 255.0, 0, 255).astype(np.uint8)
                    Image.fromarray(array, "RGBA").save(
                        os.path.join(tile_dir,
                                     "tile_%03d.png" % item["index"]))
                written.append(tile_dir)
        except Exception as exc:
            QMessageBox.critical(self, "Tile Set",
                                 f"The files were not written:\n{exc}")
            return
        self._remember_media(written[0])
        self.status_label.setText(
            f"Tile set written: {columns} x {rows} tiles of "
            f"{spec['tile_w']} x {spec['tile_h']} px in {folder}")
        QMessageBox.information(
            self, "Tile Set",
            "Wrote tileset.png and tileset.json, and %d tile files.\n\n"
            "A game engine can read the JSON list." %
            (len(tiles) if spec["each"] else 0))

    def open_pattern_maker(self):
        """A counted chart for cross-stitch or beads, with a legend."""
        dialog = create_image.PatternMakerDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        picture = self._picture_for_create()
        if picture is None:
            QMessageBox.information(self, "Pattern Maker",
                                    "Open a picture first.")
            return
        try:
            grid, palette = create_image.photo_to_chart(
                create_image.to_rgba_float(picture), spec["stitches"],
                spec["colours"], spec["dmc"])
            chart, size = create_image.render_chart(
                grid, palette, spec["cell"], "Stitch chart",
                spec["symbols"])
            text = create_image.chart_text(grid, palette)
        except Exception as exc:
            QMessageBox.critical(self, "Pattern Maker",
                                 f"The chart was not made:\n{exc}")
            return
        if spec["text"]:
            folder = QFileDialog.getExistingDirectory(
                self, "Where to put the chart and the legend",
                data_subfolder("exports"))
            if folder:
                try:
                    Image.fromarray(
                        np.clip(chart * 255.0, 0, 255).astype(np.uint8),
                        "RGBA").save(os.path.join(folder, "stitch_chart.png"))
                    with open(os.path.join(folder, "stitch_chart.txt"), "w",
                              encoding="utf-8", newline="\n") as fh:
                        fh.write(text)
                    self._remember_media(os.path.join(folder,
                                                      "stitch_chart.png"))
                except Exception as exc:
                    QMessageBox.critical(self, "Pattern Maker",
                                         f"The files were not written:\n{exc}")
        self._new_picture_tab(chart, "Stitch Chart")
        self.status_label.setText(
            f"Chart made: {size[0]} x {size[1]} stitches, "
            f"{len(palette)} colours. The legend is on the chart.")

    def open_pattern_lab(self):
        """A pattern from a rule, with a seed."""
        dialog = create_image.ProceduralDialog(self._brand_for_studio(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        try:
            rgba = create_image.procedural(
                spec["kind"], spec["width"], spec["height"],
                spec["colours"], spec["scale"], spec["seed"],
                spec["invert"])
        except Exception as exc:
            QMessageBox.critical(self, "Pattern Lab",
                                 f"The pattern was not made:\n{exc}")
            return
        if spec["place"] == "layer" and getattr(self, "_doc_kind", "") == "image":
            try:
                cw, ch = self.engine.canvas_size or (rgba.shape[1], rgba.shape[0])
                art = create_image.to_pil(rgba).resize((int(cw), int(ch)),
                                                       Image.LANCZOS)
                self._push_history()
                self.engine.add_blank_layer(spec["kind"])
                self.engine.layers[-1].rgba = create_image.to_rgba_float(art)
                touch_layer(self.engine.layers[-1], full=True)
                self.refresh_layer_list()
                self.update_preview()
                self.status_label.setText(
                    f"{spec['kind']} added as a new layer, seed {spec['seed']}.")
                return
            except Exception as exc:
                QMessageBox.critical(self, "Pattern Lab",
                                     f"The layer was not made:\n{exc}")
                return
        self._new_picture_tab(rgba, spec["kind"])
        self.status_label.setText(
            f"{spec['kind']}, seed {spec['seed']}. The same seed makes the "
            "same pattern again.")

    def open_font_maker(self):
        """Draw letters on a grid and save a TrueType font."""
        dialog = create_font.FontMakerDialog(self)
        dialog.exec()
        if getattr(dialog, "path", ""):
            self._remember_media(dialog.path)
            self.status_label.setText(f"Font saved to {dialog.path}")

    def open_code_maker(self):
        """Make a QR code or a barcode and open it in a new picture tab."""
        dialog = create_codes.CodeMakerDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        try:
            if spec["kind"] == "QR code":
                rgba = create_codes.render_qr(
                    spec["data"], spec["size"], spec["fg"], spec["bg"],
                    spec["error"])
                name = "QR Code"
            else:
                rgba = create_codes.render_barcode(
                    spec["kind"], spec["data"], spec["width"],
                    spec["bar_height"], spec["fg"], spec["bg"],
                    spec["show_text"])
                name = spec["kind"] + " Barcode"
        except Exception as exc:
            QMessageBox.critical(self, "QR Code and Barcode Maker",
                                 f"The code was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, name)
        self.status_label.setText(
            f"{name} made: {rgba.shape[1]} x {rgba.shape[0]} px. "
            "Save it with File > Export As.")

    def export_paths_svg(self):
        """Write the Pen tool paths as real SVG curves."""
        paths = [path for path in getattr(self.canvas, "pen_paths", [])
                 if path.get("nodes")]
        if not paths:
            QMessageBox.information(
                self, "Export Paths as SVG",
                "There are no Pen tool paths on this picture. Draw a path "
                "with the Pen tool first, then export it.")
            return
        width, height = self.engine.canvas_size or (1280, 800)
        stroke = "#%02x%02x%02x" % tuple(self.canvas.brush_color)
        parts = ['<?xml version="1.0" encoding="UTF-8"?>',
                 '<svg xmlns="http://www.w3.org/2000/svg" width="%d" '
                 'height="%d" viewBox="0 0 %d %d">' %
                 (width, height, width, height)]
        for path in paths:
            nodes = path["nodes"]
            closed = bool(path.get("closed"))
            data = ["M %.2f,%.2f" % tuple(nodes[0]["p"])]
            count = len(nodes) if closed else len(nodes) - 1
            for index in range(max(0, count)):
                a = nodes[index]
                b = nodes[(index + 1) % len(nodes)]
                c1 = a.get("out") or a["p"]
                c2 = b.get("in") or b["p"]
                data.append("C %.2f,%.2f %.2f,%.2f %.2f,%.2f" %
                            (c1[0], c1[1], c2[0], c2[1], b["p"][0], b["p"][1]))
            if closed:
                data.append("Z")
            parts.append('<path d="%s" fill="none" stroke="%s" '
                         'stroke-width="2" stroke-linecap="round"/>' %
                         (" ".join(data), stroke))
        parts.append("</svg>")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Paths as SVG", "paths.svg",
            "Scalable Vector Graphic (*.svg)")
        if not path:
            return
        if not path.lower().endswith(".svg"):
            path += ".svg"
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(parts) + "\n")
        except Exception as exc:
            QMessageBox.critical(self, "Export Paths as SVG",
                                 f"The file was not written:\n{exc}")
            return
        self._remember_media(path)
        self.status_label.setText(
            f"{len(paths)} pen path(s) written as SVG to {path}")

    # ---------- 3D creation ----------
    def _ensure_3d(self):
        """A 3D tab with a model, or None."""
        if getattr(self, "_doc_kind", "") != "3d":
            self._open_object_editor(None, None)
        if not hasattr(self, "view3d"):
            return None
        return self.view3d.scene

    def open_texture_painter(self):
        """Paint a model and bake colour, normal and height maps."""
        scene = self._ensure_3d()
        if scene is None:
            return
        names = [obj.name for obj in scene.objects]
        if not names:
            QMessageBox.information(self, "Texture Painter",
                                    "Add a shape to the 3D tab first.")
            return
        tris = scene_triangles(scene)
        if not len(tris):
            QMessageBox.information(self, "Texture Painter",
                                    "The model has no triangles to paint.")
            return
        try:
            dialog = create_3d.TexturePainterDialog(
                tris, names, self, getattr(scene, "paint", None))
        except ValueError as exc:
            QMessageBox.information(self, "Texture Painter", str(exc))
            return
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            state = dialog.paint_state()
            old = getattr(scene, "paint", None)
            changed = (old is None and bool(state["painted"].any())) or (
                old is not None
                and (not np.array_equal(old.get("painted"), state["painted"])
                     or not np.array_equal(old.get("layer"), state["layer"])))
            if changed:
                scene.paint = state
                scene.touch()
                self._mark_3d_dirty()
        if not accepted:
            return
        spec = dialog.values()
        colour = create_image.hex_colour(spec["colour"])
        obj = next((item for item in scene.objects
                    if item.name == spec["object"]), None)
        if obj is not None:
            scene.begin()
            obj.color = colour
            scene.touch()
            try:
                self.view3d.refresh()
            except Exception:
                pass
            self._mark_3d_dirty()
        folder = QFileDialog.getExistingDirectory(
            self, "Where to put the texture maps",
            data_subfolder("exports"))
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            maps = create_3d.texture_maps(
                tris, spec["size"], spec["colour"], spec["pattern"],
                spec["scale"], paint=spec.get("paint"))
            written = []
            for name in ("albedo", "normal", "height"):
                written.append(create_3d.save_map(
                    os.path.join(folder, f"texture_{name}.png"), maps[name]))
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Texture Painter",
                                 f"The maps were not baked:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self._remember_media(written[0])
        answer = QMessageBox.question(
            self, "Texture Painter",
            "Wrote the colour, normal and height maps to:\n%s\n\n"
            "Open the colour map in a picture tab?" % folder,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self._new_picture_tab(maps["albedo"], "Texture Colour")
        self.status_label.setText(
            f"Texture maps baked at {spec['size']} px: "
            + ", ".join(os.path.basename(p) for p in written))

    def open_print_prep(self):
        """Slice the 3D model and save G-code."""
        scene = self._ensure_3d()
        if scene is None:
            return
        tris = scene_triangles(scene)
        if not len(tris):
            QMessageBox.information(self, "3D Print Prep",
                                    "Add a shape to the 3D tab first.")
            return
        dialog = create_3d.PrintPrepDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        path, _ = QFileDialog.getSaveFileName(
            self, "Save the G-code", "model.gcode",
            "G-code (*.gcode);;Text File (*.txt)")
        if not path:
            return
        if not path.lower().endswith((".gcode", ".txt")):
            path += ".gcode"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = create_3d.slice_mesh(tris, **spec)
            create_3d.write_gcode(path, result)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "3D Print Prep",
                                 f"The model was not sliced:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self._remember_media(path)
        QMessageBox.information(
            self, "3D Print Prep",
            "G-code saved:\n%s\n\n%d layers, %.1f g of filament, about "
            "%.0f minutes, %d support pillars.\n\nLook at the G-code in a "
            "printer preview before you print." %
            (path, result["layers"], result["filament_g"],
             result["minutes"], result["supports"]))
        self.status_label.setText(
            f"Sliced {result['layers']} layers into {os.path.basename(path)}.")

    def open_world_builder(self):
        """A small scene with light, then a picture or a 3D tab."""
        dialog = create_3d.WorldBuilderDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        objects = create_3d.world_objects(spec["style"], spec["count"],
                                          spec["seed"])
        scene = Scene3D()
        for item in objects:
            obj = Obj3D(item["kind"], item["name"])
            obj.pos = [float(v) for v in item["pos"]]
            obj.size = [max(0.5, float(v)) for v in item["size"]]
            obj.color = item["color"]
            scene.objects.append(obj)
        scene.touch()
        if spec["place"] == "scene":
            self._open_object_editor(scene, spec["style"])
            try:
                self.view3d.fit_view()
            except Exception:
                pass
            self.status_label.setText(
                f"{spec['style']} scene with {len(objects)} objects on the "
                "3D tab. Press Print Prep to print it, or export an STL.")
            return
        parts = []
        for obj in scene.objects:
            for verts, faces, colour in object_draw_parts(obj):
                array = np.asarray(verts, float)[np.asarray(faces)]
                if len(array):
                    parts.append((array, colour))
        try:
            rgba = create_3d.render_world(
                parts, spec["width"], spec["height"],
                sky=create_image.hex_colour(spec["sky"]),
                ground=create_image.hex_colour(spec["ground"]),
                sun_angle=spec["sun"], sun_azimuth=spec["azimuth"],
                yaw=spec["yaw"], pitch=spec["pitch"], distance=260.0,
                target=(0.0, 0.0, 12.0), fog=0.30,
                ground_on=spec["ground_on"])
        except Exception as exc:
            QMessageBox.critical(self, "World Builder",
                                 f"The picture was not made:\n{exc}")
            return
        self._new_picture_tab(rgba, spec["style"] + " World")
        self.status_label.setText(
            f"{spec['style']} world picture made. Save it with File > "
            "Export As.")

    def open_music_studio(self):
        """Open the studio, then the mix opens in a sound tab."""
        audio_editor = getattr(self, "audio_editor", None)
        if audio_editor is not None:
            # One sound at a time: the old sound tab must not play under the
            # Music Studio preview.
            audio_editor.stop()
        dialog = create_audio.MusicStudioDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        stems = getattr(dialog, "stem_result", None)
        if stems:
            # One dry track for each Music Studio track, in a new sound tab.
            editor = self._open_audio_editor(label="Music Studio tracks")
            if editor is None:
                return
            first_label, first_data, first_rate = stems[0]
            editor.load_data(first_data, first_rate, None, first_label)
            for label, data, rate in stems[1:]:
                editor.add_track(data, rate, None, label, select=False)
            editor.set_active(0)
            editor.name = "Music Studio tracks"
            editor.mark_dirty(False)
            editor.refresh("%d track(s) from Music Studio, one per instrument."
                           % len(stems))
            self._doc_name = "Music Studio tracks"
            self.docs[self.current_doc].doc_name = self._doc_name
            self._sync_tab_name()
            self.status_label.setText(
                "Music Studio tracks in a sound tab: %d separate track(s). "
                "Edit each one, or mix them down." % len(stems))
            return
        sound = getattr(dialog, "sound", None)
        if sound is None:
            return
        editor = self._open_audio_editor(label="Music Studio sample")
        if editor is None:
            return
        editor.load_data(sound, dialog.rate, None, "Music Studio sample")
        self._doc_name = "Music Studio sample"
        self.docs[self.current_doc].doc_name = self._doc_name
        self._sync_tab_name()
        self.status_label.setText(
            "Music Studio sample in a sound tab. Cut it, add effects, or save "
            "it as a WAV or MP3.")

    def open_audio_session(self):
        """Open the tracks-and-clips session, then the mix in a sound tab."""
        dialog = audio_dialogs.SessionDialog(self, loader=read_any_audio)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if getattr(dialog, "sound", None) is None:
            return
        editor = self._open_audio_editor(label="Audio session")
        if editor is None:
            return
        editor.load_data(dialog.sound, dialog.rate, None, "Audio session")
        self._doc_name = "Audio session"
        self.docs[self.current_doc].doc_name = self._doc_name
        self._sync_tab_name()
        self.status_label.setText(
            "The mix of the session is in a sound tab. The project file keeps "
            "the tracks and the clips.")

    def open_template_studio(self):
        dialog = TemplateStudioDialog(self._brand_for_studio(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dialog.values()
        width, height = spec["width"], spec["height"]
        self.add_tab()
        self._make_new_document(width, height)
        try:
            build_template_picture(self.engine, width, height, spec)
        except Exception as exc:
            QMessageBox.critical(self, "Template Studio",
                                 f"The template was not made:\n{exc}")
            return
        self._doc_name = spec.get("title") or spec["style"]
        self._dirty = True
        self._sync_controls()
        self.refresh_layer_list()
        self.after_selection_change()
        self.update_preview()
        self.canvas.fit_to_window()
        self.docs[self.current_doc] = self._capture_doc()
        self._sync_tab_name()
        self._update_title()
        self.status_label.setText(
            f"{spec['style']} template, {width} x {height}. The text layers stay editable.")

    def export_social_pack(self):
        """Write the picture in 16:9, 9:16, 1:1 and thumbnail sizes."""
        if not self._brand_social_pack_ready():
            self.status_label.setText(
                "Export Social Pack writes the open picture. "
                "Open an image tab with a picture first.")
            return
        if not self.engine.layers or not self.engine.canvas_size:
            self.status_label.setText("Open a picture or a template first.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Where to put the social pack", self._profile_export_folder())
        if not folder:
            return
        base_name, ok = QInputDialog.getText(
            self, "Social Pack", "Base file name:",
            QLineEdit.EchoMode.Normal,
            os.path.splitext(self._doc_name or "post")[0] or "post")
        if not ok:
            return
        base_name = re.sub(r"[^A-Za-z0-9._-]+", "_", base_name.strip() or "post")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rgba = self.engine.render_rgba(preview_scale=1.0)
            if rgba is None:
                raise RuntimeError("The picture is empty.")
            rgba = np.asarray(rgba, np.uint8)
            flat = rgba[:, :, :3].astype(np.float32) / 255.0
            alpha = rgba[:, :, 3:4].astype(np.float32) / 255.0
            base = np.clip((flat * alpha + (1.0 - alpha)) * 255.0,
                           0, 255).astype(np.uint8)
            written = []
            brand = self._brand_for_studio()
            for label, width, height in SOCIAL_SIZES:
                picture = fit_frame_cover(base, width, height)
                if label == "thumbnail":
                    title = os.path.splitext(self._doc_name or "")[0]
                    if title:
                        picture = draw_text_block(picture, title, "lower",
                                                  brand.get("accent"),
                                                  brand.get("font"), 1.0)
                    picture = draw_text_block(picture, brand.get("handle", ""),
                                              "caption", brand.get("accent"),
                                              brand.get("font"), 0.4)
                out = os.path.join(folder, f"{base_name}_{label}.jpg")
                Image.fromarray(picture).save(out, quality=93, optimize=True)
                written.append(out)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Export Social Pack",
                                 f"The pack was not written:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(
            self, "Export Social Pack",
            "Wrote:\n" + "\n".join(os.path.basename(p) for p in written) +
            "\n\nIn " + folder)
        self.status_label.setText("Social pack written: 16:9, 9:16, 1:1 and thumbnail.")

    def versions_folder(self):
        return data_subfolder("versions")

    def _snapshot_version(self, path):
        """Keep a copy of a saved project, so an older state can come back."""
        try:
            folder = self.versions_folder()
            os.makedirs(folder, exist_ok=True)
            stem = os.path.splitext(os.path.basename(path))[0]
            ext = os.path.splitext(path)[1].lower() or ".omp"
            stamp = (time.strftime("%Y%m%d-%H%M%S") +
                     f"-{time.time_ns() % 1000000:06d}")
            target = os.path.join(folder, f"{stem}__{stamp}{ext}")
            shutil.copy2(path, target)
            copies = sorted(
                [item for item in (glob.glob(os.path.join(folder, "*.omp")) +
                                   glob.glob(os.path.join(folder, "*.omvp")))
                 if os.path.basename(item).startswith(stem + "__")],
                key=os.path.getmtime, reverse=True)
            for old in copies[40:]:
                try:
                    os.remove(old)
                except Exception:
                    pass
        except Exception:
            pass

    def list_project_versions(self):
        folder = self.versions_folder()
        found = []
        try:
            for path in (glob.glob(os.path.join(folder, "*.omp")) +
                         glob.glob(os.path.join(folder, "*.omvp"))):
                try:
                    found.append((path, os.path.getmtime(path), os.path.getsize(path)))
                except Exception:
                    pass
        except Exception:
            pass
        found.sort(key=lambda row: row[1], reverse=True)
        return found[:60]

    def restore_project_version(self, path):
        if getattr(self, "_dirty", False) and not self._ask_unsaved(
                [self._doc_name or "Untitled"], "Restore Version", "this project"):
            return
        name = os.path.basename(path).split("__")[0]
        if os.path.splitext(path)[1].lower() == ".omvp":
            try:
                project = VideoProject.load(path)
                project.title = name or project.title
                self._open_video_editor(project=project)
            except Exception as exc:
                QMessageBox.critical(self, "Restore Version",
                                     f"Could not open this copy:\n{exc}")
                return
        else:
            self._load_project_file(path, doc_name=name, set_current=False)
        self.status_label.setText(f"Restored the version from {os.path.basename(path)}.")

    def open_version_history(self):
        VersionHistoryDialog(self, self).exec()

    def run_plugin(self, path):
        """Load one Python plugin and call its run(studio) function."""
        try:
            import importlib.util
            name = "omnipixel_plugin_" + re.sub(r"\W+", "_",
                                                os.path.splitext(os.path.basename(path))[0])
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                return False, "This file cannot be loaded as a plugin."
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            runner = getattr(module, "run", None) or getattr(module, "main", None)
            if not callable(runner):
                return False, "The plugin has no run(studio) function."
            result = runner(self)
            return True, str(result or "The plugin ran.")
        except Exception:
            return False, traceback.format_exc(limit=3)

    def open_plugins(self):
        PluginManagerDialog(self, self).exec()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls()
                 if url.isLocalFile() and os.path.isfile(url.toLocalFile())]
        if not paths:
            super().dropEvent(event)
            return
        for path in paths[:8]:
            self._open_media_path(path)
        event.acceptProposedAction()
        self.status_label.setText(f"Opened {min(8, len(paths))} dropped file(s).")

    def _set_video_menus(self, on):
        """Show the video menu on a video tab, and put the image menus away."""
        menu = getattr(self, "m_video", None)
        if menu is not None:
            menu.menuAction().setVisible(bool(on))
        picker = getattr(self, "_mode_action", None)
        if picker is not None:
            picker.setVisible(bool(on))
        picker_line = getattr(self, "_mode_sep", None)
        if picker_line is not None:
            picker_line.setVisible(bool(on))
        audio = getattr(self, "m_audio", None)
        if audio is not None and on:
            audio.menuAction().setVisible(False)
        if not on:
            return
        self._apply_kind_menus("video")

    def open_audio_editor(self):
        """Open an empty audio editor in a new tab."""
        return self._open_audio_editor()

    def open_audio_file(self):
        """Choose a sound file and open it in a new audio tab."""
        path, _ = QFileDialog.getOpenFileName(self, "Open a Sound", "",
                                              AUDIO_OPEN_FILTER)
        if not path:
            return None
        return self._open_audio_editor(path)

    def _linked_audio_doc_index(self, video_path):
        """The index of the sound tab that is linked to a video, or -1."""
        try:
            wanted = os.path.abspath(str(video_path)).lower()
        except Exception:
            return -1
        for index, doc in enumerate(self.docs):
            if getattr(doc, "kind", "image") != "audio":
                continue
            state = getattr(doc, "audio", None) or {}
            linked = str(state.get("linked_video", "") or "")
            if (not linked and index == getattr(self, "current_doc", -1)
                    and hasattr(self, "audio_editor")):
                # The open tab keeps its state in the editor, not in the doc.
                linked = str(getattr(self.audio_editor, "linked_video", "") or "")
            if not linked:
                continue
            try:
                if os.path.abspath(linked).lower() == wanted:
                    return index
            except Exception:
                continue
        return -1

    def _linked_sound_file(self, video_path):
        """The edited WAV of a video, when it is there and not older than the video."""
        path = linked_sound_path(video_path)
        try:
            if not os.path.isfile(path) or os.path.getsize(path) < 1000:
                return ""
            if (os.path.isfile(str(video_path))
                    and os.path.getmtime(path) < os.path.getmtime(str(video_path))):
                return ""
        except OSError:
            return ""
        return path

    def _attach_video_sound(self, video_path):
        """Put the sound of a video on its audio row, with no tab needed.

        A linked sound tab wins. Next comes the linked WAV from before, since
        it can hold edits. With neither, the sound comes out of the video file.
        Returns the WAV path, or "" when the video has no sound.
        """
        video_path = str(video_path or "")
        if not video_path:
            return ""
        try:
            pushed = self._link_audio_row_for(video_path)
        except Exception:
            pushed = ""
        if pushed:
            return pushed
        sound = self._linked_sound_file(video_path)
        if not sound and os.path.isfile(video_path):
            sound = extract_video_sound(video_path)
        if not sound:
            return ""
        try:
            if sound.lower().endswith(".wav"):
                data, rate = _read_wav(sound)
            else:
                data, rate = read_any_audio(sound)
        except Exception:
            return ""
        if data is None or not len(data):
            return ""
        return self._push_linked_sound(video_path, data, rate,
                                       os.path.basename(video_path))

    def _open_new_video_sound_tabs(self, videos):
        """Open the linked sound tab of each new video."""
        for path in videos or []:
            self.open_video_sound_tab(path)

    def open_video_sound_tab(self, video_path):
        """Open the sound of a video in a tab, or show the one already linked."""
        video_path = str(video_path or "")
        if not video_path:
            return None
        existing = self._linked_audio_doc_index(video_path)
        if existing >= 0:
            self.tab_bar.setCurrentIndex(existing)
            self.status_label.setText(
                f"{os.path.basename(video_path)}: the linked sound tab is open.")
            self._link_audio_row_for(video_path)
            return self.audio_editor
        sound = self._linked_sound_file(video_path)
        if not sound and os.path.isfile(video_path):
            sound = extract_video_sound(video_path)
        if not sound:
            self.status_label.setText(
                "This video has no sound to open, or the ffmpeg program is missing.")
            return None
        name = "%s (sound)" % os.path.basename(video_path)
        editor = self._open_audio_editor(sound, label=name, linked_video=video_path)
        self._link_audio_row_for(video_path)
        return editor

    def _push_linked_sound(self, video_path, data, rate, name=""):
        """Write the edited sound of a video and show it on its audio row."""
        video_path = str(video_path or "")
        if not video_path or data is None or not len(data):
            return ""
        path = linked_sound_path(video_path)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_wav(path, data, rate)
        except Exception:
            return ""
        base = os.path.basename(video_path) or "Sound"
        label = (str(name or base).strip() or base)
        seconds = len(data) / float(max(1, int(rate)))
        # An open video tab keeps its project in the workspace, not in the doc.
        if (getattr(self, "_doc_kind", "") == "video"
                and hasattr(self, "video_workspace")
                and self.video_workspace.project is not None):
            try:
                self.docs[self.current_doc].video_project = self.video_workspace.project
            except Exception:
                pass
        for doc in list(getattr(self, "docs", []) or []):
            project = getattr(doc, "video_project", None)
            if getattr(doc, "kind", "") != "video" or project is None:
                continue
            clip = next((item for item in list(project.clips) + list(project.overlays)
                         if same_media_path(item.path, video_path)), None)
            if clip is None:
                continue
            item = next((row for row in project.audio_clips
                         if same_media_path(row.get("linked_video"), video_path)),
                        None)
            # The row stays under its clip, so a moved clip keeps its sound.
            start = clip.start / float(max(1e-6, project.fps))
            if item is None:
                item = project.add_audio_clip(path, row=1, start=start,
                                              end=start + seconds, volume=100)
                if item is None:
                    continue
                item["linked_video"] = video_path
            item["start"] = start
            item["path"] = path
            item["label"] = label + " (linked)"
            item["end"] = start + seconds
            project.touch()
            if doc is self.docs[self.current_doc]:
                self._dirty = True
                if hasattr(self, "video_workspace"):
                    self.video_workspace.refresh()
        return path

    def _linked_audio_state(self, video_path):
        """The stored sound of the tab that is linked to a video, or None."""
        index = self._linked_audio_doc_index(video_path)
        if index < 0:
            return None
        if index == getattr(self, "current_doc", -1) and hasattr(self, "audio_editor"):
            try:
                state = self.audio_editor.snapshot()
            except Exception:
                state = None
            if isinstance(state, dict) and (state.get("sound") is not None
                                            or state.get("data") is not None):
                return state
        state = getattr(self.docs[index], "audio", None)
        return state if isinstance(state, dict) else None

    def _link_audio_row_for(self, video_path):
        """Put the sound of a linked tab on the audio row of its video."""
        state = self._linked_audio_state(video_path)
        if not state:
            return ""
        sound = state.get("sound")
        if sound is None:
            sound = state.get("data")
        if sound is None:
            return ""
        try:
            rate = int(state.get("rate") or 44100)
        except (TypeError, ValueError):
            rate = 44100
        return self._push_linked_sound(video_path, sound, rate,
                                       state.get("name") or "")

    def _apply_linked_gain(self, video_path, gain_db):
        """Change the level of a linked sound in its own sound editor."""
        if self._linked_audio_doc_index(video_path) < 0:
            return False
        index = self._linked_audio_doc_index(video_path)
        if index == getattr(self, "current_doc", -1) and hasattr(self, "audio_editor"):
            return bool(self.audio_editor.apply_gain_db(gain_db))
        state = getattr(self.docs[index], "audio", None)
        if not isinstance(state, dict) or state.get("data") is None:
            return False
        factor = 10.0 ** (float(gain_db) / 20.0)
        tracks = state.get("tracks") or []
        if len(tracks) > 1:
            for track in tracks:
                if track.get("data") is not None:
                    track["data"] = np.clip(
                        np.asarray(track["data"], np.float32) * factor,
                        -1.0, 1.0).astype(np.float32)
            sound = mix_audio_tracks(tracks)
            if sound is None:
                return False
            state["sound"] = sound
            self._push_linked_sound(video_path, sound,
                                    int(state.get("rate") or 44100),
                                    state.get("name") or "")
            return True
        state["data"] = np.clip(np.asarray(state["data"], np.float32) * factor,
                                -1.0, 1.0).astype(np.float32)
        self._push_linked_sound(video_path, state["data"],
                                int(state.get("rate") or 44100),
                                state.get("name") or "")
        return True

    def _set_linked_level(self, item, percent):
        """Turn a linked sound down or up, so both windows show the change."""
        video_path = str((item or {}).get("linked_video") or "")
        percent = max(0, min(100, int(percent)))
        gain = float(20.0 * np.log10(max(0.01, percent / 100.0)))
        if not self._apply_linked_gain(video_path, gain):
            return False
        item["volume"] = 100
        self.status_label.setText(
            f"The linked sound is now at {percent} %. The row stays at 100 % so the "
            f"sound is not turned down twice.")
        return True

    def ask_linked_audio_tab(self, video_path):
        """Ask, or follow the saved answer, about a sound tab for a video."""
        if not video_path:
            return None
        choice = linked_audio_choice()
        if choice == "always":
            return self.open_video_sound_tab(video_path)
        if choice == "never":
            return None
        box = QMessageBox(self)
        box.setWindowTitle("Sound of the video")
        box.setText("Open the sound of " + os.path.basename(str(video_path))
                    + " in a tab next to the video?")
        box.setInformativeText("The sound tab holds the audio of this file, and it "
                               "stays linked to the video file.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes |
                               QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        remember = QCheckBox("Remember this answer")
        box.setCheckBox(remember)
        answer = box.exec()
        want = answer == QMessageBox.StandardButton.Yes
        if remember.isChecked():
            set_linked_audio_choice("always" if want else "never")
        if not want:
            return None
        return self.open_video_sound_tab(video_path)

    def _open_audio_editor(self, path=None, label=None, linked_video=None):
        """Open the audio editor with a sound, or an empty one."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return None
        data = rate = None
        if path:
            try:
                data, rate = read_any_audio(path)
            except Exception as exc:
                QMessageBox.critical(self, "Open Sound",
                                     f"Could not read this sound file:\n{exc}")
                return None
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc(640, 480)
        doc.kind = "audio"
        doc.audio = None
        count = sum(1 for d in self.docs
                    if getattr(d, "kind", "image") == "audio") + 1
        doc.doc_name = (label or (os.path.basename(path) if path
                                  else f"Audio {count}"))
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.setTabText(index, doc.title())
        if path:
            self._remember_media(path)
        if data is not None:
            self.audio_editor.load_data(data, rate, path, doc.doc_name,
                                        linked_video=linked_video or "")
        else:
            self.audio_editor.clear_all()
        self.audio_editor.refresh_output_devices()
        self.status_label.setText(
            "Audio editor. Open a sound on the left, drag on the wave to select, "
            "then use the effects on the right.")
        return self.audio_editor

    def _start_tab(self):
        """The Start tab at the bottom: show the start page, as FreeCAD does."""
        for index, doc in enumerate(self.docs):
            if getattr(doc, "kind", "image") == "3d" and not doc.scene.objects:
                self.tab_bar.setCurrentIndex(index)
                self.view3d._show_start_page()
                return
        self._open_object_editor(None, None)

    def _open_object_editor(self, scene=None, name=None):
        """Open the 3D editor with a scene, or an empty one."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return None
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc(640, 480)
        doc.kind = "3d"
        doc.scene = scene if scene is not None else Scene3D()
        count = sum(1 for d in self.docs
                    if getattr(d, "kind", "image") == "3d") + 1
        doc.doc_name = name or f"3D Object {count}"
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.setTabText(index, doc.title())
        self._set_freecad_menus(True)
        self.status_label.setText(
            "3D object editor. Add a shape on the left, then export an STL or OBJ file.")
        return self.view3d

    def open_3d_object(self, path=None):
        """Open an STL or OBJ file in a new 3D tab."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open 3D Object", "",
                "3D Object (*.stl *.obj);;STL Mesh (*.stl);;"
                "Wavefront OBJ (*.obj);;All Files (*)")
        if not path:
            return False
        try:
            tris = read_3d_triangles(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open 3D Object",
                                 f"Could not read the file:\n{exc}")
            return False
        if not tris:
            QMessageBox.warning(self, "Open 3D Object",
                                "The file has no triangles to show.")
            return False
        note = ""
        if len(tris) > 20000:
            tris = tris[:20000]
            note = " The mesh is large, so the first 20000 triangles are shown."
        scene = Scene3D()
        obj = Obj3D("mesh", "Mesh")
        obj.mesh = np.array(tris, dtype=float)
        scene.objects.append(obj)
        scene.selected = 0
        scene.touch()
        name = os.path.basename(path) or "3D Object"
        editor = self._open_object_editor(scene, name)
        if editor is not None:
            editor.fit_view()
        self._add_recent(path)
        self._remember_media(path)
        self.status_label.setText(
            f"Opened {os.path.basename(path)} with {len(tris)} triangles in the 3D editor."
            + note)
        return True

    def _next_untitled_name(self, keep_current_name=False):
        """A name for a new project that no other tab has.

        `keep_current_name` counts the open project too, so a new tab never
        takes the name of the tab that is open.
        """
        docs = getattr(self, "docs", []) or []
        here = getattr(self, "current_doc", -1)
        used = {doc.doc_name for i, doc in enumerate(docs)
                if keep_current_name or i != here}
        number = 1
        while f"Untitled {number}" in used:
            number += 1
        return f"Untitled {number}"

    def add_tab(self):
        """Open another project in a new tab."""
        if getattr(self, "tab_bar", None) is None or not self.docs:
            return
        self.docs[self.current_doc] = self._capture_doc()
        doc = self._blank_doc()
        doc.doc_name = self._next_untitled_name(keep_current_name=True)
        self.docs.append(doc)
        index = len(self.docs) - 1
        self.tab_bar.blockSignals(True)
        self.tab_bar.addTab(doc.title())
        self.tab_bar.blockSignals(False)
        self.tab_bar.setCurrentIndex(index)
        self._doc_name = doc.doc_name
        self._sync_tab_name()
        self.status_label.setText(
            f"New tab: {doc.doc_name}. Copy and paste work in every tab.")

    def _tab_changed(self, index):
        if self._syncing_tabs or index < 0 or index >= len(self.docs):
            return
        if index == self.current_doc:
            return
        self._syncing_tabs = True
        try:
            self.docs[self.current_doc] = self._capture_doc()
            self.current_doc = index
            self._apply_doc(self.docs[index])
        finally:
            self._syncing_tabs = False

    def _ask_unsaved(self, names, title, subject):
        """Ask before unsaved work is lost. True when the user says yes."""
        if not names:
            return True
        if len(names) == 1:
            head = f"\"{names[0]}\" has unsaved work."
        else:
            head = "These projects have unsaved work:\n" + "\n".join(
                "• " + str(name) for name in names[:6])
            if len(names) > 6:
                head += f"\n… and {len(names) - 6} more"
        ans = QMessageBox.question(
            self, title, f"{head}\n\nClose {subject} and lose the changes?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return ans == QMessageBox.StandardButton.Yes

    def close_tab(self, index):
        if index < 0 or index >= len(self.docs):
            return
        if len(self.docs) <= 1:
            self.status_label.setText(
                "A project must stay open. Use New Canvas to clear it.")
            return
        if index == self.current_doc:
            self.docs[index] = self._capture_doc()
        doc = self.docs[index]
        rec = getattr(getattr(self, "video_workspace", None), "_recording", None)
        if rec is not None and (getattr(doc, "video_project", None) is rec.get("project")
                                or (getattr(doc, "kind", "image") == "video"
                                    and getattr(self.video_workspace, "project", None)
                                    is rec.get("project"))):
            QMessageBox.information(
                self, "Recording",
                "A recording is still running. Stop it with the red Stop bar, "
                "then close this tab.")
            return
        if doc.dirty and not self._ask_unsaved([doc.doc_name or "Untitled"],
                                               "Close Project", "this project"):
            return
        if getattr(doc, "kind", "image") == "audio" and index == self.current_doc:
            self.audio_editor.stop()
        if getattr(doc, "kind", "image") == "video" and index == self.current_doc:
            self.video_workspace.stop_play()
        if getattr(doc, "video_project", None) is not None:
            try:
                doc.video_project.close()
            except Exception:
                pass
        if doc.video is not None:
            doc.video.close()
        if doc.anim is not None:
            doc.anim.close()
        self.docs.pop(index)
        self.tab_bar.blockSignals(True)
        self.tab_bar.removeTab(index)
        self.tab_bar.blockSignals(False)
        if index < self.current_doc:
            # A tab to the left went away, so the shown project moved down one.
            self.current_doc -= 1
        elif index == self.current_doc:
            self.current_doc = min(index, len(self.docs) - 1)
        self.current_doc = max(0, self.current_doc)
        self.tab_bar.blockSignals(True)
        self.tab_bar.setCurrentIndex(self.current_doc)
        self.tab_bar.blockSignals(False)
        self._apply_doc(self.docs[self.current_doc])

    def _tab_menu(self, pos):
        index = self.tab_bar.tabAt(pos)
        if index < 0:
            return
        menu = QMenu(self)
        act_close = menu.addAction("Close This Tab")
        act_close.triggered.connect(lambda: self.close_tab(index))
        act_new = menu.addAction("New Tab")
        act_new.triggered.connect(lambda: self.add_tab())
        menu.exec(self.tab_bar.mapToGlobal(pos))
        menu.deleteLater()

    def _sync_tab_name(self):
        bar = getattr(self, "tab_bar", None)
        if bar is None or self.current_doc < 0 or self.current_doc >= bar.count():
            return
        name = self._doc_name or "Untitled"
        if len(name) > 18:
            name = name[:17] + "…"
        if bar.tabText(self.current_doc) != name:
            bar.setTabText(self.current_doc, name)
        self._update_title()

    def _update_title(self):
        """Window title: the current project and a mark for unsaved work."""
        name = self._doc_name or "Untitled"
        mark = " • unsaved" if getattr(self, "_dirty", False) else ""
        self.setWindowTitle(f"{name}{mark} — OmniPixel Studio")

    def _make_new_document(self, width, height, name=None):
        if width * height > 120_000_000:
            QMessageBox.warning(self, "New Canvas",
                                "That canvas is too large. Use 12000 x 10000 or less.")
            return
        self.engine.canvas_size = (int(width), int(height))
        self.engine.selection = None
        self.engine.style_reference = None
        self.engine.params = dict(DEFAULT_PARAMS)
        bg = np.ones((int(height), int(width), 4), dtype=np.float32)
        self.engine.layers = [Layer("Background", bg)]
        self.engine.active_layer_idx = 0
        self.engine.groups = []
        self.engine.version = getattr(self.engine, "version", 0) + 1
        self._doc_name = name or self._next_untitled_name()
        self.timeline = AnimationTimeline()
        if getattr(self, "docs", None) and 0 <= self.current_doc < len(self.docs):
            self.docs[self.current_doc].timeline = self.timeline
        self._doc_kind = "image"
        center = getattr(self, "center_stack", None)
        if center is not None:
            center.setCurrentWidget(self.canvas)
        self.selection_outline = []
        self.history = []
        self.redo_stack = []
        self.canvas.selection_rect = None
        self.canvas._clear_path()
        self._sync_controls()
        self.refresh_layer_list()
        self.canvas.fit_to_window()
        self.update_preview()
        self._sync_tab_name()
        self.status_label.setText(f"New canvas: {int(width)} x {int(height)} px")

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Photo or RAW", "",
            "All Supported (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp *.gif *.psd "
            "*.cr2 *.cr3 *.nef *.arw *.dng *.raf *.orf *.rw2);;"
            "3D Object (*.stl *.obj);;All Files (*)"
        )
        if path and path.lower().endswith((".stl", ".obj")):
            self.open_3d_object(path)
            return
        if path:
            try:
                self.engine.load_base_image(path)
                self.engine.params = dict(DEFAULT_PARAMS)
                self._doc_name = os.path.basename(path)
                self.history = []
                self.redo_stack = []
                self.canvas._clear_path()
                self._push_history()
                self._sync_controls()
                self.refresh_layer_list()
                self.after_selection_change()
                self.update_preview()
                self.canvas.fit_to_window()
                self._add_recent(path)
                self._remember_media(path)
            except Exception as e:
                QMessageBox.critical(self, "Load Error", f"Could not open file:\n{e}")

    def import_image_as_layer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Image as Layer", "",
            "All Supported (*.jpg *.jpeg *.png *.webp *.tiff *.tif *.bmp *.gif);;All Files (*)"
        )
        if path:
            try:
                self._push_history()
                self.engine.add_image_layer(path)
                self.refresh_layer_list()
                self.update_preview()
                self._remember_media(path)
            except Exception as e:
                QMessageBox.critical(self, "Layer Error", f"Could not add layer:\n{e}")

    def save_project(self):
        if getattr(self, "_doc_kind", "image") == "audio":
            self.audio_editor.save_as()
            return
        if getattr(self, "_doc_kind", "image") == "video":
            self.video_workspace.save_project()
            return
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Project",
            os.path.join(data_subfolder("projects"), "omnipixel_project.omp"),
                                              "OmniPixel Project (*.omp)")
        if not path:
            return
        if not path.lower().endswith(".omp"):
            path += ".omp"
        try:
            scene = (self.view3d.scene.to_dict()
                     if getattr(self, "_doc_kind", "image") == "3d" else None)
            self.engine.save_project(
                path, scene,
                self.timeline.to_dict() if getattr(self, "timeline", None) else None)
            self._doc_name = os.path.basename(path)
            self._dirty = False
            self.docs[self.current_doc] = self._capture_doc()
            self._drop_autosave(self.current_doc)
            self._sync_tab_name()
            self._update_title()
            self._add_recent(path)
            self.current_project_path = path
            self._remember_media(path)
            self._snapshot_version(path)
            QMessageBox.information(self, "Project Saved", f"Project saved to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Could not save project:\n{e}")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", "",
                                              "OmniPixel Project (*.omp);;All Files (*)")
        if not path:
            return
        self._load_project_file(path)

    def _load_project_file(self, path, quiet=False, doc_name=None, set_current=True):
        try:
            self.engine.load_project(path)
            self.timeline = (AnimationTimeline.from_dict(self.engine.last_timeline)
                             if getattr(self.engine, "last_timeline", None)
                             else AnimationTimeline())
            if getattr(self, "docs", None) and 0 <= self.current_doc < len(self.docs):
                self.docs[self.current_doc].timeline = self.timeline
            dialog = getattr(self, "timeline_dialog", None)
            if dialog is not None and dialog.isVisible():
                dialog.refresh_state()
            self._show_loaded_scene()
            self._doc_name = doc_name or os.path.basename(path)
            self.history = []
            self.redo_stack = []
            self.canvas._clear_path()
            self._push_history()
            self._sync_controls()
            self.refresh_layer_list()
            self.after_selection_change()
            self.update_preview()
            self.canvas.fit_to_window()
            if set_current:
                self.current_project_path = path
                self._remember_media(path)
            if not quiet:
                self._add_recent(path)
                self.status_label.setText(f"Opened {os.path.basename(path)}")
            self._sync_tab_name()
            self._update_title()
        except Exception as e:
            QMessageBox.critical(self, "Open Error", f"Could not open project:\n{e}")

    def load_style_ref(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Style DNA Reference", "",
                                              "Images (*.jpg *.jpeg *.png *.webp)")
        if path:
            self.engine.load_style_reference(path)
            QMessageBox.information(self, "Style DNA Loaded",
                                    "Reference color & tone DNA extracted!")

    def _numpy_to_pixmap(self, arr):
        h, w, ch = arr.shape
        fmt = QImage.Format.Format_RGBA8888 if ch == 4 else QImage.Format.Format_RGB888
        qimg = QImage(np.ascontiguousarray(arr).data, w, h, ch * w, fmt).copy()
        return QPixmap.fromImage(qimg)

    def update_preview(self, delay=None):
        """Ask the preview thread for a new picture. Quick calls are merged."""
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        if delay is None:
            delay = 70 if self.canvas.is_drawing else 16
        self._preview_timer.start(max(0, int(delay)))

    def _layer_fingerprint(self):
        """Exact summary of every layer. Tells if the picture itself changed."""
        return self.engine.layer_key()

    def _run_preview_job(self):
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        scale = self._preview_scale()
        snap = preview_snapshot(self.engine, scale)
        finger = self._layer_fingerprint()
        cached = self._preview_composite
        if (cached is not None and cached[0] == finger
                and abs(cached[1] - scale) < 1e-6):
            # Same pixels, only the sliders moved: skip the layer merge.
            snap["composite"] = cached[2]
            snap["alpha"] = cached[3] if len(cached) > 3 else None
        self._preview_fingerprint = finger
        self._preview_job_scale = scale
        snap["source_id"] = id(self.engine)
        self._pending_preview = snap
        self._start_preview_job()

    def _start_preview_job(self):
        if self._preview_thread is not None and self._preview_thread.isRunning():
            return
        if self._pending_preview is None:
            return
        snap = self._pending_preview
        self._pending_preview = None
        want_before = bool(getattr(self.canvas, "split_mode", False))
        box = getattr(self, "_preview_engine_box", {"engine": None})

        def job():
            # Keep the same small engine between jobs: its tile cache stays warm.
            prev = sync_preview_engine(box.get("engine"), snap)
            box["engine"] = prev
            if snap.get("composite") is not None:
                key = (round(1.0, 6), prev.layer_key())
                if prev._cached_composite is None or prev._cached_composite[0] != key:
                    prev._cached_composite = (key, snap["composite"])
                    prev._cached_alpha = (key, snap.get("alpha"))
            after = prev.render(1.0)
            before = prev.render_unadjusted(1.0) if want_before else None
            comp = getattr(prev, "_cached_composite", None)
            alpha = None
            cached_alpha = getattr(prev, "_cached_alpha", None)
            if cached_alpha is not None:
                alpha = cached_alpha[1]
            return (straight_rgba(before, alpha) if before is not None else None,
                    straight_rgba(after, alpha), None if comp is None else comp[1], alpha)

        self._preview_thread = PreviewWorker(job, self)
        # Keep the job's own key: a newer request can change the live values
        # while this job runs, and the result must stay with its own key.
        self._preview_thread.job_fingerprint = self._preview_fingerprint
        self._preview_thread.job_scale = self._preview_job_scale
        self._preview_thread.done.connect(self._on_preview_done)
        self._preview_thread.start()

    def _on_preview_done(self, before, after, comp, alpha, ok):
        thread = self._preview_thread
        fingerprint = getattr(thread, "job_fingerprint", self._preview_fingerprint)
        scale = getattr(thread, "job_scale", self._preview_job_scale)
        if ok and after is not None and hasattr(self, "canvas"):
            if comp is not None:
                self._preview_composite = (fingerprint, scale, comp, alpha)
            if before is not None:
                self.canvas.before_pixmap = self._numpy_to_pixmap(before)
            self.canvas.set_after_pixmap(self._numpy_to_pixmap(after))
        elif not ok:
            omp_support.log_error("The preview could not be drawn (see the log above).")
            label = getattr(self, "status_label", None)
            if label is not None:
                label.setText("The preview could not be drawn. "
                              "The error is in the app log.")
        self._start_preview_job()

    def render_preview_now(self):
        """Render the preview on this thread. Used by tests and exports."""
        if not self.engine.layers or not hasattr(self, "canvas"):
            return
        scale = self._preview_scale()
        before_arr = self.engine.render_unadjusted(preview_scale=scale)
        after_arr = self.engine.render(preview_scale=scale)
        _, alpha = self.engine._composite(scale)
        if before_arr is not None and after_arr is not None:
            self.canvas.set_pixmaps(self._numpy_to_pixmap(straight_rgba(before_arr, alpha)),
                                    self._numpy_to_pixmap(straight_rgba(after_arr, alpha)))

    def wait_for_previews(self):
        """Finish the waiting preview job now. Used by tests and exports."""
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self._run_preview_job()
        t = getattr(self, "_preview_thread", None)
        if t is not None and t.isRunning():
            t.wait(5000)

    def closeEvent(self, event):
        try:
            self.docs[self.current_doc] = self._capture_doc()
        except Exception:
            pass
        names = [doc.doc_name or "Untitled" for doc in self.docs
                 if doc.dirty and doc.engine is not None and doc.engine.layers]
        if not self._ask_unsaved(names, "Close OmniPixel Studio", "the app"):
            event.ignore()
            return
        if names:
            # The user chose to lose the work, so do not bring it back later.
            self._clear_autosave()
        try:
            if self._workspace_auto_ok():
                if names:
                    self._clear_workspace()
                else:
                    self._save_workspace()
        except Exception as exc:
            omp_support.log_error("Workspace on close", exc)
        self._close_video()
        workspace = getattr(self, "video_workspace", None)
        if workspace is not None:
            try:
                workspace.stop_play()
            except Exception:
                pass
            try:
                workspace.shutdown_preview()
            except Exception:
                pass
        auto = getattr(self, "_autosave_thread", None)
        if auto is not None:
            try:
                if auto.isRunning():
                    auto.wait(5000)
                if auto.isRunning():
                    # A QThread must not be destroyed while it still writes.
                    _keep_thread_alive(auto)
            except Exception:
                pass
        t = getattr(self, "_preview_thread", None)
        if t is not None and t.isRunning():
            t.cancelled = True
            t.wait(3000)
            if t.isRunning():
                _keep_thread_alive(t)
        super().closeEvent(event)

    def export_image(self):
        if not self.engine.layers:
            return
        rgba = self.engine.render_rgba(preview_scale=1.0)
        if rgba is None:
            return
        clear_parts = bool(rgba[:, :, 3].min() < 250)
        if clear_parts:
            # Clear pixels need a file type that keeps them.
            filters = (
                "PNG Lossless (*.png);;WebP (*.webp);;TIFF (*.tiff);;"
                "JPEG (*.jpg);;PDF Document (*.pdf);;BMP (*.bmp);;ICO Icon (*.ico)"
            )
            start = os.path.join(data_subfolder("exports"), "omnipixel_export.png")
        else:
            filters = (
                "JPEG (*.jpg);;PNG Lossless (*.png);;WebP (*.webp);;TIFF (*.tiff);;"
                "PDF Document (*.pdf);;BMP (*.bmp);;ICO Icon (*.ico)"
            )
            start = os.path.join(data_subfolder("exports"), "omnipixel_export")
        path, chosen = QFileDialog.getSaveFileName(self, "Universal Export", start, filters)
        if not path:
            return
        try:
            ext = os.path.splitext(path)[1].lower()
            if not ext:
                path += ".png" if clear_parts else ".jpg"
                ext = os.path.splitext(path)[1].lower()
            keeps_alpha = ext in (".png", ".webp", ".tif", ".tiff", ".tga", ".ppm")
            if keeps_alpha:
                img = Image.fromarray(rgba)
            else:
                # No clear pixels in these files, so lay the picture on white.
                flat = rgba[:, :, :3].astype(np.float32) / 255.0
                a = rgba[:, :, 3:4].astype(np.float32) / 255.0
                flat = flat * a + (1.0 - a)
                img = Image.fromarray(
                    np.clip(flat * 255.0, 0, 255).round().astype(np.uint8))
            kwargs = {}
            if ext in (".jpg", ".jpeg", ".webp"):
                q, ok = QInputDialog.getInt(self, "Export Quality", "Quality (1-100):", 95, 1, 100)
                kwargs["quality"] = q if ok else 95
            save_image_pil(img, path, kwargs.get("quality", 95))
            QMessageBox.information(self, "Export Complete",
                                    f"Saved full-resolution file to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Could not export:\n{e}")

    def _preview_scale(self):
        """Preview size follows the canvas on screen, so big images stay quick."""
        cw, ch = self.engine.canvas_size or (0, 0)
        if not cw or not ch:
            return 0.5
        c = getattr(self, "canvas", None)
        view_w = 900.0
        zoomed = False
        if c is not None:
            if c.width() > 50:
                view_w = float(c.width())
            if not c.fit_mode:
                zoomed = True
                view_w = max(view_w, cw * c.view_scale)
        scale = max(0.1, min(1.0, view_w / float(cw)))
        pixels = float(cw) * float(ch)
        base_cap, zoom_cap = performance_caps(
            getattr(self, "performance", DEFAULT_PERFORMANCE))
        cap = float(zoom_cap if zoomed else base_cap)
        if pixels * scale * scale > cap:
            scale = max(0.1, (cap / pixels) ** 0.5)
        return scale

    def open_performance(self):
        """Let the user pick how much memory the preview may use."""
        dlg = PerformanceDialog(getattr(self, "performance", DEFAULT_PERFORMANCE), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.performance = dlg.chosen()
        self._save_tool_layout()
        self.update_preview(0)
        self.status_label.setText(
            f"Speed: {PERFORMANCE_LABELS.get(self.performance, 'Balanced')}. "
            "The app keeps this choice.")

    def open_hardware(self):
        """Pick what makes the video files and what does the picture work."""
        dlg = HardwareDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        dlg.apply()
        self._save_tool_layout()
        self.status_label.setText(hardware_summary() + " The app keeps this choice.")

    def _run_first_hardware_test(self):
        """A new install asks the graphics card once, then keeps the answer."""
        if HARDWARE_RESULTS.get("tested") or not find_ffmpeg():
            return
        self.status_label.setText("Asking the graphics card once for this computer...")
        QApplication.processEvents()
        results = test_card_encoders()
        self._save_tool_layout()
        working = [label for name, label in VIDEO_GPU_CANDIDATES if results.get(name)]
        if working:
            self.status_label.setText(
                f"Found {working[0]}. Video files use it. "
                "Change this in View > Encoding and Rendering.")
        else:
            self.status_label.setText(
                "No graphics card answered for video files, so the CPU does it. "
                "View > Encoding and Rendering has the details.")

    def layer_style(self):
        layer = self.engine.active_layer()
        if layer is None:
            QMessageBox.information(self, "Layer Style", "Select a layer first.")
            return
        dlg = LayerStyleDialog(layer.effects, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._push_history()
        layer.effects = dlg.result_effects()
        self.refresh_layer_list()
        self.update_preview()
        self.status_label.setText("Layer style applied." if layer_has_effects(layer)
                                  else "Layer style removed.")

    def export_psd(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Layers as PSD",
                                              os.path.join(data_subfolder("exports"),
                                                           "omnipixel_layers.psd"),
                                              "Photoshop PSD (*.psd)")
        if not path:
            return
        if not path.lower().endswith(".psd"):
            path += ".psd"
        try:
            self.engine.export_psd(path)
            self._add_recent(path)
            QMessageBox.information(self, "PSD Saved", f"Saved a layered PSD to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "PSD Error", f"Could not save PSD:\n{e}")

    def export_normal_map(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save 3D Normal Map",
            os.path.join(data_subfolder("exports"), "normal_map.png"),
                                              "PNG (*.png)")
        if path:
            rendered = self.engine.render(preview_scale=1.0).astype(np.float32) / 255.0
            gray = cv2.cvtColor(rendered, cv2.COLOR_RGB2GRAY)
            dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            dz = np.ones_like(gray) * 0.5
            norm = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
            normal_map = np.dstack((-dx / norm, -dy / norm, dz / norm))
            normal_rgb = ((normal_map + 1.0) * 0.5 * 255.0).astype(np.uint8)
            Image.fromarray(normal_rgb).save(path)
            QMessageBox.information(self, "3D Map Exported", f"Normal map saved to:\n{path}")

    def export_height_map(self):
        if not self.engine.layers:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Height / Depth Map",
                                              os.path.join(data_subfolder("exports"),
                                                           "height_map.png"),
                                              "PNG (*.png)")
        if path:
            rendered = self.engine.render(preview_scale=1.0).astype(np.float32) / 255.0
            gray = cv2.cvtColor(rendered, cv2.COLOR_RGB2GRAY)
            blur = cv2.GaussianBlur(gray, (0, 0), 2.0)
            height = np.clip(0.5 + (gray - blur) * 3.0, 0, 1)
            Image.fromarray((height * 255).astype(np.uint8)).save(path)
            QMessageBox.information(self, "Height Map Exported", f"Height map saved to:\n{path}")

    # ---------- help ----------
    def open_discord(self):
        """Open the community Discord invite in the browser."""
        if QDesktopServices.openUrl(QUrl(DISCORD_URL)):
            self.status_label.setText("Opening the Discord invite: " + DISCORD_URL)
        else:
            self.status_label.setText("Could not open the browser. The invite is "
                                      + DISCORD_URL)

    def _show_help(self):
        HelpGuideDialog(self).exec()

    def open_tool_search(self):
        """Search and run any menu, toolbar or panel command."""
        ToolSearchDialog(self).exec()

    def check_for_updates(self, manual=True):
        """Ask GitHub for the newest release. The window never waits for it."""
        worker = getattr(self, "_update_worker", None)
        if worker is not None and worker.isRunning():
            if manual:
                self.status_label.setText("Already looking for an update...")
            return
        if manual:
            self.status_label.setText("Looking for an update on GitHub...")
        worker = UpdateChecker(self)
        worker.done.connect(
            lambda info, err: self._update_checked(info, err, manual))
        self._update_worker = worker
        worker.start()

    def _update_checked(self, info, err, manual):
        """Decide what to say after the GitHub answer arrives."""
        if err or not info:
            if manual:
                QMessageBox.warning(self, "Check for Updates",
                                    "Could not reach GitHub.\n\n"
                                    + (err or "GitHub gave no answer."))
                self.status_label.setText("The update check failed.")
            return
        newest = parse_version(info.get("tag"))
        if newest and newest > parse_version(APP_VERSION):
            self.status_label.setText("Version " + info.get("label", "") + " is ready to install.")
            UpdateDialog(self, info).exec()
        elif manual:
            QMessageBox.information(self, "Check for Updates",
                                    f"You have the newest version ({APP_VERSION}).")
            self.status_label.setText("You have the newest version.")

    def _show_about(self):
        QMessageBox.information(
            self, "About OmniPixel",
            f"OmniPixel Studio {APP_VERSION}\n\n"
            "A Photoshop-class layer editor built with PyQt6, NumPy, OpenCV and Pillow.\n\n"
            "Layer stack with 26 blend modes, masks and layer styles, non-destructive\n"
            "tone, color and detail adjustments, selection tools, 25 filters, editable\n"
            "pen paths, brush presets with angle and dual tip, undo history, RAW import,\n"
            "project save/load, layered PSD export and 3D map export.\n\n"
            "Note: this is an independent editor that follows Photoshop's workflow.\n"
            "It does not include Adobe code or cloud services."
        )

use_live_globals(globals())
