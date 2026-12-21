"""amflow-picam: MJPEG/snapshot HTTP server for a Raspberry Pi CSI camera (Picamera2).

Serves camera-streamer's URL shape (``/?action=snapshot|stream``) plus metadata and a
focus API used by the AMFlow calibration app. Picamera2 and libcamera come from the
operating system (Raspberry Pi OS ``python3-picamera2``), not from pip, so run it from
a venv created with ``--system-site-packages``.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version

_DIST_NAME = "amflow-picam"
_VERSION_FALLBACK = "unknown"


def _package_version(dist_name: str = _DIST_NAME) -> str:
    """The installed distribution's version; ``[project] version`` in pyproject.toml
    is the single source of truth. ``"unknown"`` when run from a bare source tree."""
    try:
        return _distribution_version(dist_name)
    except PackageNotFoundError:
        return _VERSION_FALLBACK


__version__ = _package_version()
