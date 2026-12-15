"""3D tab: the object editor window."""

from omp_core.runtime import bind_live_globals, use_live_globals

bind_live_globals(globals())

class ObjectEditor3D(QMainWindow):
    """The 3D tab: shapes, sketches and numbers on the right, the view in the middle."""

    def __init__(self, app_ref):
        super().__init__()
        self.app_ref = app_ref
        self.setObjectName("objectEditor3D")
        self.scene = Scene3D()
        self._syncing = False
        self.selected_group = None
        self._row_data = []
        self._row_items = []
        self._drag_start = None
        self._drag_pushed = False
        self._start_hidden = False

        # The tab is a main window, as in FreeCAD: the toolbars sit in the
        # toolbar area, the tree and the view in the middle, the status bar
        # along the bottom.
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(4)

        # The combo view holds the model tree and the task panel, as in FreeCAD.
        self.combo_panel = self._build_combo_view()

        self.toolbar_rows = []
        self.workbench_toolbars = {}

        # The workbench box sits in the first toolbar row, as in FreeCAD.
        self.workbench_combo = QComboBox()
        for name in WORKBENCHES_3D:
            self.workbench_combo.addItem(name)
        self.workbench_combo.setMinimumWidth(150)
        self.workbench_combo.setMaximumHeight(26)

        # FreeCAD keeps the standard toolbars above the workbench toolbars.
        self._build_common_toolbars()
        for name in WORKBENCHES_3D:
            self.workbench_toolbars[name] = self._build_workbench_toolbars(name)
        self.workbench_combo.currentTextChanged.connect(self._set_workbench)

        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(self.combo_panel)
        self.view = Viewport3D(self)
        self.view.setToolTip(
            "Drag a shape: move. Green handle: resize. Drag empty space: "
            "turn. Right drag: move the view.")
        self.view.picked.connect(self._picked_shape)
        self.nav_cube = NavCube(self, self.view)
        self.nav_cube.show()
        self.view.installEventFilter(self)
        body.addWidget(self.view, stretch=1)
        self.start_page = StartPage3D(self)
        self.start_page.picked.connect(self._start_action)
        self.start_page.hide_box.toggled.connect(self._set_start_hidden)
        body.addWidget(self.start_page, stretch=1)
        outer.addLayout(body, stretch=1)

        # The status bar, as in FreeCAD: a message on the left, the unit and
        # decimal boxes on the right.
        self.info = QLabel("Ready")
        self.info.setStyleSheet("color: #a1a1aa;")
        self.info.setWordWrap(False)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored,
                                QSizePolicy.Policy.Preferred)

        self.btn_start_tab = QToolButton()
        self.btn_start_tab.setText("Start")
        self.btn_start_tab.setToolTip("Show the Start page")
        self.btn_start_tab.setFixedHeight(22)
        self.btn_start_tab.setFixedWidth(56)
        self.btn_start_tab.clicked.connect(self._show_start_page)

        self.engine_label = QLabel(freecad_status_text())
        self.engine_label.setStyleSheet("color: #71717a; font-size: 11px;")
        self.engine_label.setToolTip(
            "Exact Solid runs FreeCADCmd.exe. The app looks beside itself, "
            "on the PATH, and in Program Files.")
        self.engine_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)

        self.cad_units_combo = QComboBox()
        for name, unit, factor in (("mm", "mm", 1.0),
                                   ("cm", "cm", 0.1),
                                   ("in", "in", 1.0 / 25.4)):
            self.cad_units_combo.addItem(name, (unit, factor))
        self.cad_units_combo.setToolTip(
            "The CAD unit shown for lengths: mm, cm or in.")
        self.cad_units_combo.setMaximumHeight(22)
        self.cad_units_combo.setMinimumWidth(56)
        self.cad_units_combo.setMaximumWidth(70)
        self.cad_units_combo.currentIndexChanged.connect(self._units_changed)

        self.dimension_combo = QComboBox()
        for count in (2, 3, 4):
            self.dimension_combo.addItem(str(count), count)
        self.dimension_combo.setToolTip(
            "How many decimals a length shows.")
        self.dimension_combo.setMaximumHeight(22)
        self.dimension_combo.setMinimumWidth(44)
        self.dimension_combo.setMaximumWidth(56)
        self.dimension_combo.currentIndexChanged.connect(self._units_changed)

        # The status bar of a 3D tab, as in FreeCAD: the Start button, the
        # message, the engine, and the CAD and Dimension boxes.
        cad_status = QStatusBar()
        cad_status.setObjectName("cadStatusBar")
        cad_status.setSizeGripEnabled(True)
        cad_status.setStyleSheet(
            "QStatusBar { border-top: 1px solid #3f3f46;"
            " background: #202024; }"
            "QStatusBar::item { border: none; }")
        cad_status.addWidget(self.btn_start_tab)
        cad_status.addWidget(self.info, 2)
        cad_status.addPermanentWidget(self.engine_label, 1)
        cad_status.addPermanentWidget(QLabel("CAD"))
        cad_status.addPermanentWidget(self.cad_units_combo)
        cad_status.addPermanentWidget(QLabel("Dimension"))
        cad_status.addPermanentWidget(self.dimension_combo)
        self.cad_status_bar = cad_status
        self.setStatusBar(cad_status)
        self.setCentralWidget(central)

        self.cad_unit = "mm"
        self.cad_factor = 1.0
        self.cad_decimals = 2

        self._sketch_shape_changed(0)
        self._place_nav_cube()
        self._set_workbench(WORKBENCHES_3D[0])
        self.refresh()

    # --- the FreeCAD frame -------------------------------------------------
    def _tool_button(self, label, slot, tip="", icon=None):
        button = QToolButton()
        button.setText(label)
        button.setAutoRaise(True)
        if icon:
            self._set_tool_icon(button, icon)
        else:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(lambda _checked=False, fn=slot: fn())
        return button

    @staticmethod
    def _set_tool_icon(button, icon):
        """Show the FreeCAD icon alone, as FreeCAD toolbars do.

        The tool name stays on the button as its tooltip.
        """
        button.setIcon(cad_icon(icon))
        button.setIconSize(QSize(24, 24))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setFixedSize(32, 30)
        if not button.toolTip():
            button.setToolTip(button.text())
        return button

    def _not_yet(self, label):
        """Say that a FreeCAD tool is not in this tab yet."""
        self.info.setText(
            label + " is not in this tab yet. Use Exact Solid for the true "
            "geometry, or Open in FreeCAD to run the full program.")

    def _cad_actions(self):
        """The FreeCAD buttons that do the work in this tab."""
        return {
            "Measure": self.measure_shape,
            "Mass properties": self.mass_properties,
            "Align to selection": self.fit_selection,
            "Validate Sketch": self._show_sketch_info,
            "Create SubShapeBinder": self.duplicate,
            "Link": self.duplicate,
            "Mirrored": lambda: self.pattern_shapes("mirror"),
            "Linear Pattern": lambda: self.pattern_shapes("linear"),
            "Polar Pattern": lambda: self.pattern_shapes("circular"),
            "Circular Pattern": lambda: self.pattern_shapes("circular"),
            "Point Pattern": lambda: self.pattern_shapes("grid"),
            "MultiTransform": lambda: self.pattern_shapes("linear"),
        }

    def _sw_actions(self):
        """The SolidWorks tools that do the work in this tab."""
        return {
            "Hole Wizard": lambda: self.hole_wizard("counterbore"),
            "Advanced Hole": lambda: self.hole_wizard("countersink"),
            "Linear Pattern": lambda: self.pattern_shapes("linear"),
            "MultiTransform": lambda: self.pattern_shapes("linear"),
            "Circular Pattern": lambda: self.pattern_shapes("circular"),
            "Polar Pattern": lambda: self.pattern_shapes("circular"),
            "Mirror": lambda: self.pattern_shapes("mirror"),
            "Mirrored": lambda: self.pattern_shapes("mirror"),
            "Point Pattern": lambda: self.pattern_shapes("grid"),
            "Standard 3 View & Model View":
                lambda: self.drawing_sheet_view("3view"),
            "Projected & Auxiliary View":
                lambda: self.drawing_sheet_view("projected"),
            "Section & Aligned Section View":
                lambda: self.drawing_sheet_view("section"),
            "Detail View": lambda: self.drawing_sheet_view("detail"),
            "Model Items": lambda: self.drawing_sheet_view("model"),
            "Base Flange/Tab": self.sheet_metal_base,
            "Edge Flange": self.sheet_metal_flange,
            "Flatten": self.sheet_metal_flatten,
            "Structural Member": self.strut_member,
            "End Cap": self.strut_end_cap,
            "Gusset": self.strut_gusset,
            "Cut List Management": self.strut_cut_list,
            "Tooling Split": self.mold_tooling_split,
            "Core": self.mold_core,
            "Parting Lines": self.mold_parting_line,
            "SOLIDWORKS Simulation & Motion": self.simulation_static,
            "SOLIDWORKS Flow Simulation": self.flow_pipe,
            "SOLIDWORKS CAM, Plastics & Inspection": self.cam_profile,
            "Visualize, Composer & PDM": self.pdm_check_in_action,
            "Compare Documents": self.pdm_compare_action,
            "Planar Surface": self.surface_planar_shape,
            "Extruded Surface": self.surface_extruded_shape,
            "Revolved Surface": self.surface_revolved_shape,
            "Offset Surface": self.surface_offset_picked,
            "Knit Surface": self.surface_knit_picked,
            "Thicken": self.surface_thicken_picked,
            "Scale": self.scale_shape,
            "Combine": self.combine_shapes,
            "Move/Copy Bodies": self.move_copy_body,
            "Delete/Keep Body": self.delete_keep_body,
            "Bounding Box": self.bounding_box,
            "Center of Mass": self.center_of_mass,
            "Centre of Mass": self.center_of_mass,
            "Mass Properties & Measure": self.mass_properties,
        }

    def _missing_button(self, label, icon):
        """A FreeCAD button: a real tool here, or the model goes to FreeCAD."""
        action = self._cad_actions().get(label)
        if action is not None:
            return self._tool_button(label, action, label, icon=icon)
        return self._tool_button(
            label, lambda name=label: self._sw_handoff(name),
            label + " (the model goes to FreeCAD)", icon=icon)

    def _sw_handoff(self, label, description=""):
        """Open the model in FreeCAD, which has the tool this tab lacks."""
        gui = find_freecad_gui()
        if not gui:
            self.info.setText(
                label + ": " + description + " This tool runs in FreeCAD, and "
                "FreeCAD is not installed. Get it from freecad.org.")
            return None
        solid = build_solid_mesh(self.scene)
        if solid is None or not len(solid):
            self.info.setText(label + ": add a solid shape first, then press "
                                     "it again.")
            return None
        folder = tempfile.mkdtemp(prefix="omp_freecad_model_")
        path = os.path.join(folder, "model.stl")
        write_stl_triangles(path, solid, label)
        command = list(gui) if isinstance(gui, (list, tuple)) else [gui]
        try:
            subprocess.Popen(command + [path])
        except Exception as exc:
            self.info.setText("FreeCAD did not start: %s" % exc)
            return None
        self.info.setText(
            label + ": the model is open in FreeCAD, which has this tool. "
            "This tab has no engine for it.")
        return path

    def _sw_tool(self, label, description):
        """A tool this tab has no engine for: the model goes to FreeCAD."""
        return self._sw_handoff(label, description)

    def _sw_button(self, label, description):
        """A SolidWorks tool button: a real tool where this tab has one."""
        action = self._sw_actions().get(label)
        if action is not None:
            return self._tool_button(label, action, description,
                                     icon="sw:" + label)
        return self._tool_button(
            label, lambda: self._sw_tool(label, description),
            description, icon="sw:" + label)

    def _toolbar_separator(self):
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        line.setStyleSheet("color: #3f3f46;")
        return line

    def _menu_button(self, label, icon, items):
        """A FreeCAD group button: one icon, and a menu of its tools."""
        button = QToolButton()
        button.setText(label)
        button.setAutoRaise(True)
        self._set_tool_icon(button, icon)
        button.setToolTip(label)
        menu = QMenu(button)
        for text, slot in items:
            action = menu.addAction(text)
            action.triggered.connect(lambda _checked=False, fn=slot: fn())
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        if items:
            # A plain click runs the first tool, as FreeCAD does.
            button.clicked.connect(
                lambda _checked=False, fn=items[0][1]: fn())
        return button

    def _view_items(self):
        """The standard views, in FreeCAD's menu order."""
        return [("Isometric", lambda: self.look(-38.0, 24.0)),
                ("Front", lambda: self.look(0.0, 0.0)),
                ("Top", lambda: self.look(0.0, 89.0)),
                ("Right", lambda: self.look(-90.0, 0.0)),
                ("Rear", lambda: self.look(180.0, 0.0)),
                ("Bottom", lambda: self.look(0.0, -89.0)),
                ("Left", lambda: self.look(90.0, 0.0))]

    def _toolbar_group(self, title, widgets):
        """One FreeCAD toolbar: a strip of buttons that you can move.

        FreeCAD makes a QToolBar for each group. The strip drags to another
        place, floats in its own window, and docks on any side of the window.
        The name of the toolbar shows as a tooltip, not as a title.
        """
        bar = QToolBar(title, self)
        bar.setObjectName("cadToolbar_" + re.sub(r"\W+", "_", title))
        bar.setWindowTitle(title)
        bar.setMovable(True)
        bar.setFloatable(True)
        bar.setAllowedAreas(Qt.ToolBarArea.AllToolBarAreas)
        bar.setIconSize(QSize(24, 24))
        bar.setToolTip("[" + title + "]")
        bar.setStyleSheet(
            "QToolBar { border: none; background: transparent;"
            " spacing: 1px; padding: 0px; }"
            "QToolBar QToolButton { padding: 0px; margin: 0px;"
            " border: none; }"
            "QToolBar QToolButton::menu-indicator {"
            " subcontrol-position: bottom right; width: 7px; height: 7px; }"
            "QToolBar::handle:horizontal { width: 9px; }")
        # Keep the strip as wide as its buttons. FreeCAD's strips do not
        # stretch across the whole row.
        bar.setSizePolicy(QSizePolicy.Policy.Maximum,
                          QSizePolicy.Policy.Fixed)
        for widget in widgets:
            bar.addWidget(widget)
        # A FreeCAD toolbar is as wide as its buttons. A main window would
        # stretch it and spread the buttons over the whole row.
        bar.setMaximumWidth(bar.sizeHint().width())
        self.toolbar_rows.append(bar)
        return bar

    def toolbar_sides(self):
        """The side of each toolbar, for a check or a message."""
        return [(bar.windowTitle(), self.toolBarArea(bar).name)
                for bar in self.toolbar_rows]

    def _shape_button(self, label, kind, name, icon=None):
        return self._tool_button(
            label, lambda: self.add_shape(kind, name),
            "Add a " + name.lower() + " on the working plane",
            icon=icon or kind)

    def _sketch_button(self, label, shape):
        def run():
            index = self.sketch_shape.findData(shape)
            if index >= 0:
                self.sketch_shape.setCurrentIndex(index)
            self.new_sketch()
        return self._tool_button(label, run, "A sketch with this outline",
                                 icon=shape)

    def _add_shape_tool(self, kind, name, subtractive=False):
        def run():
            if subtractive and not self.btn_hole.isChecked():
                self.btn_hole.setChecked(True)
            self.add_shape(kind, name)
        return run

    def _primitive_menu(self, label, icon, subtractive=False):
        """A FreeCAD primitive group button: one icon and its menu."""
        items = [(text, self._add_shape_tool(kind, text, subtractive))
                 for text, kind in (("Box", "box"), ("Cylinder", "cylinder"),
                                    ("Sphere", "sphere"), ("Cone", "cone"),
                                    ("Torus", "torus"))]
        return self._menu_button(label, icon, items)

    def _sw_module_bars(self, workbench):
        """The SolidWorks bars of one module: one bar for each category.

        The lines are made by _pack_toolbars, which fills them as a hand-made
        layout does.
        """
        groups = SOLIDWORKS_BY_WORKBENCH.get(workbench)
        if groups is None:
            return []
        made = []
        for title, tools in groups:
            widgets = [self._sw_button(tool, text) for tool, text in tools
                       if tool not in SOLIDWORKS_HAVE]
            if widgets:
                made.append(self._toolbar_group(title, widgets))
        for bar in made:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        return made

    def _build_workbench_toolbars(self, workbench):
        """The tools of one workbench, named as in FreeCAD."""
        groups = SOLIDWORKS_BY_WORKBENCH.get(workbench)
        if groups is not None:
            return self._sw_module_bars(workbench)
        bars = []

        if workbench == "Part Design":
            self.btn_hole = QToolButton()
            self.btn_hole.setText("Hole")
            self.btn_hole.setCheckable(True)
            self._set_tool_icon(self.btn_hole, "hole")
            self.btn_hole.setToolTip("The shape cuts away the solids it touches")
            self.btn_hole.toggled.connect(self._set_hole)
            self.btn_combine = self._tool_button(
                "Boolean", self.combine_shapes,
                "Cut the picked shapes out of the first solid and make one new "
                "shape", icon="boolean")
            helper = self._toolbar_group(
                "Part Design Helper Features",
                [self._tool_button("Create Body", self.group_shapes,
                                   "Put the picked shapes into one named body",
                                   icon="body"),
                 self._menu_button("Create Sketch", "sketch",
                                   [("Sketch on the picked plane", self.add_sketch),
                                    ("Edit the sketch numbers", self._open_tasks)]),
                 self._missing_button("Validate Sketch", "validate"),
                 self._tool_button("Check Geometry", self.check_geometry,
                                   "Report the size and the triangle count",
                                   icon="check"),
                 self._missing_button("Create SubShapeBinder", "binder"),
                 self._tool_button("Clone", self.duplicate,
                                   "Copy the picked shapes", icon="clone")])
            modeling = self._toolbar_group(
                "Part Design Modeling Features",
                [self._tool_button("Pad", self.pad_sketch,
                                   "Add material from the picked sketch",
                                   icon="pad"),
                 self._missing_button("Revolution", "revolution"),
                 self._missing_button("Additive Loft", "add_loft"),
                 self._missing_button("Additive Pipe", "add_pipe"),
                 self._missing_button("Additive Helix", "add_helix"),
                 self._primitive_menu("Additive primitives", "add_box"),
                 self._toolbar_separator(),
                 self._tool_button("Pocket", self.pocket_sketch,
                                   "Cut material with the picked sketch",
                                   icon="pocket"),
                 self.btn_hole,
                 self._missing_button("Groove", "groove"),
                 self._missing_button("Subtractive Loft", "sub_loft"),
                 self._missing_button("Subtractive Pipe", "sub_pipe"),
                 self._missing_button("Subtractive Helix", "sub_helix"),
                 self._primitive_menu("Subtractive primitives", "sub_box",
                                      subtractive=True),
                 self._toolbar_separator(),
                 self.btn_combine])
            dress = self._toolbar_group(
                "Part Design Dress-Up Features",
                [self._tool_button("Fillet", self._open_dress_up,
                                   "Round the edges: set the size in the Tasks tab",
                                   icon="fillet"),
                 self._tool_button("Chamfer", self._open_dress_up,
                                   "Cut the edges: set the size in the Tasks tab",
                                   icon="chamfer"),
                 self._missing_button("Draft", "draft"),
                 self._tool_button("Thickness", self._open_dress_up,
                                   "Hollow the shape: set the wall in the Tasks tab",
                                   icon="thickness"),
                 self._missing_button("Defeaturing", "defeaturing")])
            transform = self._toolbar_group(
                "Part Design Transformation Features",
                [self._missing_button("Mirrored", "mirrored"),
                 self._missing_button("Linear Pattern", "linear_pattern"),
                 self._missing_button("Polar Pattern", "polar_pattern"),
                 self._missing_button("Circular Pattern", "circular_pattern"),
                 self._missing_button("Path Pattern", "path_pattern"),
                 self._missing_button("Point Pattern", "point_pattern"),
                 self._missing_button("MultiTransform", "multi_transform")])
            bars = [helper, modeling, dress, transform]
        elif workbench == "Sketcher":
            geometry = self._toolbar_group(
                "Sketcher Geometries",
                [self._sketch_button("Create Rectangle", "rect"),
                 self._sketch_button("Create Circle", "circle"),
                 self._sketch_button("Create Polygon", "polygon")])
            equal = QToolButton()
            equal.setText("Equal Sides")
            equal.setCheckable(True)
            self._set_tool_icon(equal, "equal")
            equal.setToolTip("Keep the width and the height equal")
            equal.toggled.connect(self.sketch_equal.setChecked)
            self.sketch_equal.toggled.connect(equal.setChecked)
            constraints = self._toolbar_group(
                "Sketcher Constraints",
                [equal, self._tool_button("Delete Constraint",
                                          self.delete_constraint,
                                          "Remove the picked constraint",
                                          icon="constraint_off")])
            bars = [geometry, constraints,
                    self._toolbar_group(
                        "Sketcher Tools",
                        [self._tool_button("Close Sketch", self._open_tasks,
                                           "Open the sketch numbers",
                                           icon="close")])]
            # The SolidWorks sketching tools sit in this workbench too, so one
            # entry of the box holds both sets of bars.
            bars.extend(self._sw_module_bars("SW Sketching"))
        else:
            cut = self._tool_button(
                "Cut", self.combine_shapes,
                "Cut the picked shapes out of the first solid", icon="cut")
            primitives = self._toolbar_group(
                "Part Primitives",
                [self._shape_button("Box", "box", "Box", "part_box"),
                 self._shape_button("Cylinder", "cylinder", "Cylinder",
                                    "part_cylinder"),
                 self._shape_button("Sphere", "sphere", "Sphere",
                                    "part_sphere"),
                 self._shape_button("Cone", "cone", "Cone", "part_cone"),
                 self._shape_button("Torus", "torus", "Torus",
                                    "part_torus")])
            bars = [primitives,
                    self._toolbar_group("Part Booleans", [cut])]
        for bar in bars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        return bars

    def _build_common_toolbars(self):
        """The toolbars that stay on every workbench, as in FreeCAD.

        FreeCAD lists File, Edit, Workbench, View, Structure and Help for
        every workbench. This app holds two rows of them, then the tools of
        the workbench below.
        """
        app = self.app_ref
        self.btn_undo = self._tool_button("Undo", self.undo, "Step back",
                                         icon="undo")
        self.btn_redo = self._tool_button("Redo", self.redo, "Step forward",
                                         icon="redo")
        self.btn_dup = self._tool_button("Duplicate", self.duplicate,
                                         icon="duplicate")
        self.btn_del = self._tool_button("Delete", self.delete, icon="delete")
        self.btn_group = self._tool_button(
            "Create Body", self.group_shapes,
            "Put the picked shapes into one named body", icon="body")
        self.btn_ungroup = self._tool_button("Ungroup", self.ungroup_shapes,
                                            icon="ungroup")
        self.btn_group_show = QToolButton()
        self.btn_group_show.setText("Show Body")
        self.btn_group_show.setCheckable(True)
        self._set_tool_icon(self.btn_group_show, "show_body")
        self.btn_group_show.setToolTip("Show or hide the picked body")
        self.btn_group_show.toggled.connect(self._toggle_group_shown)
        self.btn_import = self._tool_button(
            "Import", self.import_stl, "Open an STL or OBJ file",
            icon="import")
        self.btn_export = self._tool_button(
            "Export STL", self.export_stl, "Save the shapes as an STL file",
            icon="export")
        self.btn_export_obj = self._tool_button(
            "Export OBJ", self.export_obj, "Save the shapes as an OBJ file",
            icon="export_obj")
        self.btn_clear = self._tool_button("Clear All", self.clear,
                                          icon="clear")

        file_bar = self._toolbar_group(
            "File",
            [self._tool_button("New", lambda: app._open_object_editor(),
                               "A new empty 3D document", icon="new"),
             self._tool_button("Open", lambda: app.open_3d_object(),
                               "Open an STL or OBJ file in a new tab",
                               icon="open"),
             self._tool_button("Save", lambda: app.save_project(),
                               "Save the project", icon="save"),
             self.btn_import, self.btn_export, self.btn_export_obj,
             self.btn_clear])
        edit_bar = self._toolbar_group(
            "Edit", [self.btn_undo, self.btn_redo, self._toolbar_separator(),
                     self._tool_button("Refresh", self.refresh,
                                       "Rebuild the view", icon="refresh")])
        work_bar = self._toolbar_group("Workbench", [self.workbench_combo])
        view_bar = self._toolbar_group(
            "View",
            [self._tool_button("Fit all", self.fit_view,
                               "Fit everything in the view", icon="fit"),
             self._tool_button("Fit selection", self.fit_selection,
                               "Fit the picked shape in the view",
                               icon="fit_selection"),
             self._menu_button("Standard views", "view_group",
                               self._view_items()),
             self._missing_button("Align to selection", "align"),
             self._missing_button("Draw style", "draw_style"),
             self._missing_button("Measure", "measure"),
             self._missing_button("Mass properties", "mass")])
        structure_bar = self._toolbar_group(
            "Structure",
            [self._tool_button("Part", self.new_body,
                               "A new empty part with its Origin planes",
                               icon="part_container"),
             self._tool_button("Group", self.group_shapes,
                               "Put the picked shapes in a named group",
                               icon="group"),
             self._missing_button("Link", "link"),
             self._missing_button("Var set", "varset"),
             self.btn_group, self.btn_ungroup, self.btn_group_show])
        help_bar = self._toolbar_group(
            "Help",
            [self._tool_button("What's this?", app._show_help,
                               "Shortcuts and tool guide", icon="whats_this")])

        bars = [file_bar, edit_bar, work_bar, view_bar, structure_bar,
                help_bar]
        for bar in bars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        self.common_bar = bars[0]
        return bars

    def eventFilter(self, watched, event):
        if watched is getattr(self, "view", None) and \
                event.type() == QEvent.Type.Resize:
            self._place_nav_cube()
        return super().eventFilter(watched, event)

    def _place_nav_cube(self):
        cube = getattr(self, "nav_cube", None)
        if cube is None:
            return
        cube.move(max(6, self.view.width() - cube.width() - 12), 34)
        cube.raise_()

    def _set_workbench(self, name):
        """Show the toolbars of one workbench, as FreeCAD does."""
        self.current_workbench = name
        for workbench, bars in self.workbench_toolbars.items():
            for bar in bars:
                bar.setVisible(workbench == name)
        self._pack_toolbars()

    def _top_bars(self):
        """The bars of the top toolbar area, in their order."""
        area = Qt.ToolBarArea.TopToolBarArea
        return [bar for bar in self.toolbar_rows
                if bar.isVisible() and not bar.isFloating()
                and self.toolBarArea(bar) == area]

    def _pack_toolbars(self):
        """Fill the toolbar rows the way a layout made by hand does.

        A row holds bars until the next one would not fit, then a new row
        starts. FreeCAD fills its rows the same way. A row that is filled in
        this way does not squeeze its bars, so no button hides in the chevron
        menu at the end of a row.
        """
        if getattr(self, "_packing", False):
            return
        self._packing = True
        try:
            area = Qt.ToolBarArea.TopToolBarArea
            bars = self._top_bars()
            if not bars:
                return
            # The same bars at the same width need no second pass: a pass that
            # changes the rows can resize the window and ask for another one.
            key = (self.current_workbench, self.width(),
                   tuple((bar.windowTitle(), bar.sizeHint().width())
                         for bar in bars))
            if key == getattr(self, "_pack_key", None):
                return
            self._pack_key = key
            room = max(160, self.width() - 24)
            used = 0
            for bar in bars:
                self.removeToolBarBreak(bar)
                width = bar.sizeHint().width()
                if used and used + width > room:
                    # The bar does not fit: it starts a new row.
                    self.addToolBarBreak(area)
                    used = width
                else:
                    used += width
                self.addToolBar(area, bar)
        finally:
            self._packing = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, "_packing", False):
            QTimer.singleShot(0, self._pack_toolbars)

    def _show_tasks(self):
        """Show the Tasks tab, as FreeCAD does when a tool needs it."""
        self.combo_tabs.setTabVisible(1, True)
        self.combo_tabs.setCurrentIndex(1)

    def _open_tasks(self):
        self._show_tasks()

    def _open_dress_up(self):
        self._show_tasks()
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        self.info.setText("Set the dress-up size in the Dress-Up Features box, "
                          "on the Tasks tab.")

    # --- the start page ---------------------------------------------------
    def _show_start_page(self):
        """Open the Start page again from the Start button."""
        page = self.start_page
        self._start_hidden = False
        self._start_shown = True
        page.refresh_lists(getattr(self.app_ref, "recent_files", []))
        page.setVisible(True)
        self.view.setVisible(False)
        self.nav_cube.setVisible(False)
        self.info.setText("Start page. Pick a tile, a recent file or an "
                          "example.")

    def _units_changed(self, _index=0):
        """Read the CAD and Dimension boxes into the length format."""
        unit, factor = self.cad_units_combo.currentData()
        self.cad_unit = unit
        self.cad_factor = factor
        self.cad_decimals = int(self.dimension_combo.currentData() or 2)
        self.refresh()
        names = {"mm": "millimetres", "cm": "centimetres", "in": "inches"}
        self.info.setText(
            "Lengths show in %s, with %d decimal(s)."
            % (names.get(unit, unit), self.cad_decimals))

    def _fmt_mm(self, value):
        """One length in the unit and decimals the status bar shows."""
        return "%.*f %s" % (self.cad_decimals, float(value) * self.cad_factor,
                             self.cad_unit)

    def _set_start_hidden(self, hidden):
        self._start_hidden = bool(hidden)
        self._update_start_page()

    def _update_start_page(self):
        """Show the FreeCAD start page while the scene is empty."""
        page = getattr(self, "start_page", None)
        if page is None:
            return
        empty = not self.scene.objects and not self.scene.assemblies
        show = empty and not getattr(self, "_start_hidden", False)
        if getattr(self, "_start_shown", None) != show:
            self._start_shown = show
            page.setVisible(show)
            self.view.setVisible(not show)
            cube = getattr(self, "nav_cube", None)
            if cube is not None:
                cube.setVisible(not show)
        if show:
            page.refresh_lists(getattr(self.app_ref, "recent_files", []))
        else:
            self._place_nav_cube()

    def _start_action(self, key, payload=None):
        """Do what a tile, a card or the footer button asks for."""
        if key == "body":
            self.new_body("Body")
        elif key == "assembly":
            self.new_body("Assembly")
        elif key == "draft":
            index = self.sketch_plane.findData("xy")
            if index >= 0:
                self.sketch_plane.setCurrentIndex(index)
            self.sketch_shape.setCurrentIndex(0)
            self.new_sketch()
        elif key == "bim":
            self._new_wall()
        elif key == "empty":
            self._start_hidden = True
            self._update_start_page()
            self.info.setText("Blank 3D file. The toolbar is ready for a shape.")
        elif key == "open":
            self.app_ref.open_3d_object()
        elif key == "recent":
            if isinstance(payload, str) and os.path.isfile(payload):
                self.app_ref.open_3d_object(payload)
            else:
                self.info.setText("That file is not on the disk any more.")
        elif key == "example":
            self._load_example(payload)

    def new_body(self, label="Body"):
        """Make an empty body with its Origin planes, as FreeCAD does."""
        self.scene.begin()
        name = label
        if name in self.scene.assemblies:
            count = 2
            while "%s %d" % (label, count) in self.scene.assemblies:
                count += 1
            name = "%s %d" % (label, count)
        self.scene.assemblies[name] = {"visible": True,
                                       "rot": [0.0, 0.0, 0.0],
                                       "empty": True}
        self.scene.touch()
        self.scene._last_push = 0.0
        self.selected_group = name
        self.scene.selected = -1
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            "New body “%s”. Pick a plane under Origin, then press "
            "Create Sketch." % name)
        return name

    def _new_wall(self):
        """BIM needs its own workbench, so start the file with a plain wall."""
        self.scene.begin()
        wall = self.scene.add("box", "Wall")
        wall.size = [2400.0, 120.0, 2700.0]
        wall.color = "#d6cbb8"
        set_object_bottom(wall, 0.0)
        self.scene.touch()
        self.scene._last_push = 0.0
        self.selected_group = None
        self.after_scene_change(True)
        self.info.setText("A 2400 x 120 x 2700 mm wall stands on the floor. "
                          "This version has no BIM workbench, so the wall is a box.")

    def _load_example(self, key):
        """Open one of the sample scenes as a new body."""
        scene = build_example(key)
        self.scene.begin()
        self.scene.objects = scene.objects
        self.scene.assemblies = scene.assemblies
        self.scene.counters = scene.counters
        self.scene.selected = -1
        self.selected_group = None
        self.scene.touch()
        self.scene._last_push = 0.0
        self.after_scene_change(True)
        self.fit_view()
        title = {k: t for t, _note, k in START_EXAMPLES}.get(key, "Example")
        self.app_status_note(title)

    def app_status_note(self, title):
        self.app_ref.status_label.setText(
            "%s is open as a body. Press Exact Solid to rebuild it in FreeCAD."
            % title)

    def _build_combo_view(self):
        """The left panel of FreeCAD: Model and Tasks on two tabs."""
        panel = QWidget()
        panel.setFixedWidth(280)
        wrap = QVBoxLayout(panel)
        wrap.setContentsMargins(0, 0, 0, 0)
        self.combo_tabs = QTabWidget()

        model = QWidget()
        model_layout = QVBoxLayout(model)
        model_layout.setContentsMargins(2, 2, 2, 2)
        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        # FreeCAD's tree has no header and draws its own row background.
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setStyleSheet(FREECAD_TREE_STYLE)
        self.tree.setItemDelegate(FreeCadTreeDelegate(self.tree))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setToolTip("Ctrl+click or Shift+click to pick several shapes, "
                             "then press Create Body.")
        self.tree.itemSelectionChanged.connect(self._tree_selection_changed)
        self.tree.itemDoubleClicked.connect(self._tree_double_clicked)
        split.addWidget(self.tree)
        self.prop_tabs = QTabWidget()
        self.prop_data = self._make_prop_table()
        self.prop_view = self._make_prop_table()
        self.prop_tabs.addTab(self.prop_data, "Data")
        self.prop_tabs.addTab(self.prop_view, "View")
        split.addWidget(self.prop_tabs)
        split.setSizes([300, 220])
        model_layout.addWidget(split)
        self.combo_tabs.addTab(model, "Model")
        self.combo_tabs.addTab(self._build_tasks_page(), "Tasks")
        # FreeCAD shows the Tasks tab only when a tool opens a task panel.
        self.combo_tabs.setTabVisible(1, False)
        wrap.addWidget(self.combo_tabs)
        return panel

    def _make_prop_table(self):
        """A property table drawn the FreeCAD way: two columns, thin lines."""
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Property", "Value"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setStyleSheet(FREECAD_TABLE_STYLE)
        table.setItemDelegate(FreeCadPropertyDelegate(table))
        table.verticalHeader().setDefaultSectionSize(22)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setHighlightSections(False)
        return table

    def _build_tasks_page(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(4, 4, 4, 4)
        column.setSpacing(5)

        self.fields = {}
        for group_name, keys, labels, low, high in (
                ("Placement", ("x", "y", "z"), ("X", "Y", "Z"), -500.0, 500.0),
                ("Angle", ("rx", "ry", "rz"), ("X", "Y", "Z"), -360.0, 360.0),
                ("Length, Width, Height", ("sx", "sy", "sz"), ("X", "Y", "Z"),
                 1.0, 500.0)):
            box = QGroupBox(group_name)
            row = QHBoxLayout(box)
            row.setSpacing(3)
            for key, label in zip(keys, labels):
                col = QVBoxLayout()
                tag = QLabel(label)
                tag.setStyleSheet("color: #a1a1aa;")
                spin = QDoubleSpinBox()
                spin.setRange(low, high)
                spin.setDecimals(1)
                spin.setSingleStep(1.0)
                spin.setKeyboardTracking(False)
                spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                spin.setMinimumWidth(62)
                spin.valueChanged.connect(self._field_changed)
                if key == "z":
                    spin.setToolTip("Height of the bottom of the shape above the "
                                    "working plane. 0 means it stands on the plane.")
                col.addWidget(tag)
                col.addWidget(spin)
                row.addLayout(col)
                self.fields[key] = spin
            column.addWidget(box)

        resize_row = QHBoxLayout()
        resize_row.addWidget(QLabel("Handle"))
        self.resize_combo = QComboBox()
        for text, key in (("All axes", -1), ("X only", 0), ("Y only", 1),
                          ("Z only", 2)):
            self.resize_combo.addItem(text, key)
        self.resize_combo.setToolTip("The axis that the green handle changes")
        resize_row.addWidget(self.resize_combo)
        column.addLayout(resize_row)

        shape_box = QGroupBox("Dress-Up Features")
        shape_form = QGridLayout(shape_box)
        shape_form.setSpacing(3)
        self.mod_fields = {}
        for row_number, (key, label, tip) in enumerate((
                ("fillet", "Fillet", "Round the edges of a box"),
                ("chamfer", "Chamfer", "Cut the edges of a box at 45 degrees"),
                ("shell", "Thickness", "Hollow the shape, with this wall thickness"),
                ("thread", "Thread pitch", "Add a helical thread to a cylinder"),
                ("thread_depth", "Thread depth", "How deep the thread ridge is"))):
            tag = QLabel(label)
            tag.setStyleSheet("color: #a1a1aa;")
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 60.0 if key != "thread_depth" else 10.0)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(62)
            spin.setToolTip(tip)
            spin.valueChanged.connect(self._mod_changed)
            shape_form.addWidget(tag, row_number, 0)
            shape_form.addWidget(spin, row_number, 1)
            self.mod_fields[key] = spin
        column.addWidget(shape_box)

        sketch_box = QGroupBox("Sketch")
        sketch_form = QGridLayout(sketch_box)
        sketch_form.setSpacing(3)
        self.sketch_plane = QComboBox()
        for text, key in (("XY floor", "xy"), ("XZ front", "xz"), ("YZ side", "yz")):
            self.sketch_plane.addItem(text, key)
        self.sketch_shape = QComboBox()
        for text, key in (("Rectangle", "rect"), ("Circle", "circle"),
                          ("Polygon", "polygon")):
            self.sketch_shape.addItem(text, key)
        self.sketch_sides = QSpinBox()
        self.sketch_sides.setRange(3, 12)
        self.sketch_sides.setValue(6)
        self.sketch_sides.setToolTip("A regular polygon keeps equal sides and "
                                     "equal angles")
        self.sketch_w = QDoubleSpinBox()
        self.sketch_h = QDoubleSpinBox()
        self.sketch_d = QDoubleSpinBox()
        for spin, value, top in ((self.sketch_w, 30.0, 300.0),
                                 (self.sketch_h, 20.0, 300.0),
                                 (self.sketch_d, 10.0, 300.0)):
            spin.setRange(1.0, top)
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(62)
            spin.setValue(value)
        self.sketch_shape.currentIndexChanged.connect(self._sketch_shape_changed)
        labels = (("Plane", self.sketch_plane), ("Shape", self.sketch_shape),
                  ("Sides", self.sketch_sides), ("Width", self.sketch_w),
                  ("Height", self.sketch_h), ("Pad", self.sketch_d))
        for row, (text, widget) in enumerate(labels):
            tag = QLabel(text)
            tag.setStyleSheet("color: #a1a1aa;")
            sketch_form.addWidget(tag, row, 0)
            sketch_form.addWidget(widget, row, 1)
        self.sketch_equal = QCheckBox("Equal sides")
        self.sketch_equal.setToolTip("Keep the width and the height equal")
        sketch_form.addWidget(self.sketch_equal, len(labels), 0, 1, 2)
        self.sketch_note = QLabel("The edges stay horizontal and vertical. The "
                                  "numbers set the sketch, so it stays exact.")
        self.sketch_note.setStyleSheet("color: #a1a1aa;")
        self.sketch_note.setWordWrap(True)
        sketch_form.addWidget(self.sketch_note, len(labels) + 1, 0, 1, 2)
        column.addWidget(sketch_box)

        feature_box = QGroupBox("Feature")
        feature_row = QHBoxLayout(feature_box)
        feature_row.addWidget(QLabel("Depth"))
        self.pad_depth_field = QDoubleSpinBox()
        self.pad_depth_field.setRange(0.5, 500.0)
        self.pad_depth_field.setDecimals(1)
        self.pad_depth_field.setKeyboardTracking(False)
        self.pad_depth_field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.pad_depth_field.valueChanged.connect(self._pad_depth_changed)
        feature_row.addWidget(self.pad_depth_field)
        feature_row.addWidget(self._tool_button("Rebuild", self._rebuild_feature))
        column.addWidget(feature_box)

        pattern_box = QGroupBox("Pattern")
        pattern_form = QGridLayout(pattern_box)
        pattern_form.setSpacing(3)
        self.sw_copies = QSpinBox()
        self.sw_copies.setRange(1, 50)
        self.sw_copies.setValue(3)
        self.sw_copies.setToolTip("How many copies a pattern makes")
        self.sw_spacing = QDoubleSpinBox()
        self.sw_spacing.setRange(0.5, 300.0)
        self.sw_spacing.setDecimals(1)
        self.sw_spacing.setValue(5.0)
        self.sw_spacing.setToolTip("The distance between two copies, in mm")
        self.sw_angle_step = QDoubleSpinBox()
        self.sw_angle_step.setRange(1.0, 180.0)
        self.sw_angle_step.setDecimals(1)
        self.sw_angle_step.setValue(45.0)
        self.sw_angle_step.setToolTip("The angle between two copies, in degrees")
        for spin in (self.sw_spacing, self.sw_angle_step):
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(62)
        for number, (text, widget) in enumerate((
                ("Copies", self.sw_copies), ("Spacing", self.sw_spacing),
                ("Step", self.sw_angle_step))):
            tag = QLabel(text)
            tag.setStyleSheet("color: #a1a1aa;")
            pattern_form.addWidget(tag, number, 0)
            pattern_form.addWidget(widget, number, 1)
        column.addWidget(pattern_box)

        tasks_box = QGroupBox("Sketch Constraints")
        tasks_column = QVBoxLayout(tasks_box)
        self.sketch_info = QLabel("No sketch yet. Press Create Sketch.")
        self.sketch_info.setWordWrap(True)
        self.sketch_info.setStyleSheet("color: #a1a1aa;")
        tasks_column.addWidget(self.sketch_info)
        self.constraint_list = QListWidget()
        self.constraint_list.setMinimumHeight(90)
        self.constraint_list.setToolTip("The constraints that hold the sketch. "
                                        "Pick one and press Delete Constraint.")
        tasks_column.addWidget(self.constraint_list)
        task_row = QHBoxLayout()
        task_row.addWidget(self._tool_button("Line", self.add_loose_line,
                                             "Add a line to the sketch"))
        task_row.addWidget(self._tool_button("Pad", self.pad_sketch,
                                             "Add material from the sketch"))
        task_row.addWidget(self._tool_button("Pocket", self.pocket_sketch,
                                             "Cut material with the sketch"))
        task_row.addWidget(self._tool_button("Delete Constraint",
                                             self.delete_constraint))
        tasks_column.addLayout(task_row)
        column.addWidget(tasks_box)

        snap_row = QHBoxLayout()
        snap_row.addWidget(QLabel("Snap"))
        self.snap_combo = QComboBox()
        for text, value in (("Off", 0.0), ("1 mm", 1.0), ("5 mm", 5.0),
                            ("10 mm", 10.0)):
            self.snap_combo.addItem(text, value)
        self.snap_combo.setCurrentIndex(1)
        self.snap_combo.currentIndexChanged.connect(self._snap_changed)
        snap_row.addWidget(self.snap_combo)
        column.addLayout(snap_row)
        column.addStretch()
        page.setWidget(inner)
        return page

    # --- tree and property view -------------------------------------------
    def row_count(self):
        return len(self._row_items)

    def row_text(self, row):
        if 0 <= row < len(self._row_items):
            return self._row_items[row].text(0)
        return ""

    def select_row(self, row):
        if 0 <= row < len(self._row_items):
            self.tree.setCurrentItem(self._row_items[row])

    def extend_selection(self, row):
        if 0 <= row < len(self._row_items):
            self._row_items[row].setSelected(True)

    def selected_rows(self):
        rows = []
        for item in self.tree.selectedItems():
            try:
                rows.append(self._row_data[self._row_items.index(item)])
            except ValueError:
                continue
        return rows

    def _tree_selection_changed(self):
        if self._syncing:
            return
        items = self.tree.selectedItems()
        if not items:
            return
        marker = items[0].data(0, Qt.ItemDataRole.UserRole)
        if isinstance(marker, str) and marker.startswith("plane:"):
            key = marker.split(":", 1)[1]
            index = self.sketch_plane.findData(key)
            if index >= 0:
                self.sketch_plane.setCurrentIndex(index)
            self.info.setText("%s picked. Press Create Sketch to sketch on it."
                              % items[0].text(0))
            return
        try:
            row = self._row_items.index(items[0])
        except ValueError:
            return
        self._row_clicked(row)

    def _tree_double_clicked(self, _item, _column):
        self._show_tasks()

    def _tree_changed_to_sketch(self):
        obj = self.scene.current()
        return obj is not None and obj.kind == "sketch"

    def _sync_tree_selection(self):
        row = self._row_for_selection()
        if row is None or row >= len(self._row_items):
            return
        item = self._row_items[row]
        if self.tree.currentItem() is item:
            return
        self._syncing = True
        try:
            self.tree.setCurrentItem(item)
        finally:
            self._syncing = False

    def _fill_props(self):
        """Fill the Data and View tables with FreeCAD's property groups."""
        for table in (self.prop_data, self.prop_view):
            table.setRowCount(0)
            table.clearSpans()
        group = self.selected_group
        obj = self.scene.current()
        if group is not None:
            info = self.scene.assemblies.get(group, {})
            centre = self._group_centre(group)
            rot = info.get("rot", [0.0, 0.0, 0.0])
            data = [("Base", None),
                    ("Label", group), ("Type", "Body"),
                    ("Shapes", str(len(self.scene.assembly_members(group)))),
                    ("Placement", None),
                    ("Placement.X (mm)", "%.3f" % centre[0]),
                    ("Placement.Y (mm)", "%.3f" % centre[1]),
                    ("Placement.Z (mm)", "%.3f" % self._group_bottom(group)),
                    ("Angle", None),
                    ("Angle.X (deg)", "%.3f" % float(rot[0])),
                    ("Angle.Y (deg)", "%.3f" % float(rot[1])),
                    ("Angle.Z (deg)", "%.3f" % float(rot[2]))]
            view = [("Base", None),
                    ("Visibility",
                     "true" if info.get("visible", True) else "false")]
        elif obj is not None:
            data = [("Base", None),
                    ("Label", obj.name),
                    ("Type", SHAPE_LABELS.get(obj.kind, obj.kind)),
                    ("Body", obj.assembly or "-"),
                    ("Dimensions", None),
                    ("Length (mm)", "%.3f" % obj.size[0]),
                    ("Width (mm)", "%.3f" % obj.size[1]),
                    ("Height (mm)", "%.3f" % obj.size[2]),
                    ("Placement", None),
                    ("Placement.X (mm)", "%.3f" % obj.pos[0]),
                    ("Placement.Y (mm)", "%.3f" % obj.pos[1]),
                    ("Placement.Z (mm)", "%.3f" % object_bottom(obj)),
                    ("Angle", None),
                    ("Angle.X (deg)", "%.3f" % obj.rot[0]),
                    ("Angle.Y (deg)", "%.3f" % obj.rot[1]),
                    ("Angle.Z (deg)", "%.3f" % obj.rot[2])]
            view = [("Base", None),
                    ("Visibility", "true" if obj.visible else "false"),
                    ("Pocket", "true" if obj.hole else "false"),
                    ("Shape", None),
                    ("Fillet (mm)", "%g" % obj.fillet),
                    ("Chamfer (mm)", "%g" % obj.chamfer),
                    ("Thickness (mm)", "%g" % obj.shell),
                    ("Thread (mm)", "%g" % obj.thread)]
        else:
            return
        for table, rows in ((self.prop_data, data), (self.prop_view, view)):
            table.setRowCount(len(rows))
            for index, (name, value) in enumerate(rows):
                item = QTableWidgetItem(name)
                if value is None:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setData(Qt.ItemDataRole.UserRole, "section")
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    table.setItem(index, 0, item)
                    table.setItem(index, 1, QTableWidgetItem(""))
                    table.setSpan(index, 0, 1, 2)
                    table.setRowHeight(index, 20)
                    continue
                item.setFlags(Qt.ItemFlag.ItemIsEnabled |
                              Qt.ItemFlag.ItemIsSelectable)
                value_item = QTableWidgetItem(str(value))
                value_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                table.setItem(index, 0, item)
                table.setItem(index, 1, value_item)
                table.setRowHeight(index, 22)
            table.resizeColumnToContents(0)
            table.setColumnWidth(0, max(160, min(210, table.columnWidth(0))))

    def check_geometry(self):
        """Report the size and the triangle count of the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        self.info.setText("%s: %s x %s x %s, %d triangles"
                          % (obj.name, self._fmt_mm(obj.size[0]),
                             self._fmt_mm(obj.size[1]),
                             self._fmt_mm(obj.size[2]), len(obj.mesh)))

    # --- the tools that work on this model --------------------------------
    def _picked_shapes(self):
        """The picked shapes, or the current one when nothing is picked."""
        picks = []
        for kind, value in self.selected_rows():
            if kind == "object" and 0 <= value < len(self.scene.objects):
                picks.append(self.scene.objects[value])
        if not picks:
            obj = self.scene.current()
            if obj is not None:
                picks = [obj]
        return picks

    def _add_copy(self, obj, pos, rot_z=0.0):
        """One more copy of a shape, with its own place."""
        clone = Obj3D.from_dict(obj.to_dict())
        clone.name = self.scene.next_name(obj.kind.capitalize())
        clone.pos = [float(pos[0]), float(pos[1]), float(pos[2])]
        clone.rot = [float(obj.rot[0]), float(obj.rot[1]),
                     float(obj.rot[2]) + float(rot_z)]
        self.scene.objects.append(clone)
        return clone

    def pattern_shapes(self, mode):
        """Repeat the picked shapes: linear, circular, mirror or grid."""
        picks = self._picked_shapes()
        if not picks:
            self.info.setText("Pick a shape to repeat first.")
            return
        copies = max(1, int(self.sw_copies.value()))
        step = float(self.sw_spacing.value())
        angle = float(self.sw_angle_step.value())
        self.scene.begin()
        made = 0
        for obj in picks:
            for number in range(1, copies + 1):
                if mode == "mirror":
                    if number > 1:
                        break
                    pos = [-obj.pos[0], obj.pos[1], obj.pos[2]]
                    self._add_copy(obj, pos, -2.0 * obj.rot[2])
                elif mode == "circular":
                    turn = np.radians(angle * number)
                    radius = float(np.hypot(obj.pos[0], obj.pos[1]))
                    heading = float(np.arctan2(obj.pos[1], obj.pos[0])) + turn
                    pos = [radius * np.cos(heading), radius * np.sin(heading),
                           obj.pos[2]]
                    self._add_copy(obj, pos, angle * number)
                elif mode == "grid":
                    corner = [(0, 0), (1, 0), (1, 1), (0, 1)][number % 4]
                    rows = number // 2
                    pos = [obj.pos[0] + step * (corner[0] - 0.5) * 2.0,
                           obj.pos[1] + step * (rows + corner[1] - 0.5) * 2.0,
                           obj.pos[2]]
                    self._add_copy(obj, pos)
                else:
                    pos = [obj.pos[0] + step * number, obj.pos[1], obj.pos[2]]
                    self._add_copy(obj, pos)
                made += 1
        if not made:
            return
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("Pattern (%s): %d copies from %d shape(s)."
                          % (mode, made, len(picks)))

    def scale_shape(self):
        """Make the picked shape larger or smaller by a factor."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape to scale first.")
            return
        factor, ok = QInputDialog.getDouble(self, "Scale", "Factor:", 1.5,
                                            0.05, 20.0, 2)
        if not ok:
            return
        self.scene.begin()
        obj.size = [max(0.05, float(v) * float(factor)) for v in obj.size]
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s scaled by %g: %s x %s x %s."
                          % (obj.name, factor, self._fmt_mm(obj.size[0]),
                             self._fmt_mm(obj.size[1]), self._fmt_mm(obj.size[2])))

    def move_copy_body(self):
        """Copy the picked shape, moved along X."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape to move or copy first.")
            return
        offset, ok = QInputDialog.getDouble(self, "Move / Copy Bodies",
                                           "Offset along X (mm):", 20.0,
                                           -500.0, 500.0, 1)
        if not ok:
            return
        self.scene.begin()
        clone = self._add_copy(obj, [obj.pos[0] + offset, obj.pos[1], obj.pos[2]])
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s copied to X = %s."
                          % (clone.name, self._fmt_mm(clone.pos[0])))

    def delete_keep_body(self):
        """Remove the picked shape, as Delete/Keep Body does."""
        if self.scene.current() is None:
            self.info.setText("Pick a shape to remove first.")
            return
        name = self.scene.current().name
        self.delete()
        self.info.setText("%s removed from the tree." % name)

    def hole_wizard(self, kind="counterbore"):
        """Put a standard hole through the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick the shape the hole goes into first.")
            return
        diameter, ok = QInputDialog.getDouble(self, "Hole Wizard",
                                              "Hole diameter (mm):", 8.0,
                                              1.0, 200.0, 1)
        if not ok:
            return
        depth = max(2.0, float(obj.size[2]) * 1.2)
        self.scene.begin()
        hole = Obj3D("cylinder", self.scene.next_name(kind.capitalize() + " Hole"))
        hole.size = [diameter, diameter, depth]
        hole.pos = [obj.pos[0], obj.pos[1], obj.pos[2]]
        hole.hole = True
        self.scene.objects.append(hole)
        if kind in ("counterbore", "countersink"):
            head = Obj3D("cylinder" if kind == "counterbore" else "cone",
                         self.scene.next_name(kind.capitalize() + " Head"))
            head.size = [diameter * 2.0, diameter * 2.0,
                         max(1.0, diameter * 0.6)]
            head.pos = [obj.pos[0], obj.pos[1], obj.pos[2] + depth * 0.5]
            head.hole = True
            self.scene.objects.append(head)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("A %s hole of %s is in the tree. Press Boolean to cut "
                          "it out of the solid."
                          % (kind, self._fmt_mm(diameter)))

    def measure_shape(self):
        """Report the size of a shape, or the distance between two."""
        picks = self._picked_shapes()
        if not picks:
            self.info.setText("Pick a shape to measure first.")
            return
        if len(picks) >= 2:
            first, second = picks[0], picks[1]
            span = np.subtract(second.pos, first.pos)
            self.info.setText("Distance from %s to %s: %s"
                              % (first.name, second.name,
                                 self._fmt_mm(float(np.linalg.norm(span)))))
            return
        obj = picks[0]
        self.info.setText("%s: %s x %s x %s at X %s, Y %s, Z %s"
                          % (obj.name, self._fmt_mm(obj.size[0]),
                             self._fmt_mm(obj.size[1]), self._fmt_mm(obj.size[2]),
                             self._fmt_mm(obj.pos[0]), self._fmt_mm(obj.pos[1]),
                             self._fmt_mm(obj.pos[2])))

    def mass_properties(self):
        """Report volume, area, centre and box of the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        volume = None
        area = None
        if obj.kind == "mesh" and obj.mesh is not None and len(obj.mesh):
            volume = mesh_volume(obj.mesh)
            area = mesh_area(obj.mesh)
        else:
            try:
                volume = feature_volume(obj)
            except Exception:
                volume = None
            area = shape_area(obj)
        low, high = object_bounds(obj)
        centre = (np.asarray(low) + np.asarray(high)) * 0.5
        parts = [obj.name]
        if volume is not None:
            parts.append("volume %.1f mm3" % volume)
        if area:
            parts.append("area %.1f mm2" % area)
        parts.append("centre (%.1f, %.1f, %.1f)" % tuple(centre))
        parts.append("box %s x %s x %s" % (self._fmt_mm(high[0] - low[0]),
                                           self._fmt_mm(high[1] - low[1]),
                                           self._fmt_mm(high[2] - low[2])))
        self.info.setText(", ".join(parts))

    def bounding_box(self):
        """Put a box around the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        low, high = object_bounds(obj)
        self.scene.begin()
        box = Obj3D("box", self.scene.next_name("Bounding Box"))
        box.size = [max(0.1, float(high[i] - low[i])) for i in range(3)]
        box.pos = [float(low[i] + high[i]) * 0.5 for i in range(3)]
        box.color = "#a3e635"
        self.scene.objects.append(box)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s: box %s x %s x %s."
                          % (obj.name, self._fmt_mm(box.size[0]),
                             self._fmt_mm(box.size[1]), self._fmt_mm(box.size[2])))

    def center_of_mass(self):
        """Put a small marker at the centre of the picked shape."""
        obj = self.scene.current()
        if obj is None:
            self.info.setText("Pick a shape first.")
            return
        low, high = object_bounds(obj)
        centre = (np.asarray(low) + np.asarray(high)) * 0.5
        self.scene.begin()
        marker = Obj3D("sphere", self.scene.next_name("Centre of Mass"))
        marker.size = [2.0, 2.0, 2.0]
        marker.pos = [float(centre[0]), float(centre[1]), float(centre[2])]
        marker.color = "#f87171"
        self.scene.objects.append(marker)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("Centre of %s: (%.1f, %.1f, %.1f)."
                          % (obj.name, centre[0], centre[1], centre[2]))

    # --- the surface engine ----------------------------------------------
    def _add_surface(self, label, triangles):
        """Put one surface body in the scene."""
        if triangles is None or not len(triangles):
            self.info.setText(label + " made no surface. Add a shape first.")
            return None
        array = np.asarray(triangles, dtype=float).reshape(-1, 3, 3)
        low = array.reshape(-1, 3).min(axis=0)
        high = array.reshape(-1, 3).max(axis=0)
        centre = (low + high) * 0.5
        self.scene.begin()
        obj = Obj3D("mesh", self.scene.next_name(label))
        obj.mesh = array - centre
        obj.pos = [float(v) for v in centre]
        obj.size = [max(0.1, float(high[i] - low[i])) for i in range(3)]
        obj.color = "#7dd3fc"
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s: %d triangles, %s x %s x %s."
                          % (obj.name, len(obj.mesh), self._fmt_mm(obj.size[0]),
                             self._fmt_mm(obj.size[1]), self._fmt_mm(obj.size[2])))
        return obj

    def _sketch_numbers(self):
        """The plane, the outline and the sizes of the Sketch box."""
        return (self.sketch_plane.currentData(), self.sketch_shape.currentData(),
                float(self.sketch_w.value()), float(self.sketch_h.value()),
                float(self.sketch_d.value()))

    def surface_planar_shape(self):
        """A flat surface body from the Sketch box."""
        plane, shape, width, height, _depth = self._sketch_numbers()
        return self._add_surface("Planar Surface",
                                 surface_planar(shape, width, height, plane))

    def surface_extruded_shape(self):
        """An open surface wall from the Sketch box."""
        plane, shape, width, height, depth = self._sketch_numbers()
        return self._add_surface("Extruded Surface",
                                 surface_extruded(shape, width, height, depth,
                                                  plane))

    def surface_revolved_shape(self):
        """A tube of revolution from the Sketch box."""
        _plane, _shape, width, height, _depth = self._sketch_numbers()
        return self._add_surface("Revolved Surface",
                                 surface_revolved(width, height))

    def _picked_surfaces(self):
        """The picked surface bodies."""
        return [obj for obj in self._picked_shapes()
                if obj.kind == "mesh" and obj.mesh is not None and len(obj.mesh)]

    def _surface_mesh(self, obj):
        return np.asarray(obj.mesh, dtype=float) + np.asarray(obj.pos, dtype=float)

    def surface_offset_picked(self):
        """Copy a surface at a distance, along its normals."""
        picks = self._picked_surfaces()
        if not picks:
            self.info.setText("Pick a surface first.")
            return None
        distance, ok = QInputDialog.getDouble(self, "Offset Surface",
                                              "Distance (mm):", 2.0,
                                              -200.0, 200.0, 1)
        if not ok:
            return None
        return self._add_surface("Offset Surface",
                                 surface_offset(self._surface_mesh(picks[0]),
                                                distance))

    def surface_knit_picked(self):
        """Join two or more surfaces into one body."""
        picks = self._picked_surfaces()
        if len(picks) < 2:
            self.info.setText("Pick two or more surfaces to knit.")
            return None
        parts = [self._surface_mesh(obj) for obj in picks]
        return self._add_surface("Knit Surface", np.concatenate(parts))

    def surface_thicken_picked(self):
        """Give a surface body a wall, as a solid."""
        picks = self._picked_surfaces()
        if not picks:
            self.info.setText("Pick a surface first.")
            return None
        wall, ok = QInputDialog.getDouble(self, "Thicken",
                                         "Wall thickness (mm):", 2.0,
                                         0.1, 200.0, 1)
        if not ok:
            return None
        made = self._add_surface("Thickened Body",
                                 surface_thicken(self._surface_mesh(picks[0]),
                                                 wall))
        if made is not None:
            self.info.setText("Thickened to a solid: %d triangles, volume %.1f "
                              "mm3."
                              % (len(made.mesh), mesh_volume(made.mesh)))
        return made

    # --- the engineering engines -----------------------------------------
    def _solve_option(self, title, description):
        """Offer a real solve in FreeCAD, after an estimate."""
        try:
            answer = QMessageBox.question(
                self, title + ": solve too?",
                "The numbers above are an estimate.\n\n"
                "Do you want a real solve now? The model opens in FreeCAD, "
                "which has " + description + ".",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
        except Exception:
            return None
        if answer == QMessageBox.StandardButton.Yes:
            return self._sw_handoff(title, description)
        return None

    def _engine_message(self, title, text):
        """Show an engine report and keep a copy on the disk."""
        self.info.setText("%s: %s" % (title, text.splitlines()[0][:110]))
        path = engine_file(title, text)
        try:
            QMessageBox.information(self, title, text[:2500])
        except Exception:
            pass
        return path

    def _add_box(self, label, size, pos, color="#cbd5e1"):
        """One more box body in the scene."""
        self.scene.begin()
        obj = Obj3D("box", self.scene.next_name(label))
        obj.size = [max(0.1, float(v)) for v in size]
        obj.pos = [float(v) for v in pos]
        obj.color = color
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        return obj

    def _solid_pick(self):
        """The picked body, or the current one."""
        picks = self._picked_shapes()
        return picks[0] if picks else None

    # --- drawings --------------------------------------------------------
    def drawing_sheet_view(self, mode="3view"):
        """A sheet with the views of the model."""
        tris = scene_triangles(self.scene)
        if not len(tris):
            self.info.setText("Add a solid body first, then press this button.")
            return None
        titles = {"3view": "Standard 3 View", "section": "Section View",
                  "detail": "Detail View", "projected": "Projected View",
                  "model": "Model Items"}
        title = titles.get(mode, "Drawing")
        path, summary = drawing_sheet(tris, title, mode)
        self.info.setText("%s: %s, saved to %s" % (title, summary, path))
        window = self.window()
        try:
            # A headless run has no window to show the sheet in.
            if (QApplication.platformName() != "offscreen"
                    and hasattr(window, "open_path")):
                window.open_path(path)
        except Exception:
            pass
        return path

    # --- sheet metal -----------------------------------------------------
    def sheet_metal_base(self):
        """A flat plate, as the first sheet metal body."""
        thickness, ok = QInputDialog.getDouble(self, "Base Flange/Tab",
                                              "Thickness (mm):", 2.0,
                                              0.1, 50.0, 1)
        if not ok:
            return None
        _plane, _shape, width, height, _depth = self._sketch_numbers()
        plate = self._add_box("Base Flange", [width, height, thickness],
                              [0.0, 0.0, thickness * 0.5], "#e2e8f0")
        self._engine_message(
            "Sheet Metal",
            "Base flange: %.1f x %.1f x %.1f mm.\n\n"
            "Press Edge Flange to bend a wall up from it, then Flatten to see "
            "the flat pattern." % (width, height, thickness))
        return plate

    def sheet_metal_flange(self):
        """A wall bent up from the plate."""
        plate = self._solid_pick()
        if plate is None or plate.kind != "box":
            self.info.setText("Pick the flat plate first.")
            return None
        height, ok = QInputDialog.getDouble(self, "Edge Flange",
                                           "Flange height (mm):", 20.0,
                                           0.5, 2000.0, 1)
        if not ok:
            return None
        thickness = float(plate.size[2])
        wall = self._add_box(
            "Edge Flange", [float(plate.size[0]), thickness, height],
            [float(plate.pos[0]),
             float(plate.pos[1]) + float(plate.size[1]) * 0.5 - thickness * 0.5,
             float(plate.pos[2]) + height * 0.5], "#e2e8f0")
        self.info.setText("Edge flange: %s x %.1f mm wall, %.1f mm thick. "
                          "Press Flatten for the flat pattern."
                          % (self._fmt_mm(plate.size[0]), height, thickness))
        return wall

    def sheet_metal_flatten(self):
        """Unbend the picked sheet metal bodies into one flat plate."""
        picks = [obj for obj in self._picked_shapes() if obj.kind == "box"]
        if not picks:
            self.info.setText("Pick the plate and the flanges first.")
            return None
        width = max(float(obj.size[0]) for obj in picks)
        thickness = min(float(obj.size[2]) for obj in picks)
        length = sum(float(obj.size[1]) + float(obj.size[2]) for obj in picks)
        self.scene.begin()
        for obj in picks:
            obj.visible = False
        self.scene.touch()
        flat = self._add_box("Flat Pattern", [width, length, thickness],
                             [0.0, 0.0, thickness * 0.5], "#a3e635")
        self._engine_message(
            "Flat Pattern",
            "Flat pattern: %.1f x %.1f x %.1f mm from %d bodies.\n\n"
            "The bend radius and the bend allowance are not in the number. "
            "The flat length is the length of each wall and plate face, added "
            "with no allowance." % (width, length, thickness, len(picks)))
        return flat

    # --- weldments -------------------------------------------------------
    def strut_member(self):
        """A square tube along X, as a structural member."""
        _plane, _shape, _width, _height, depth = self._sketch_numbers()
        profile, ok = QInputDialog.getDouble(self, "Structural Member",
                                            "Profile size (mm):", 40.0,
                                            2.0, 600.0, 1)
        if not ok:
            return None
        member = self._add_box("Structural Member",
                               [max(10.0, depth), profile, profile],
                               [0.0, 0.0, profile * 0.5], "#94a3b8")
        self._engine_message(
            "Weldments",
            "Structural member: %.1f mm long, %.1f x %.1f mm square tube.\n\n"
            "Press End Cap for the closure plate and Gusset for the "
            "reinforcement plate." % (max(10.0, depth), profile, profile))
        return member

    def strut_end_cap(self):
        """A closure plate on the end of the member."""
        member = self._solid_pick()
        if member is None:
            self.info.setText("Pick the structural member first.")
            return None
        plate = self._add_box(
            "End Cap", [4.0, float(member.size[1]), float(member.size[2])],
            [float(member.pos[0]) + float(member.size[0]) * 0.5 + 2.0,
             float(member.pos[1]), float(member.pos[2])], "#64748b")
        self.info.setText("End cap: 4 mm plate on the end of %s." % member.name)
        return plate

    def strut_gusset(self):
        """A triangular reinforcement plate at the joint."""
        member = self._solid_pick()
        if member is None:
            self.info.setText("Pick the structural member first.")
            return None
        side = float(member.size[1])
        self.scene.begin()
        obj = Obj3D("prism", self.scene.next_name("Gusset"))
        obj.profile = [(0.0, 0.0), (side * 2.0, 0.0), (0.0, side * 2.0)]
        obj.size = [side * 2.0, side * 2.0, 6.0]
        obj.pos = [float(member.pos[0]) , float(member.pos[1]),
                   float(member.pos[2])]
        obj.color = "#64748b"
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("Gusset: %.1f mm triangle, 6 mm thick plate."
                          % (side * 2.0))
        return obj

    def strut_cut_list(self):
        """The cut list of the picked members."""
        picks = [obj for obj in self._picked_shapes() if obj.kind == "box"]
        if not picks:
            self.info.setText("Pick the members first.")
            return None
        lengths = {}
        for obj in picks:
            key = round(float(obj.size[0]), 1)
            lengths[key] = lengths.get(key, 0) + 1
        text = ["Cut list (%d members)" % len(picks), ""]
        for length in sorted(lengths, reverse=True):
            text.append("%.1f mm  x %d" % (length, lengths[length]))
        text.append("")
        text.append("Total length: %.1f mm" % sum(float(obj.size[0])
                                                  for obj in picks))
        return self._engine_message("Cut List", "\n".join(text))

    # --- mold ------------------------------------------------------------
    def mold_tooling_split(self):
        """A mold block with the part cut out of it."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick the part first.")
            return None
        margin = 10.0
        size = [float(v) + margin * 2.0 for v in part.size]
        block = self._add_box("Mold Block", size,
                              [float(v) for v in part.pos], "#fca5a5")
        self.scene.begin()
        cavity = Obj3D.from_dict(part.to_dict())
        cavity.name = self.scene.next_name("Cavity")
        cavity.hole = True
        cavity.color = "#f87171"
        self.scene.objects.append(cavity)
        self.scene.touch()
        self.after_scene_change(True)
        self._engine_message(
            "Tooling Split",
            "Mold block: %.1f x %.1f x %.1f mm, with the part as a cavity."
            "\n\nPress Boolean to cut the cavity out of the block. The block "
            "has no draft angle and no parting surface."
            % tuple(size))
        return block

    def mold_core(self):
        """A shrunk copy of the part, as the core body."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick the part first.")
            return None
        shrink = 0.98
        self.scene.begin()
        core = Obj3D.from_dict(part.to_dict())
        core.name = self.scene.next_name("Core")
        core.size = [max(0.1, float(v) * shrink) for v in part.size]
        core.color = "#fb923c"
        core.hole = False
        self.scene.objects.append(core)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("Core: %s at 98 %%, %.1f x %.1f x %.1f mm."
                          % (part.name, core.size[0], core.size[1],
                             core.size[2]))
        return core

    def mold_parting_line(self):
        """The parting plane at the middle of the part."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick the part first.")
            return None
        plane = self._add_box(
            "Parting Surface",
            [float(part.size[0]) + 20.0, float(part.size[1]) + 20.0, 0.5],
            [float(part.pos[0]), float(part.pos[1]), float(part.pos[2])],
            "#fbbf24")
        self.info.setText("Parting surface at the mid height: %.1f x %.1f mm."
                          % (plane.size[0], plane.size[1]))
        return plane

    # --- simulation and flow ---------------------------------------------
    def simulation_static(self):
        """A cantilever static check of the picked body."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick a body first.")
            return None
        load, ok = QInputDialog.getDouble(self, "Static Study",
                                          "Load at the free end (N):", 500.0,
                                          0.1, 1000000.0, 1)
        if not ok:
            return None
        result = beam_check(part.size, load)
        text = ["Estimate, not a solve. These are beam numbers, not FEA.",
                "Static study of %s" % part.name, "",
                "The body is a cantilever of %.1f mm, fixed at one end." % result["length"],
                "Load: %.1f N" % float(load),
                "Bending stress: %.1f N/mm2 (yield %.0f N/mm2)" %
                (result["stress"], result["limit"]),
                "Tip deflection: %.3f mm" % result["deflection"],
                "Mass at 7.85 kg/dm3: %.2f kg" % result["mass"], "",
                "Result: %s" % ("PASS" if result["stress"] <= result["limit"]
                                else "FAIL"), "",
                "This is a beam formula on the bounding box, not a finite "
                "element study. A body that is short and thick gives an "
                "approximate number."]
        self._engine_message("Static Study (estimate, not a solve)",
                             "\n".join(text))
        return self._solve_option("Simulation",
                                  "the FEM workbench and the CalculiX solver",)

    def simulation_modal(self):
        """The first bending frequency of the picked body."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick a body first.")
            return None
        frequency = beam_frequency(part.size)
        text = ["Estimate, not a solve. This is a beam formula, not FEA.",
                "Frequency study of %s" % part.name, "",
                "First bending mode: %.2f Hz" % frequency,
                "Period: %.3f ms" % (1000.0 / max(1e-9, frequency)), "",
                "The body is a steel cantilever of %.1f mm, by beam formula."
                % float(part.size[0])]
        self._engine_message("Frequency Study (estimate, not a solve)",
                             "\n".join(text))
        return self._solve_option("Simulation",
                                  "the FEM workbench and the CalculiX solver",)

    def flow_pipe(self):
        """The pressure drop of water in the picked round body."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick a round body or a pipe first.")
            return None
        litres, ok = QInputDialog.getDouble(self, "Flow Simulation",
                                            "Flow rate (L/min):", 40.0,
                                            0.01, 100000.0, 2)
        if not ok:
            return None
        diameter = min(float(part.size[0]), float(part.size[1]))
        result = pipe_flow(diameter, float(part.size[2]), litres)
        text = ["Estimate, not a solve. This is one hand formula, not CFD.",
                "Flow study of %s" % part.name, "",
                "Fluid: water. Pipe %.1f mm round, %.1f mm long." %
                (result["diameter"], result["length"]),
                "Flow rate: %.1f L/min" % float(litres),
                "Speed: %.2f m/s" % result["speed"],
                "Reynolds number: %.0f (%s)" %
                (result["reynolds"],
                 "laminar" if result["reynolds"] < 2300.0 else "turbulent"),
                "Friction factor: %.4f" % result["friction"],
                "Pressure drop: %.2f kPa" % result["drop"], "",
                "This is the Darcy-Weisbach formula for a straight pipe. It "
                "does not model bends, valves or a free stream."]
        self._engine_message("Flow Study (estimate, not a solve)",
                             "\n".join(text))
        return self._solve_option("Flow",
                                  "its CFD workbench for air and liquid flow",)

    def flow_drag(self):
        """The air drag of the picked body, as a box in a stream."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick a body first.")
            return None
        speed, ok = QInputDialog.getDouble(self, "Flow Simulation",
                                           "Air speed (m/s):", 10.0,
                                           0.1, 300.0, 1)
        if not ok:
            return None
        result = box_drag(part.size, speed)
        text = ["Estimate, not a solve. This is one hand formula, not CFD.",
                "Drag of %s in air" % part.name, "",
                "Frontal area: %.4f m2" % result["area"],
                "Air speed: %.1f m/s" % result["speed"],
                "Drag force: %.4f N" % result["drag"], "",
                "Drag coefficient 1.05, air density 1.2 kg/m3. The shape is "
                "treated as a flat box that faces the flow."]
        self._engine_message("Flow Study (estimate, not a solve)",
                             "\n".join(text))
        return self._solve_option("Flow",
                                  "its CFD workbench for air and liquid flow",)

    # --- CAM -------------------------------------------------------------
    def cam_profile(self):
        """A 2.5D profile cut of the picked body, as a G-code file."""
        part = self._solid_pick()
        if part is None:
            self.info.setText("Pick a body first.")
            return None
        code = cam_profile_gcode(part.size)
        path = os.path.join(engine_folder(),
                            safe_file_name(part.name) + ".nc")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(code)
        lines = len(code.splitlines())
        text = ["Estimate, not a solve. This path is for a simple box.",
                "CAM profile of %s" % part.name, "",
                "Tool: 3 mm end mill, 2 mm step down, 300 mm/min feed.",
                "Depth: %.1f mm. Outline: %.1f x %.1f mm." %
                (float(part.size[2]), float(part.size[0]),
                 float(part.size[1])),
                "G-code: %d lines" % lines, "File: %s" % path, "",
                "The path is a profile around the bounding box. It is not a "
                "pocket routine and it does not avoid the clamps."]
        self._engine_message("CAM (estimate, not a solve)", "\n".join(text))
        return self._solve_option("CAM",
                                  "its Path workbench for toolpaths",)

    # --- PDM -------------------------------------------------------------
    def pdm_check_in_action(self):
        """Save this scene as the next revision in the vault."""
        history = pdm_check_in(self.scene, "3D scene")
        last = history[-1] if history else {}
        text = ["Checked in revision %s" % last.get("rev", "?"), "",
                "Time: %s" % last.get("time", "-"),
                "Objects: %s" % last.get("objects", "-"),
                "Vault: %s" % pdm_vault()]
        return self._engine_message("PDM Check In", "\n".join(text))

    def pdm_history_action(self):
        """The list of revisions in the vault."""
        history = pdm_history()
        if not history:
            self.info.setText("The vault is empty. Press Check In first.")
            return None
        text = ["Vault history (%d revisions)" % len(history), ""]
        for item in history[-20:]:
            text.append("rev %03d  %s  %s objects" %
                        (int(item.get("rev", 0)), item.get("time", "-"),
                         item.get("objects", "-")))
        return self._engine_message("PDM History", "\n".join(text))

    def pdm_compare_action(self):
        """What the scene adds and loses against the latest revision."""
        history = pdm_history()
        if not history:
            self.info.setText("The vault is empty. Press Check In first.")
            return None
        result = pdm_compare(self.scene, history)
        text = ["Compare with revision %03d" % int(history[-1].get("rev", 0)),
                "", "New in the scene: %d" % len(result["new"]),
                "Gone from the scene: %d" % len(result["old"]), ""]
        for name in result["new"][:20]:
            text.append("+ %s" % name)
        for name in result["old"][:20]:
            text.append("- %s" % name)
        return self._engine_message("Compare Documents", "\n".join(text))

    def set_scene(self, scene):
        self.scene = scene if scene is not None else Scene3D()
        self.view._cache_key = None
        self.refresh()

    def after_scene_change(self, dirty=False):
        """Rebuild the view and the numbers after undo, redo or a change."""
        self.view._cache_key = None
        self.refresh()
        self.view.update()
        if dirty:
            self._mark_dirty()

    def _mark_dirty(self):
        """Tell the window that this tab has unsaved work."""
        marker = getattr(self.app_ref, "_mark_3d_dirty", None)
        if callable(marker):
            marker()

    def _scene_rows(self):
        """List rows: loose shapes first, then each assembly with its members."""
        rows = [("object", index) for index, obj in enumerate(self.scene.objects)
                if not obj.assembly]
        names = list(self.scene.assemblies)
        for obj in self.scene.objects:
            if obj.assembly and obj.assembly not in names:
                names.append(obj.assembly)
        for name in names:
            rows.append(("group", name))
            rows.extend(("object", index)
                        for index, obj in enumerate(self.scene.objects)
                        if obj.assembly == name)
        return rows

    def _row_for_selection(self):
        if self.selected_group:
            for row, (kind, value) in enumerate(self._row_data):
                if kind == "group" and value == self.selected_group:
                    return row
            return None
        for row, (kind, value) in enumerate(self._row_data):
            if kind == "object" and value == self.scene.selected:
                return row
        return None

    def refresh(self):
        self._validate_group()
        self._syncing = True
        try:
            self.tree.clear()
            self._row_data = self._scene_rows()
            self._row_items = []
            body_item = None
            for kind, value in self._row_data:
                if kind == "group":
                    shown = self.scene.assemblies.get(value, {}).get("visible", True)
                    count = len(self.scene.assembly_members(value))
                    item = QTreeWidgetItem([value])
                    font = item.font(0)
                    font.setBold(True)
                    item.setFont(0, font)
                    item.setIcon(0, cad_icon("body"))
                    tip = "A named body with %d shape(s)." % count
                    if not shown:
                        tip += " It is hidden."
                    item.setToolTip(0, tip)
                    self.tree.addTopLevelItem(item)
                    origin = QTreeWidgetItem(["Origin"])
                    origin.setToolTip(0, "The three base planes of this body.")
                    for plane, key in (("XY_Plane", "xy"), ("XZ_Plane", "xz"),
                                       ("YZ_Plane", "yz")):
                        child = QTreeWidgetItem([plane])
                        child.setData(0, Qt.ItemDataRole.UserRole, "plane:" + key)
                        child.setToolTip(0, "Pick this plane, then press Create Sketch.")
                        origin.addChild(child)
                    item.addChild(origin)
                    self._row_items.append(item)
                    body_item = item
                    continue
                obj = self.scene.objects[value]
                item = QTreeWidgetItem([obj.name])
                icon_key = TREE_KIND_ICONS.get(obj.kind)
                if icon_key:
                    item.setIcon(0, cad_icon(icon_key))
                item.setToolTip(0, "%s: %s x %s x %s"
                                % (obj.name, self._fmt_mm(obj.size[0]),
                                   self._fmt_mm(obj.size[1]),
                                   self._fmt_mm(obj.size[2])))
                if obj.hole:
                    item.setForeground(0, QBrush(QColor("#f87171")))
                if obj.assembly and body_item is not None:
                    body_item.addChild(item)
                else:
                    self.tree.addTopLevelItem(item)
                self._row_items.append(item)
            self.tree.expandAll()
            row = self._row_for_selection()
            if row is not None:
                self.tree.setCurrentItem(self._row_items[row])
        finally:
            self._syncing = False
        self.selection_changed()
        self._update_start_page()

    def _validate_group(self):
        """Drop a group selection that undo or a delete made invalid."""
        if self.selected_group is None:
            return
        members = self.scene.assembly_members(self.selected_group)
        if not members:
            info = self.scene.assemblies.get(self.selected_group)
            if info is None or not info.get("empty"):
                self.scene.assemblies.pop(self.selected_group, None)
                self.selected_group = None
                self.scene.selected = -1

    def _picked_shape(self):
        """A click in the view picks one shape, never a group."""
        self.selected_group = None
        self.selection_changed()

    # --- the mouse in the view -------------------------------------------
    def selection_indices(self):
        """The shapes a mouse drag should change: the group, or one shape."""
        if self.selected_group:
            return [index for index, obj in enumerate(self.scene.objects)
                    if obj.assembly == self.selected_group]
        obj = self.scene.current()
        if obj is None:
            return []
        if obj.assembly:
            return [index for index, other in enumerate(self.scene.objects)
                    if other.assembly == obj.assembly]
        return [self.scene.selected]

    def select_index(self, index):
        self.selected_group = None
        self.scene.selected = index
        self.selection_changed()

    def begin_mouse_edit(self):
        """Remember the start of a mouse drag. A plain click makes no undo step."""
        self._drag_start = []
        for index in self.selection_indices():
            obj = self.scene.objects[index]
            self._drag_start.append((index, list(obj.pos), list(obj.size),
                                     object_bottom(obj)))
        self._drag_pushed = False

    def _ensure_drag_step(self):
        if not self._drag_pushed:
            self.scene.begin()
            self._drag_pushed = True

    def drag_move(self, step):
        """Move the picked body by one small step from the mouse."""
        if not self._drag_start:
            return
        self._ensure_drag_step()
        for index in self.selection_indices():
            obj = self.scene.objects[index]
            obj.pos = [round(obj.pos[k] + float(step[k]), 3) for k in range(3)]
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()

    def resize_axis(self):
        """-1 for all axes, or 0, 1, 2 for X, Y, Z."""
        value = self.resize_combo.currentData()
        return -1 if value is None else int(value)

    def drag_scale(self, factor, axis=-1):
        """Grow or shrink the picked body around its middle, on one axis or all."""
        if not self._drag_start:
            return
        self._ensure_drag_step()
        factor = max(0.1, min(10.0, float(factor)))
        axis = -1 if axis is None else int(axis)
        if axis >= 0:
            axis = min(2, axis)
        centre = [sum(pos[k] for _index, pos, _size, _bottom in self._drag_start)
                  / len(self._drag_start) for k in range(3)]
        for index, pos, size, bottom in self._drag_start:
            obj = self.scene.objects[index]
            if axis < 0:
                bigger = [max(1.0, round(value * factor, 2)) for value in size]
                scale_mesh_object(obj, obj.size, bigger)
                obj.size = bigger
                obj.pos = [round(centre[k] + (pos[k] - centre[k]) * factor, 3)
                           for k in range(3)]
            else:
                bigger = list(obj.size)
                bigger[axis] = max(1.0, round(size[axis] * factor, 2))
                scale_mesh_object(obj, obj.size, bigger)
                obj.size = bigger
                obj.pos[axis] = round(centre[axis] + (pos[axis] - centre[axis]) * factor, 3)
            if axis < 0 or axis == 2:
                # A taller or shorter shape keeps its base where it was.
                set_object_bottom(obj, bottom)
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()

    def end_mouse_edit(self):
        if not self._drag_start:
            return
        if not self._drag_pushed:
            self._drag_start = None
            return
        snap = self.scene.snap
        if snap > 0:
            for index, _pos, _size, _bottom in self._drag_start:
                obj = self.scene.objects[index]
                obj.pos[0] = round(obj.pos[0] / snap) * snap
                obj.pos[1] = round(obj.pos[1] / snap) * snap
                # Snap the base, not the middle, so the shape stays on its height.
                set_object_bottom(obj, round(object_bottom(obj) / snap) * snap)
        self._drag_start = None
        self.scene._last_push = 0.0
        self.scene.touch()
        self.after_scene_change(True)

    def selection_changed(self):
        self._validate_group()
        obj = self.scene.current()
        group = self.selected_group
        self._syncing = True
        try:
            has_object = obj is not None
            for spin in list(self.fields.values()) + list(self.mod_fields.values()):
                spin.setEnabled(has_object)
            for key in ("x", "y", "z", "rx", "ry", "rz"):
                self.fields[key].setEnabled(has_object or group is not None)
            if self.btn_hole is not None:
                self.btn_hole.setEnabled(has_object)
            self.btn_dup.setEnabled(has_object)
            self.btn_del.setEnabled(has_object)
            self.btn_group.setEnabled(has_object or group is not None)
            self.btn_ungroup.setEnabled(bool(group or (has_object and obj.assembly)))
            self.btn_group_show.setEnabled(group is not None)
            if group is not None:
                centre = self._group_centre(group)
                self.fields["x"].setValue(float(centre[0]))
                self.fields["y"].setValue(float(centre[1]))
                self.fields["z"].setValue(float(self._group_bottom(group)))
                info = self.scene.assemblies.get(group, {})
                for key, value in zip(("rx", "ry", "rz"),
                                      info.get("rot", [0.0, 0.0, 0.0])):
                    self.fields[key].setValue(float(value))
                shown = self.scene.assemblies.get(group, {}).get("visible", True)
                self.btn_group_show.setChecked(shown)
                self.btn_group_show.setText("Show Group" if shown else "Hidden: Show Group")
                self.info.setText(f"Assembly \u201c{group}\u201d has "
                                  f"{len(self.scene.assembly_members(group))} shape(s). "
                                  f"X, Y and Z move them; RX, RY and RZ turn the body "
                                  f"around its middle.")
            else:
                if has_object:
                    if self.btn_hole is not None:
                        self.btn_hole.setChecked(obj.hole)
                    values = {"x": obj.pos[0], "y": obj.pos[1],
                              "z": object_bottom(obj),
                              "rx": obj.rot[0], "ry": obj.rot[1], "rz": obj.rot[2],
                              "sx": obj.size[0], "sy": obj.size[1], "sz": obj.size[2]}
                    for key, value in values.items():
                        self.fields[key].setValue(float(value))
                    for key in ("fillet", "chamfer", "shell", "thread", "thread_depth"):
                        self.mod_fields[key].setValue(float(getattr(obj, key, 0.0)))
                    self.btn_group_show.setText("Show Group")
                if self.scene.objects:
                    groups = len(self.scene.assemblies)
                    extra = f" {groups} group(s)." if groups else ""
                    self.info.setText(f"{len(self.scene.objects)} shape(s), "
                                      f"{self.scene.total_faces()} triangles.{extra} "
                                      f"Undo steps: {len(self.scene.undo_stack)}")
                else:
                    self.info.setText("Add a shape on the left.")
        finally:
            self._syncing = False
        self._sync_tree_selection()
        self._fill_props()
        if self._tree_changed_to_sketch():
            self._show_sketch_info()
        if has_object and obj is not None and obj.pad_source:
            self._syncing = True
            try:
                self.pad_depth_field.setValue(float(obj.pad_depth))
            finally:
                self._syncing = False
        self.view.update()

    # --- changes ----------------------------------------------------------
    def _row_clicked(self, row):
        if self._syncing:
            return
        if row < 0 or row >= len(self._row_data):
            return
        kind, value = self._row_data[row]
        if kind == "group":
            self.selected_group = value
            self.scene.selected = -1
        else:
            self.selected_group = None
            self.scene.selected = value
        self.selection_changed()

    def _group_centre(self, name):
        members = self.scene.assembly_members(name)
        if not members:
            return [0.0, 0.0, 0.0]
        return [sum(obj.pos[i] for obj in members) / len(members) for i in range(3)]

    def _group_bottom(self, name):
        members = self.scene.assembly_members(name)
        if not members:
            return 0.0
        return min(object_bottom(obj) for obj in members)

    def _edit_group(self):
        """Move and turn every shape of the picked body together."""
        name = self.selected_group
        members = self.scene.assembly_members(name)
        if not members:
            return
        snap = self.scene.snap

        def snapped(value):
            if snap <= 0:
                return round(float(value), 3)
            return round(float(value) / snap) * snap

        target = [snapped(self.fields[key].value()) for key in ("x", "y", "z")]
        centre = self._group_centre(name)
        step = [target[0] - centre[0], target[1] - centre[1],
                target[2] - self._group_bottom(name)]
        info = self.scene.assemblies.setdefault(
            name, {"visible": True, "rot": [0.0, 0.0, 0.0]})
        start = [float(v) for v in info.get("rot", [0.0, 0.0, 0.0])]
        wanted = [self.fields[key].value() for key in ("rx", "ry", "rz")]
        turn = [wanted[i] - start[i] for i in range(3)]
        if not any(abs(v) > 1e-9 for v in step + turn):
            return
        self.scene.begin(merge=True)
        if any(abs(v) > 1e-9 for v in turn):
            base = self._group_bottom(name)
            pivot = [sum(obj.pos[i] for obj in members) / len(members) for i in range(3)]
            for obj in members:
                obj.pos = rotate_point_about(obj.pos, pivot, turn)
                obj.rot = [round(((obj.rot[i] + turn[i]) + 180.0) % 360.0 - 180.0, 3)
                           for i in range(3)]
            info["rot"] = [round(((v + 180.0) % 360.0) - 180.0, 3) for v in wanted]
            # A turned body keeps the base it had, so nothing sinks under the plane.
            lift = base - self._group_bottom(name)
            if abs(lift) > 1e-9:
                for obj in members:
                    obj.pos[2] = round(obj.pos[2] + lift, 3)
        if any(abs(v) > 1e-9 for v in step):
            for obj in members:
                obj.pos = [round(obj.pos[i] + step[i], 3) for i in range(3)]
        self.scene.touch()
        self.view._cache_key = None
        self.view.update()
        self._mark_dirty()

    def group_shapes(self):
        """Put the picked shapes into one named body."""
        picks = []
        for kind, value in self.selected_rows():
            if kind == "object":
                picks.append(value)
        if not picks:
            obj = self.scene.current()
            if obj is None and self.selected_group:
                picks = [i for i, o in enumerate(self.scene.objects)
                         if o.assembly == self.selected_group]
            elif obj is not None:
                picks = [self.scene.selected]
        if not picks:
            self.app_ref.status_label.setText("Pick one or more shapes to group first.")
            return
        default = self.selected_group or self.scene.next_name("Assembly")
        name, ok = QInputDialog.getText(self, "Group Shapes", "Name for the body:",
                                        text=default)
        if not ok or not name.strip():
            return
        name = name.strip()
        old = self.selected_group
        if old and old != name:
            picks = sorted(set(picks) | {index for index, obj in enumerate(self.scene.objects)
                                         if obj.assembly == old})
        self.scene.begin()
        self.scene.group(picks, name)
        if old and old != name:
            self.scene.assemblies.pop(old, None)
        self.scene._last_push = 0.0
        self.selected_group = name
        self.scene.selected = -1
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"{len(picks)} shape(s) are now the body \u201c{name}\u201d.")

    def ungroup_shapes(self):
        name = self.selected_group
        if not name:
            obj = self.scene.current()
            name = obj.assembly if obj is not None else None
        if not name:
            self.app_ref.status_label.setText("Pick a group first.")
            return
        self.scene.begin()
        self.scene.ungroup(name)
        self.scene._last_push = 0.0
        self.selected_group = None
        self.after_scene_change(True)
        self.app_ref.status_label.setText(f"The body \u201c{name}\u201d is now loose shapes.")

    def _toggle_group_shown(self, checked):
        if self._syncing or not self.selected_group:
            return
        self.scene.begin()
        self.scene.set_assembly_visible(self.selected_group, checked)
        self.scene._last_push = 0.0
        self.after_scene_change(True)

    def _field_changed(self, *_args):
        if self._syncing:
            return
        if self.selected_group:
            self._edit_group()
            return
        obj = self.scene.current()
        if obj is None:
            return
        snap = self.scene.snap

        def snapped(value):
            if snap <= 0:
                return round(float(value), 3)
            return round(float(value) / snap) * snap

        self.scene.begin(merge=True)
        wanted_bottom = snapped(self.fields["z"].value())
        obj.pos = [snapped(self.fields["x"].value()), snapped(self.fields["y"].value()),
                   obj.pos[2]]
        obj.rot = [self.fields["rx"].value(), self.fields["ry"].value(),
                   self.fields["rz"].value()]
        old_size = list(obj.size)
        obj.size = [max(1.0, snapped(self.fields["sx"].value())),
                    max(1.0, snapped(self.fields["sy"].value())),
                    max(1.0, snapped(self.fields["sz"].value()))]
        scale_mesh_object(obj, old_size, obj.size)
        if obj.equal_sides:
            # The square constraint stays on: both sides change together.
            if obj.size[0] != old_size[0]:
                obj.size[1] = obj.size[0]
            else:
                obj.size[0] = obj.size[1]
            for key, value in (("sx", obj.size[0]), ("sy", obj.size[1])):
                if self.fields[key].value() != value:
                    self.fields[key].blockSignals(True)
                    self.fields[key].setValue(value)
                    self.fields[key].blockSignals(False)
        set_object_bottom(obj, wanted_bottom)
        self.scene.touch()
        self.view._cache_key = None
        self.info.setText(f"{len(self.scene.objects)} shape(s), "
                          f"{self.scene.total_faces()} triangles. "
                          f"Undo steps: {len(self.scene.undo_stack)}")
        self.view.update()
        self._mark_dirty()

    def _mod_changed(self, *_args):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin(merge=True)
        obj.fillet = self.mod_fields["fillet"].value()
        obj.chamfer = self.mod_fields["chamfer"].value()
        obj.shell = self.mod_fields["shell"].value()
        obj.thread = self.mod_fields["thread"].value()
        obj.thread_depth = self.mod_fields["thread_depth"].value()
        if obj.kind != "box":
            obj.fillet = 0.0
            obj.chamfer = 0.0
        if obj.kind != "cylinder":
            obj.thread = 0.0
            obj.thread_depth = 0.0
        self.scene.touch()
        self.view._cache_key = None
        self.refresh()
        self._mark_dirty()

    def _set_hole(self, checked):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin()
        obj.hole = bool(checked)
        self.scene.touch()
        self.refresh()
        self._mark_dirty()

    def _snap_changed(self, _index):
        self.scene.snap = float(self.snap_combo.currentData() or 0.0)

    def _sketch_shape_changed(self, _index):
        shape = self.sketch_shape.currentData()
        self.sketch_h.setVisible(shape == "rect")
        self.sketch_sides.setVisible(shape == "polygon")
        self.sketch_equal.setVisible(shape == "rect")
        if shape == "circle":
            self.sketch_note.setText("A circle uses the Width number as its diameter.")
        elif shape == "polygon":
            self.sketch_note.setText("A polygon keeps equal sides and equal angles. "
                                    "Width sets its across-corner size.")
        else:
            self.sketch_note.setText("Edges stay horizontal and vertical. The size "
                                     "numbers set the sketch, so it stays exact.")

    def look(self, yaw, pitch):
        self.view.yaw = yaw
        self.view.pitch = pitch
        self.view.update()

    def fit_selection(self):
        """Point the camera at the picked shape, or at everything."""
        obj = self.scene.current()
        verts, _faces = object_local_mesh(obj) if obj is not None else ([], [])
        if not len(verts):
            self.fit_view()
            return
        points = obj.world_points(verts)
        low = points.min(axis=0)
        high = points.max(axis=0)
        self.view.target = (low + high) * 0.5
        reach = float(np.linalg.norm(high - low))
        self.view.distance = max(30.0, min(6000.0, reach * 2.2))
        self.view._cache_key = None
        self.view.update()

    def fit_view(self):
        """Point the camera at everything that is shown."""
        clouds = []
        for obj in self.scene.objects:
            if not scene_object_visible(self.scene, obj):
                continue
            verts, _faces = object_local_mesh(obj)
            if len(verts):
                clouds.append(obj.world_points(verts))
        if not clouds:
            return
        points = np.vstack(clouds)
        low = points.min(axis=0)
        high = points.max(axis=0)
        self.view.target = (low + high) * 0.5
        reach = float(np.linalg.norm(high - low))
        self.view.distance = max(60.0, min(6000.0, reach * 2.2))
        self.view._cache_key = None
        self.view.update()

    def add_shape(self, kind, label):
        self.scene.begin()
        self.scene.add(kind, label)
        self.selected_group = None
        self.after_scene_change(True)
        self.app_ref.status_label.setText(f"Added a {label.lower()} to the 3D scene.")

    # --- the FreeCAD engine ------------------------------------------------
    def exact_solid(self):
        """Ask FreeCAD for the exact solid of the pads and pockets."""
        command = find_freecad_cmd()
        if not command:
            self.info.setText("FreeCAD is not installed. Get it from freecad.org, "
                              "or run the installer that carries it.")
            return None
        folder = tempfile.mkdtemp(prefix="omp_freecad_")
        stl_path = os.path.join(folder, "exact.stl")
        step_path = os.path.join(folder, "exact.step")
        script = freecad_build_script(self.scene, stl_path, step_path)
        if script is None:
            self.info.setText(
                "Exact Solid sends prism Pads and Pockets to FreeCAD. Make a Pad "
                "first, or hide the other holes and pads; a Pocket cannot stand alone.")
            return None
        script_path = os.path.join(folder, "build.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(script)
        argv = (list(command) if isinstance(command, (list, tuple))
                else [command])
        # FreeCAD owns its command line, so only the script goes on it.
        argv = argv + [script_path]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.info.setText("FreeCAD is building the exact solid...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            if omp_freecad_pool is not None:
                # The kept-alive worker pays the FreeCAD start once, and falls
                # back to the one-shot path when it cannot run.
                result = omp_freecad_pool.run_freecad(command, script,
                                                      timeout=280)
            else:
                result = subprocess.run(argv, capture_output=True, text=True,
                                        timeout=280, creationflags=flags)
        except Exception as exc:
            omp_support.log_error("Exact Solid", exc)
            self.info.setText("FreeCAD did not start: %s" % exc)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        if result.returncode < 0 and result.stderr:
            omp_support.log_error("Exact Solid: %s" % result.stderr)
            self.info.setText("FreeCAD did not start: %s" % result.stderr)
            return None
        if not os.path.isfile(stl_path):
            lines = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()
            tail = lines[-1] if lines else ""
            self.info.setText("FreeCAD made no solid. " + tail)
            return None
        triangles = read_stl_triangles(stl_path)
        if not triangles:
            self.info.setText("FreeCAD made a file with no triangles.")
            return None
        mesh = np.asarray(triangles, dtype=float)
        low = mesh.reshape(-1, 3).min(axis=0)
        high = mesh.reshape(-1, 3).max(axis=0)
        self.scene.begin()
        obj = Obj3D("mesh", self.scene.next_name("Exact Solid"))
        obj.mesh = mesh
        obj.size = [max(0.1, float(high[i] - low[i])) for i in range(3)]
        obj.pos = [0.0, 0.0, 0.0]
        obj.color = "#fbbf24"
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.after_scene_change(True)
        saved_step = ("STEP: %s" % step_path if os.path.isfile(step_path) else "")
        self.info.setText("%s from FreeCAD: %.1f mm3, %d triangles. %s"
                          % (obj.name, mesh_volume(mesh), len(mesh), saved_step))
        return obj

    def open_in_freecad(self):
        """Save the pads and pockets as a FreeCAD document and open the real FreeCAD."""
        command = find_freecad_cmd()
        gui = find_freecad_gui()
        if not command or not gui:
            self.info.setText("FreeCAD is not installed. Get it from freecad.org, "
                              "or run the installer that carries it.")
            return None
        if freecad_build_script(self.scene, "", "") is None:
            self.info.setText(
                "Open in FreeCAD sends prism Pads and Pockets to FreeCAD. Make a "
                "Pad first, or hide the other holes and pads; a Pocket cannot stand alone.")
            return None
        path, _ = QFileDialog.getSaveFileName(
            self, "Save FreeCAD Document",
            os.path.join(data_subfolder("exports"), "exact_model.FCStd"),
            "FreeCAD Document (*.FCStd)")
        if not path:
            return None
        if not path.lower().endswith(".fcstd"):
            path += ".FCStd"
        folder = tempfile.mkdtemp(prefix="omp_freecad_doc_")
        script_path = os.path.join(folder, "make_doc.py")
        doc_script = freecad_document_script(self.scene, path) or ""
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(doc_script)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.info.setText("FreeCAD is writing the document...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            if omp_freecad_pool is not None:
                result = omp_freecad_pool.run_freecad(command, doc_script,
                                                      timeout=280)
            else:
                result = subprocess.run([command, script_path],
                                        capture_output=True,
                                        text=True, timeout=280,
                                        creationflags=flags)
        except Exception as exc:
            omp_support.log_error("Open in FreeCAD", exc)
            self.info.setText("FreeCAD did not start: %s" % exc)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        if result.returncode < 0 and result.stderr:
            omp_support.log_error("Open in FreeCAD: %s" % result.stderr)
            self.info.setText("FreeCAD did not start: %s" % result.stderr)
            return None
        if not os.path.isfile(path):
            output = ((result.stdout or "") + (result.stderr or "")).strip()
            lines = output.splitlines()
            self.info.setText("FreeCAD saved no document. "
                              + (lines[-1] if lines else ""))
            return None
        try:
            subprocess.Popen([gui, path])
        except Exception as exc:
            self.info.setText("The document is saved, but FreeCAD did not open: %s" % exc)
            return None
        self.info.setText("FreeCAD is open with %s. Save it there with File > Save."
                          % os.path.basename(path))
        return path

    # --- Sketcher ---------------------------------------------------------
    def new_sketch(self):
        """Make a sketch from the numbers and the plane that are picked."""
        plane = self.sketch_plane.currentData() or "xy"
        shape = self.sketch_shape.currentData() or "rect"
        width = float(self.sketch_w.value())
        height = float(self.sketch_h.value())
        sketch = Sketch2D(plane)
        if shape == "circle":
            sketch.add_circle(width * 0.5)
        elif shape == "polygon":
            sketch.add_polygon(self.sketch_sides.value(), width * 0.5)
        else:
            sketch.add_rectangle(width, height)
        sketch.solve()
        self.scene.begin()
        obj = Obj3D("sketch", self.scene.next_name("Sketch"))
        obj.sketch = sketch
        obj.pos = [0.0, 0.0, 0.0]
        obj.size = [max(1.0, width), max(1.0, height), 0.0]
        obj.assembly = None
        if self.selected_group:
            obj.assembly = self.selected_group
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.selected_group = None
        self.after_scene_change(True)
        self._show_sketch_info()
        self.info.setText("Sketch made. Press Pad to add material, or Pocket to cut it.")
        return obj

    def _current_sketch(self):
        obj = self.scene.current()
        if obj is not None and obj.kind == "sketch" and obj.sketch is not None:
            return obj
        for other in reversed(self.scene.objects):
            if other.kind == "sketch" and other.sketch is not None:
                return other
        return None

    def _pad_depth_changed(self, value):
        if self._syncing:
            return
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            return
        self.scene.begin(merge=True)
        self.edit_feature_depth(float(value))
        self.scene.touch()
        self.after_scene_change(True)

    def _rebuild_feature(self):
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            self.info.setText("Pick a pad or a pocket first.")
            return
        self.scene.begin()
        self.edit_feature_depth(float(self.pad_depth_field.value()))
        self.scene.touch()
        self.after_scene_change(True)
        self.info.setText("%s built again: depth %g mm."
                          % (obj.name, self.pad_depth_field.value()))

    def _show_sketch_info(self):
        obj = self._current_sketch()
        self.constraint_list.clear()
        if obj is None:
            self.sketch_info.setText("No sketch yet. Press Create Sketch.")
            return
        sketch = obj.sketch
        for constraint in sketch.constraints:
            item = QListWidgetItem(constraint_text(constraint))
            item.setToolTip(constraint.get("kind", ""))
            self.constraint_list.addItem(item)
        self.sketch_info.setText(
            "%s: %d point(s), %d line(s), %d constraint(s), %d DoF. "
            "Error %.1e mm." % (obj.name, len(sketch.points), len(sketch.lines),
                                len(sketch.constraints), sketch.dof,
                                sketch.solved_error))

    def delete_constraint(self):
        obj = self._current_sketch()
        if obj is None:
            return
        row = self.constraint_list.currentRow()
        if row < 0:
            self.info.setText("Pick a constraint in the list first.")
            return
        self.scene.begin()
        obj.sketch.delete_constraint(row)
        obj.sketch.solve()
        self.scene.touch()
        self.after_scene_change(True)
        self._show_sketch_info()

    def add_loose_line(self):
        obj = self._current_sketch()
        if obj is None:
            obj = self.new_sketch()
        self.scene.begin()
        size = max(5.0, float(self.sketch_w.value()) * 0.5)
        obj.sketch.add_loose_line(size, 0.0, size, size)
        obj.sketch.solve()
        self.scene.touch()
        self.after_scene_change(True)
        self._show_sketch_info()

    def sketch_feature(self, sketch_obj, depth, cut, obj=None):
        """A Pad or a Pocket from a sketch, as a prism on the sketch plane."""
        outline = sketch_obj.sketch.outline()
        if not outline:
            return None
        points = np.asarray(outline, dtype=float)
        centre = points.mean(axis=0)
        low, high = points.min(axis=0), points.max(axis=0)
        plane = sketch_obj.sketch.plane
        to_world = sketch_plane_map(plane)
        base = to_world(float(centre[0]), float(centre[1]), 0.0)
        normal = {"xy": (0.0, 0.0, 1.0), "xz": (0.0, 1.0, 0.0),
                  "yz": (1.0, 0.0, 0.0)}.get(plane, (0.0, 0.0, 1.0))
        rotation = {"xy": [0.0, 0.0, 0.0], "xz": [90.0, 0.0, 0.0],
                    "yz": [0.0, 90.0, 0.0]}.get(plane, [0.0, 0.0, 0.0])
        if obj is None:
            obj = Obj3D("prism", self.scene.next_name("Pocket" if cut else "Pad"))
            self.scene.objects.append(obj)
            self.scene.selected = len(self.scene.objects) - 1
        obj.profile = [(float(x - centre[0]), float(y - centre[1]))
                       for x, y in points]
        obj.size = [max(0.1, float(high[0] - low[0])),
                    max(0.1, float(high[1] - low[1])), max(0.1, float(depth))]
        obj.rot = rotation
        obj.pos = [float(base[i] + normal[i] * float(depth) * 0.5)
                   for i in range(3)]
        obj.hole = bool(cut)
        obj.color = "#f87171" if cut else SHAPE_COLORS.get("prism", "#fbbf24")
        obj.assembly = sketch_obj.assembly
        obj.pad_source = sketch_obj.name
        obj.pad_depth = float(depth)
        return obj

    def _make_feature(self, cut):
        sketch_obj = self._current_sketch()
        if sketch_obj is None:
            self.info.setText("Make a sketch first.")
            return None
        if not sketch_obj.sketch.outline():
            self.info.setText("The sketch has no closed outline to use.")
            return None
        depth = float(self.sketch_d.value())
        self.scene.begin()
        obj = self.sketch_feature(sketch_obj, depth, cut)
        if obj is None:
            self.scene.undo_stack.pop()
            return None
        sketch_obj.sketch.features.append(
            {"kind": "pocket" if cut else "pad", "name": obj.name,
             "depth": depth})
        self.scene.touch()
        self.selected_group = None
        self.after_scene_change(True)
        self.info.setText("%s made: %.1f mm3, depth %g mm."
                          % (obj.name, feature_volume(obj), depth))
        return obj

    def pad_sketch(self):
        return self._make_feature(False)

    def pocket_sketch(self):
        return self._make_feature(True)

    def edit_feature_depth(self, value):
        """Change the depth of the picked pad or pocket and build it again."""
        obj = self.scene.current()
        if obj is None or not obj.pad_source:
            return
        source = next((o for o in self.scene.objects
                       if o.name == obj.pad_source and o.kind == "sketch"), None)
        if source is None or not source.sketch.outline():
            self.info.setText("The sketch of this feature is gone.")
            return
        self.sketch_feature(source, float(value), obj.hole, obj=obj)
        for record in source.sketch.features:
            if record.get("name") == obj.name:
                record["depth"] = float(value)
    def add_sketch(self):
        plane = self.sketch_plane.currentData()
        shape = self.sketch_shape.currentData()
        width = self.sketch_w.value()
        height = self.sketch_h.value()
        depth = self.sketch_d.value()
        if shape == "circle":
            radius = width * 0.5
            points = [(radius * np.cos(2.0 * np.pi * i / 48),
                       radius * np.sin(2.0 * np.pi * i / 48)) for i in range(48)]
            size = [width, width, depth]
            label = "Circle"
        elif shape == "polygon":
            sides = max(3, int(self.sketch_sides.value()))
            radius = width * 0.5
            points = [(radius * np.cos(2.0 * np.pi * i / sides + np.pi / 2.0),
                       radius * np.sin(2.0 * np.pi * i / sides + np.pi / 2.0))
                      for i in range(sides)]
            size = [width, width, depth]
            label = f"Polygon {sides}"
        else:
            if self.sketch_equal.isChecked():
                height = width
            hw, hh = width * 0.5, height * 0.5
            points = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
            size = [width, height, depth]
            label = "Rectangle"
        self.scene.begin()
        base = "Polygon" if shape == "polygon" else label
        obj = Obj3D("prism", self.scene.next_name(base))
        if shape == "polygon":
            obj.name += f" ({int(self.sketch_sides.value())} sides)"
        obj.profile = points
        obj.size = size
        obj.equal_sides = shape == "rect" and self.sketch_equal.isChecked()
        obj.pos = [0.0, 0.0, depth * 0.5]
        obj.rot = {"xy": [0.0, 0.0, 0.0], "xz": [90.0, 0.0, 0.0],
                   "yz": [0.0, 90.0, 0.0]}[plane]
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Added a {label.lower()} sketch, {depth:g} mm deep.")

    def combine_shapes(self):
        """Cut the hole shapes out of the solids, and make one new shape."""
        picks = []
        for kind, value in self.selected_rows():
            if kind == "object":
                picks.append(value)
        if not picks:
            picks = list(range(len(self.scene.objects)))
        picks = sorted(set(picks))
        if len(picks) < 2:
            self.app_ref.status_label.setText(
                "Pick at least two shapes: the solid ones and the hole ones.")
            return
        objects = [self.scene.objects[index] for index in picks]
        solids = [obj for obj in objects if obj.kind != "mesh" and not obj.hole]
        holes = [obj for obj in objects if obj.hole]
        if not solids:
            self.app_ref.status_label.setText(
                "Mark at least one picked shape as a solid, not as A Hole.")
            return
        if not holes:
            self.app_ref.status_label.setText(
                "Mark at least one picked shape as A Hole, so the cut has a shape.")
            return
        self.app_ref.status_label.setText("Building the combined shape...")
        QApplication.processEvents()
        triangles = combine_objects(objects)
        if not triangles:
            QMessageBox.information(self, "Combine",
                                    "Nothing is left after the cut.")
            self.app_ref.status_label.setText("The cut left no shape.")
            return
        name, ok = QInputDialog.getText(self, "Combine Shapes",
                                        "Name for the new shape:",
                                        text=self.scene.next_name("Combined"))
        if not ok or not name.strip():
            self.app_ref.status_label.setText("Combine cancelled.")
            return
        self.scene.begin()
        for index in reversed(picks):
            self.scene.remove(index)
        array = np.asarray(triangles, dtype=float)
        corners_low = []
        corners_high = []
        for item in objects:
            if item.hole or item.kind == "mesh":
                continue
            low_edge, high_edge = object_bounds(item)
            corners_low.append(low_edge)
            corners_high.append(high_edge)
        if corners_low:
            array = fit_mesh_bounds(array, np.min(np.vstack(corners_low), axis=0),
                                    np.max(np.vstack(corners_high), axis=0))
        low = array.reshape(-1, 3).min(axis=0)
        high = array.reshape(-1, 3).max(axis=0)
        centre = (low + high) * 0.5
        obj = Obj3D("mesh", name.strip())
        obj.mesh = array - centre
        obj.pos = [float(centre[0]), float(centre[1]), float(centre[2])]
        obj.size = [max(1.0, float(high[i] - low[i])) for i in range(3)]
        obj.color = SHAPE_COLORS.get("mesh", "#cbd5e1")
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Made \u201c{obj.name}\u201d from the cut, with {len(obj.mesh)} triangles.")

    def duplicate(self):
        obj = self.scene.current()
        if obj is None:
            return
        self.scene.begin()
        clone = Obj3D.from_dict(obj.to_dict())
        clone.name = self.scene.next_name(obj.kind.capitalize())
        clone.pos = [obj.pos[0] + 10.0, obj.pos[1] + 10.0, obj.pos[2]]
        self.scene.objects.append(clone)
        self.scene.selected = len(self.scene.objects) - 1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)

    def delete(self):
        obj = self.scene.current()
        if obj is None:
            return
        name = obj.assembly
        self.scene.begin()
        self.scene.remove(self.scene.selected)
        if name and not self.scene.assembly_members(name):
            self.scene.assemblies.pop(name, None)
            if self.selected_group == name:
                self.selected_group = None
        self.after_scene_change(True)

    def clear(self):
        if not self.scene.objects and not self.scene.assemblies:
            return
        self.scene.begin()
        self.scene.objects = []
        self.scene.assemblies = {}
        self.scene.selected = -1
        self.selected_group = None
        self.scene.touch()
        self.after_scene_change(True)

    def undo(self):
        if self.scene.undo():
            self.after_scene_change(True)
            self.app_ref.status_label.setText("3D: undo")
        else:
            self.app_ref.status_label.setText("Nothing to undo in the 3D scene.")

    def redo(self):
        if self.scene.redo():
            self.after_scene_change(True)
            self.app_ref.status_label.setText("3D: redo")
        else:
            self.app_ref.status_label.setText("Nothing to redo in the 3D scene.")

    # --- files ------------------------------------------------------------
    def export_stl(self):
        if not self.scene.objects:
            self.app_ref.status_label.setText("Add a shape before you export.")
            return
        if any(scene_object_visible(self.scene, o) and o.hole and o.kind == "mesh"
               for o in self.scene.objects):
            QMessageBox.information(
                self, "Export STL",
                "A mesh cannot cut another shape. Mark a shape as A Hole to cut, "
                "or use Combine to make a cut mesh first.")
        path, _ = QFileDialog.getSaveFileName(self, "Export STL Mesh",
                                             os.path.join(data_subfolder("exports"),
                                                          "3d_object.stl"),
                                             "STL Mesh (*.stl)")
        if not path:
            return
        if not path.lower().endswith(".stl"):
            path += ".stl"
        self.app_ref.status_label.setText("Building the mesh, with holes cut out...")
        triangles = build_solid_mesh(self.scene)
        if not triangles:
            QMessageBox.warning(self, "Export STL",
                                "There is nothing to export. A hole alone cuts nothing.")
            return
        verts = []
        faces = []
        for tri in triangles:
            base = len(verts)
            verts.extend(tri)
            faces.append((base, base + 1, base + 2))
        try:
            write_stl_file(path, verts, faces, "OmniPixel Studio object")
        except Exception as exc:
            QMessageBox.critical(self, "Export STL", f"Could not write the file:\n{exc}")
            return
        self.app_ref.status_label.setText(
            f"Saved {len(faces)} triangles to {os.path.basename(path)}.")

    def export_obj(self):
        """Export the same solid mesh as a Wavefront OBJ file."""
        if not self.scene.objects:
            self.app_ref.status_label.setText("Add a shape before you export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export OBJ Object",
                                              os.path.join(data_subfolder("exports"),
                                                           "omnipixel-object.obj"),
                                              "Wavefront OBJ (*.obj)")
        if not path:
            return
        if not path.lower().endswith(".obj"):
            path += ".obj"
        self.app_ref.status_label.setText("Building the mesh, with holes cut out...")
        triangles = build_solid_mesh(self.scene)
        if not triangles:
            QMessageBox.warning(self, "Export OBJ",
                                "There is nothing to export. A hole alone cuts nothing.")
            return
        try:
            write_obj_mesh(path, triangles)
        except Exception as exc:
            QMessageBox.critical(self, "Export OBJ", f"Could not write the file:\n{exc}")
            return
        self.app_ref.status_label.setText(
            f"Saved {len(triangles)} triangles to {os.path.basename(path)}.")

    def import_stl(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import 3D File", "",
                                              "3D Object (*.stl *.obj)")
        if not path:
            return
        try:
            tris = read_3d_triangles(path)
        except Exception as exc:
            QMessageBox.critical(self, "Import 3D File", f"Could not read the file:\n{exc}")
            return
        if not tris:
            QMessageBox.warning(self, "Import STL", "The file has no triangles.")
            return
        if len(tris) > 20000:
            tris = tris[:20000]
            QMessageBox.information(self, "Import STL",
                                    "The mesh is large. The first 20000 triangles are shown.")
        self.scene.begin()
        obj = Obj3D("mesh", self.scene.next_name("Mesh"))
        obj.mesh = np.array(tris, dtype=float)
        obj.pos = [0.0, 0.0, 0.0]
        self.scene.objects.append(obj)
        self.scene.selected = len(self.scene.objects) - 1
        self.scene.touch()
        self.after_scene_change(True)
        self.app_ref.status_label.setText(
            f"Imported {len(tris)} triangles from {os.path.basename(path)}.")

use_live_globals(globals())
