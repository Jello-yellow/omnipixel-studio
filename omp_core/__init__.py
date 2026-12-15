"""Core package for OmniPixel Studio.

The parts that do not need the main window live here: the layer model
(``omp_core.model``), the PSD file format (``omp_core.formats``), a few
self-contained widgets and dialogs (``omp_core.widgets``), and the lazy
import helpers (``omp_core.lazy``).

Nothing heavy is imported when this package is imported, so the app can
start before OpenCV, PyTorch or the feature modules load.
"""

__all__ = ["formats", "lazy", "model", "widgets"]
