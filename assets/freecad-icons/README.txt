FreeCAD icon files for the 3D toolbars
======================================

These 82 .svg files are copied, without a change, from the FreeCAD source
(FreeCAD 1.1, LGPL-2.1-or-later, https://www.freecad.org). Each file is the
icon that FreeCAD itself shows for that command. The paths below are from the
FreeCAD source tree.

Part Design, src/Mod/PartDesign/Gui/Resources/icons/
    PartDesign_AdditiveBox.svg       Additive Box
    PartDesign_AdditiveCylinder.svg  Additive Cylinder
    PartDesign_AdditiveSphere.svg    Additive Sphere
    PartDesign_AdditiveCone.svg      Additive Cone
    PartDesign_AdditiveTorus.svg     Additive Torus
    PartDesign_Pad.svg               Pad
    PartDesign_Pocket.svg            Pocket
    PartDesign_Hole.svg              Hole
    PartDesign_Boolean.svg           Boolean
    PartDesign_Body.svg              Create Body
    PartDesign_Fillet.svg            Fillet
    PartDesign_Chamfer.svg           Chamfer
    PartDesign_Thickness.svg         Thickness

Part, src/Mod/Part/Gui/Resources/icons/
    parametric/Part_Box_Parametric.svg       Box
    parametric/Part_Cylinder_Parametric.svg  Cylinder
    parametric/Part_Sphere_Parametric.svg    Sphere
    parametric/Part_Cone_Parametric.svg      Cone
    parametric/Part_Torus_Parametric.svg     Torus
    booleans/Part_Cut.svg                    Cut
    booleans/Part_CheckGeometry.svg          Check Geometry
    Part_Feature.svg                         Exact Solid

Sketcher, src/Mod/Sketcher/Gui/Resources/icons/
    general/Sketcher_NewSketch.svg               Create Sketch
    general/Sketcher_LeaveSketch.svg             Close Sketch
    geometry/Sketcher_CreateRectangle.svg        Create Rectangle
    geometry/Sketcher_CreateCircle.svg           Create Circle
    geometry/Sketcher_CreateRegularPolygon.svg   Create Polygon
    constraints/Constraint_EqualLength.svg       Equal Sides
    tools/Sketcher_DeleteConstraints.svg         Delete Constraint

The standard toolbars, src/Gui/Icons/
    document-new.svg          New
    document-open.svg         Open
    document-save.svg         Save
    zoom-selection.svg        Fit selection
    view-refresh.svg          Refresh
    view-isometric.svg        Standard views (also Isometric)
    align-to-selection.svg    Align to selection
    DrawStyleAsIs.svg         Draw style
    umf-measurement.svg       Measure
    MassPropertiesIcon.svg    Mass properties (Mod/Measure)
    Geofeaturegroup.svg       Part
    folder.svg                Group
    VarSet.svg                Var set
    WhatsThis.svg             What's this?
    Link.svg                  Link

Part Design, the rest
    PartDesign_Revolution.svg        Revolution
    PartDesign_AdditiveLoft.svg      Additive Loft
    PartDesign_AdditivePipe.svg      Additive Pipe
    PartDesign_AdditiveHelix.svg     Additive Helix
    PartDesign_Groove.svg            Groove
    PartDesign_SubtractiveLoft.svg   Subtractive Loft
    PartDesign_SubtractivePipe.svg   Subtractive Pipe
    PartDesign_SubtractiveHelix.svg  Subtractive Helix
    PartDesign_SubtractiveBox.svg    Subtractive primitives
    PartDesign_SubtractiveCylinder.svg
    PartDesign_SubtractiveSphere.svg
    PartDesign_SubtractiveCone.svg
    PartDesign_SubtractiveTorus.svg
    PartDesign_Draft.svg              Draft
    PartDesign_Defeaturing.svg        Defeaturing
    PartDesign_Mirrored.svg           Mirrored
    PartDesign_LinearPattern.svg      Linear Pattern
    PartDesign_PolarPattern.svg       Polar Pattern
    PartDesign_CircularPattern.svg    Circular Pattern
    PartDesign_PathPattern.svg        Path Pattern
    PartDesign_PointPattern.svg       Point Pattern
    PartDesign_MultiTransform.svg     MultiTransform
    PartDesign_SubShapeBinder.svg     Create SubShapeBinder
    PartDesign_Clone.svg              Clone
    Sketcher_ValidateSketch.svg       Validate Sketch

Edit and the earlier files, src/Gui/Icons/
    edit-undo.svg                Undo
    edit-redo.svg                Redo
    Std_DuplicateSelection.svg   Duplicate
    delete.svg                   Delete
    Unlink.svg                   Ungroup
    clear-selection.svg          Clear All
    Std_ToggleVisibility.svg     Show Body
    Std_Import.svg               Import
    Std_Export.svg               Export STL, Export OBJ
    zoom-all.svg                 Fit
    view-front.svg               Front
    view-top.svg                 Top
    view-right.svg               Right
    view-isometric.svg           Isometric
    freecad.svg                  Open in FreeCAD

Two buttons, Ungroup and Clear All, have no exact FreeCAD command. They use
the closest FreeCAD icons: Unlink (Unlink a shape from a body) and
clear-selection. If the icon folder is missing, the app draws a simple line
icon for every button instead, so the toolbars still work.

The files are data for the app only. OmniPixel Studio does not change them.
