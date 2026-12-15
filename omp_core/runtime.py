"""Link between the main app module and the split engine and tab modules.

The main app file holds the shared constants, helper functions and small
classes in one namespace. The split modules keep real module names and source
files, but their classes must see the same live namespace. That way a test
patch such as ``omp.QAudioSink = Fake`` reaches the moved classes too.

A split module can also be imported by itself. In that case this module loads
``omnipixel-v5.py`` from the folder above ``omp_core`` once. If the main file
is missing, the import fails with a clear RuntimeError.
"""

import importlib
import importlib.util
import os
import sys
import types

_APP_GLOBALS = None
_LOADING = set()

# Module name -> the public classes that belong to the main app namespace.
SPLIT_MODULES = {
    "omp_engine": ("PhotoshopEngine",),
    "omp_tab_3d": ("ObjectEditor3D",),
    "omp_tab_audio": ("AudioEditor",),
    "omp_tab_video": ("VideoWorkspace",),
    "omp_app": ("OmniPixelApp",),
}


def set_app_globals(namespace):
    """Remember the main app module's global dictionary."""
    global _APP_GLOBALS
    _APP_GLOBALS = namespace


def app_globals():
    """The live global dictionary of the main app module."""
    if _APP_GLOBALS is None:
        raise RuntimeError(
            "The main app module is not loaded. Import omnipixel-v5.py first.")
    return _APP_GLOBALS


def _main_script_path():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "omnipixel-v5.py")


def _load_app_from_disk(module_name):
    """Load omnipixel-v5.py once so a split module works on its own."""
    main_path = _main_script_path()
    if not os.path.isfile(main_path):
        raise RuntimeError(
            "Cannot import %s on its own: omnipixel-v5.py was not found "
            "beside the omp_core folder (%s). Keep the source files together "
            "or import omnipixel-v5.py first." % (module_name, main_path))
    loaded = sys.modules.get("_omnipixel_app")
    if loaded is not None:
        if _APP_GLOBALS is not None:
            return
        raise RuntimeError(
            "The app module did not finish loading for %s." % module_name)
    spec = importlib.util.spec_from_file_location("_omnipixel_app", main_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(
            "Cannot load omnipixel-v5.py from %s for %s."
            % (main_path, module_name))
    module = importlib.util.module_from_spec(spec)
    sys.modules["_omnipixel_app"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop("_omnipixel_app", None)
        raise
    if _APP_GLOBALS is None:
        sys.modules.pop("_omnipixel_app", None)
        raise RuntimeError(
            "The app module did not set its shared names for %s."
            % module_name)


def bind_live_globals(module_globals):
    """Copy the app names into a split module before its classes are made."""
    module_name = module_globals.get("__name__", "the split module")
    if _APP_GLOBALS is None:
        _LOADING.add(module_name)
        try:
            _load_app_from_disk(module_name)
        finally:
            _LOADING.discard(module_name)
    live = app_globals()
    own = {}
    for key in ("__name__", "__file__", "__package__", "__spec__",
                "__loader__", "__cached__"):
        if key in module_globals:
            own[key] = module_globals[key]
    for key, value in live.items():
        if key.startswith("__") and key.endswith("__"):
            continue
        module_globals[key] = value
    module_globals.update(own)


def load_split_modules(namespace=None):
    """Import the split modules and put their public classes in the app."""
    if namespace is None:
        namespace = app_globals()
    for module_name, class_names in SPLIT_MODULES.items():
        if module_name in _LOADING:
            continue
        module = importlib.import_module(module_name)
        for class_name in class_names:
            value = getattr(module, class_name)
            namespace[class_name] = value


def _rebind_function(function, live):
    """A copy of one function that looks names up in the live app module."""
    if not isinstance(function, types.FunctionType):
        return function
    if function.__globals__ is live:
        return function
    new = types.FunctionType(function.__code__, live, function.__name__,
                             function.__defaults__, function.__closure__)
    new.__kwdefaults__ = function.__kwdefaults__
    new.__annotations__ = function.__annotations__
    new.__doc__ = function.__doc__
    new.__qualname__ = function.__qualname__
    new.__module__ = function.__module__
    new.__dict__.update(function.__dict__)
    wrapped = getattr(function, "__wrapped__", None)
    if wrapped is not None:
        new.__wrapped__ = wrapped
    return new


def _rebind_value(value, live, module_name):
    if isinstance(value, types.FunctionType):
        return _rebind_function(value, live)
    if isinstance(value, staticmethod):
        return staticmethod(_rebind_function(value.__func__, live))
    if isinstance(value, classmethod):
        return classmethod(_rebind_function(value.__func__, live))
    if isinstance(value, property):
        return property(
            _rebind_function(value.fget, live) if value.fget else None,
            _rebind_function(value.fset, live) if value.fset else None,
            _rebind_function(value.fdel, live) if value.fdel else None,
            value.__doc__)
    if isinstance(value, type) and value.__module__ == module_name:
        _rebind_class(value, live, module_name)
    return value


def _rebind_class(cls, live, module_name):
    for name, value in list(cls.__dict__.items()):
        if name in ("__dict__", "__weakref__", "__doc__"):
            continue
        new = _rebind_value(value, live, module_name)
        if new is not value:
            try:
                setattr(cls, name, new)
            except (AttributeError, TypeError):
                pass


def use_live_globals(module_globals):
    """Point the moved classes' methods at the live app namespace."""
    live = app_globals()
    module_name = module_globals.get("__name__")
    for name, value in list(module_globals.items()):
        if isinstance(value, type) and value.__module__ == module_name:
            _rebind_class(value, live, module_name)
            live[name] = value
