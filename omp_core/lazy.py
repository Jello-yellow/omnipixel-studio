"""Lazy imports for start-up: load a module, or a dict of facts, on first use.

``LazyModule`` stands in for a module. It imports the real module the first
time code asks for one of its attributes, then passes every later call straight
through. ``LazyDict`` is a normal dict that fills itself from a function the
first time anyone reads it, so a slow check (such as importing PyTorch to look
for a graphics card) does not run during start-up.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import threading
from typing import Any, Callable, Iterator, Mapping, MutableMapping, Optional, TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from types import ModuleType


class LazyModule:
    """A module proxy that imports the real module on first attribute use."""

    def __init__(self, name: str, label: Optional[str] = None) -> None:
        object.__setattr__(self, "_lazy_name", str(name))
        object.__setattr__(self, "_lazy_label", label or str(name))
        object.__setattr__(self, "_lazy_module", None)
        object.__setattr__(self, "_lazy_lock", threading.RLock())

    @property
    def __lazy_name__(self) -> str:
        """The import name of the real module."""
        return str(object.__getattribute__(self, "_lazy_name"))

    def is_loaded(self) -> bool:
        """True when the real module has already been imported."""
        return object.__getattribute__(self, "_lazy_module") is not None

    def load(self) -> "ModuleType":
        """Import the real module now and return it. Safe from any thread."""
        module = object.__getattribute__(self, "_lazy_module")
        if module is not None:
            return module
        with object.__getattribute__(self, "_lazy_lock"):
            module = object.__getattribute__(self, "_lazy_module")
            if module is None:
                module = importlib.import_module(self.__lazy_name__)
                object.__setattr__(self, "_lazy_module", module)
            return module

    def __getattr__(self, item: str) -> Any:
        if item.startswith("__lazy_"):
            raise AttributeError(item)
        return getattr(self.load(), item)

    def __setattr__(self, item: str, value: Any) -> None:
        if item.startswith("_lazy_"):
            object.__setattr__(self, item, value)
            return
        setattr(self.load(), item, value)

    def __delattr__(self, item: str) -> None:
        if item.startswith("_lazy_"):
            object.__delattr__(self, item)
            return
        delattr(self.load(), item)

    def __dir__(self) -> list[str]:
        if not self.is_loaded():
            return sorted(object.__dir__(self))
        return sorted(set(object.__dir__(self)) | set(dir(self.load())))

    def __repr__(self) -> str:
        state = "loaded" if self.is_loaded() else "not loaded yet"
        return f"<LazyModule {self.__lazy_name__!r} ({state})>"


class LazyDict(dict):
    """A dict that runs a loader the first time its data is needed.

    ``factory()`` returns a mapping with the starting values. Calling
    ``update(...)`` with values, or ``clear()``, counts as real data, so the
    loader does not run after that. All normal dict use works: ``dict(d)``,
    ``d[key]``, ``d.get``, ``key in d``, ``len(d)``, copy and compare.
    """

    def __init__(self, factory: Callable[[], Mapping[str, Any]],
                 name: str = "lazy dict") -> None:
        super().__init__()
        self._factory: Optional[Callable[[], Mapping[str, Any]]] = factory
        self._name = str(name)
        self._lock = threading.RLock()

    def _ensure(self) -> None:
        factory = self._factory
        if factory is None:
            return
        with self._lock:
            factory = self._factory
            if factory is None:
                return
            self._factory = None
            data = factory()
            if data:
                dict.update(self, data)

    def ensure(self) -> "LazyDict":
        """Fill the dict now, if it is still waiting for its loader."""
        self._ensure()
        return self

    def is_loaded(self) -> bool:
        """True when the loader has run or real values were put in."""
        return self._factory is None

    def __getitem__(self, key: Any) -> Any:
        self._ensure()
        return dict.__getitem__(self, key)

    def __setitem__(self, key: Any, value: Any) -> None:
        # A real value written before the first read must not be lost when
        # the loader runs: fill first, then set.
        self._ensure()
        dict.__setitem__(self, key, value)

    def __delitem__(self, key: Any) -> None:
        self._ensure()
        dict.__delitem__(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        self._ensure()
        return dict.get(self, key, default)

    def __contains__(self, key: object) -> bool:
        self._ensure()
        return dict.__contains__(self, key)

    def __iter__(self) -> Iterator[Any]:
        self._ensure()
        return dict.__iter__(self)

    def __len__(self) -> int:
        self._ensure()
        return dict.__len__(self)

    def __repr__(self) -> str:
        self._ensure()
        return dict.__repr__(self)

    def __eq__(self, other: object) -> bool:
        self._ensure()
        return dict.__eq__(self, other)

    def __ne__(self, other: object) -> bool:
        self._ensure()
        return dict.__ne__(self, other)

    def keys(self):  # type: ignore[override]
        self._ensure()
        return dict.keys(self)

    def values(self):  # type: ignore[override]
        self._ensure()
        return dict.values(self)

    def items(self):  # type: ignore[override]
        self._ensure()
        return dict.items(self)

    def copy(self):  # type: ignore[override]
        self._ensure()
        return dict.copy(self)

    def setdefault(self, key: Any, default: Any = None) -> Any:
        self._ensure()
        return dict.setdefault(self, key, default)

    def pop(self, key: Any, *args: Any) -> Any:
        self._ensure()
        return dict.pop(self, key, *args)

    def popitem(self) -> tuple[Any, Any]:
        self._ensure()
        return dict.popitem(self)

    def update(self, *args: Any, **kwargs: Any) -> None:
        if args or kwargs:
            self._ensure()
        dict.update(self, *args, **kwargs)

    def clear(self) -> None:
        # Clearing is a real change: the loader must not refill the dict.
        self._factory = None
        dict.clear(self)


def module_exists(name: str) -> bool:
    """True when a module can be imported. Cheap: it does not import it.

    In a built app the modules are packed inside the exe, so the check says
    True and the real import error (if any) shows on first use.
    """
    try:
        if getattr(sys, "frozen", False):
            return True
        return importlib.util.find_spec(str(name)) is not None
    except Exception:
        return False


def module_file(name: str) -> str:
    """The source path of a module, or an empty string when it is unknown."""
    try:
        spec = importlib.util.find_spec(str(name))
        return str(spec.origin or "") if spec is not None else ""
    except Exception:
        return ""
