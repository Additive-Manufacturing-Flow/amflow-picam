"""Minimal MJPEG/snapshot server for a CSI camera (Picamera2), drop-in for camera-streamer's
URL shape, plus focus control for calibration.

GET (anyone on the network, read-only):
    /?action=snapshot    latest JPEG
    /?action=stream      MJPEG stream
    /?action=metadata    camera metadata of the next frame (JSON)
    /?action=controls    focus state: mode, lens position, saved lock, lens limits, server version

POST (only from the Pi itself, 127.0.0.1 — the calibration app sends these over SSH):
    /?action=focus&mode=manual&lens=<dioptres>[&persist=1]
        set a fixed lens position; persist=1 saves it as the LOCK in the controls file, so it
        is applied again at every start of the service (survives restarts and reboots)
    /?action=focus&mode=continuous
        continuous autofocus for now; a saved lock stays saved (applies at the next start)
    /?action=unlock
        delete the saved lock and return to continuous autofocus

Packaged from picam_http.py 2026-09-24.2 (station_prusa_mk4s_02, amflow-camera-calib) with
the HTTP API unchanged. Picamera2/libcamera are imported only when a camera is opened, so
the module imports — and is testable — on machines without a camera.
"""
import argparse
import io
import json
import os
import threading
import time
from http import server
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

from . import __version__

# The HTTP API revision the calibration app documents ("picam_http.py >= 2026-09-24.2").
API_VERSION = "2026-09-24.2"
SERVER_VERSION = f"amflow-picam {__version__} (api {API_VERSION})"
LOCAL = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def default_controls_path() -> str:
    """$XDG_CONFIG_HOME/amflow/picam-controls.json (~/.config/... when unset)."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "amflow", "picam-controls.json")


def is_local(address: str) -> bool:
    return address in LOCAL


class FrameBuffer(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.cond = threading.Condition()

    def write(self, buf):
        with self.cond:
            self.frame = bytes(buf)
            self.cond.notify_all()
        return len(buf)


class Focus:
    """Current focus state, and the saved lock in the controls file."""

    def __init__(self, cam, path, manual_mode=None, continuous_mode=None):
        self.cam, self.path = cam, path
        self.lock = threading.Lock()
        self.mode, self.lens = "continuous", None
        self.has_af = "AfMode" in cam.camera_controls
        self.limits = cam.camera_controls.get("LensPosition")
        # libcamera's AfModeEnum values; injected so tests need no libcamera.
        self._manual = manual_mode
        self._continuous = continuous_mode

    def saved(self):
        try:
            with open(self.path) as f:
                return json.load(f).get("focus")
        except (OSError, ValueError):
            return None

    def _save(self, focus):
        d = {}
        try:
            with open(self.path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            pass
        if focus is None:
            d.pop("focus", None)
        else:
            d["focus"] = focus
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, self.path)

    def set_manual(self, lens, persist=False):
        if not self.has_af:
            raise ValueError("this camera has no adjustable focus")
        lo, hi = (self.limits[0], self.limits[1]) if self.limits else (0.0, 32.0)
        if not lo <= lens <= hi:
            raise ValueError(f"lens {lens} outside {lo}..{hi} dioptres")
        with self.lock:
            self.cam.set_controls({"AfMode": self._manual, "LensPosition": float(lens)})
            self.mode, self.lens = "manual", float(lens)
            if persist:
                self._save({"mode": "manual", "lens_position": float(lens),
                            "locked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})

    def set_continuous(self, forget_lock=False):
        if not self.has_af:
            raise ValueError("this camera has no adjustable focus")
        with self.lock:
            self.cam.set_controls({"AfMode": self._continuous})
            self.mode, self.lens = "continuous", None
            if forget_lock:
                self._save(None)

    def apply_saved(self):
        s = self.saved()
        if s and s.get("mode") == "manual" and s.get("lens_position") is not None:
            self.set_manual(float(s["lens_position"]))
        elif self.has_af:
            self.set_continuous()

    def state(self):
        return {"server_version": SERVER_VERSION, "has_autofocus": self.has_af, "mode": self.mode,
                "lens_position_set": self.lens, "saved_lock": self.saved(),
                "lens_limits": list(self.limits) if self.limits else None, "controls_file": self.path}


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        action = parse_qs(urlparse(self.path).query).get("action", ["stream"])[0]
        buf = self.server.frames
        if action == "snapshot":
            with buf.cond:
                if buf.frame is None:
                    buf.cond.wait(timeout=self.server.frame_timeout)
                frame = buf.frame
            if frame is None:
                self.send_error(503, "no frame yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(frame)
        elif action == "stream":
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with buf.cond:
                        buf.cond.wait(timeout=self.server.frame_timeout)
                        frame = buf.frame
                    if frame is None:
                        continue
                    self.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode())
                    self.wfile.write(frame + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif action == "metadata":
            md = self.server.cam.capture_metadata()
            self._json({k: v for k, v in md.items() if isinstance(v, (int, float, str, list, tuple))})
        elif action == "controls":
            self._json(self.server.focus.state())
        else:
            self.send_error(404)

    def do_POST(self):
        if not is_local(self.client_address[0]):
            self._json({"error": "focus control is only accepted from the Pi itself (use SSH)"}, 403)
            return
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        f = self.server.focus
        try:
            if q.get("action") == "focus" and q.get("mode") == "manual":
                f.set_manual(float(q["lens"]), persist=q.get("persist") == "1")
            elif q.get("action") == "focus" and q.get("mode") == "continuous":
                f.set_continuous()
            elif q.get("action") == "unlock":
                f.set_continuous(forget_lock=True)
            else:
                self._json({"error": f"unknown request {q}"}, 400)
                return
        except (ValueError, KeyError) as e:
            self._json({"error": str(e)}, 400)
            return
        self._json(f.state())


class Server(ThreadingMixIn, server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    frame_timeout = 5.0


def build_parser():
    p = argparse.ArgumentParser(prog="amflow-picam", description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--fps", type=float, default=10)
    p.add_argument("--quality", type=int, default=85)
    p.add_argument("--controls", default=default_controls_path(),
                   help="file holding the saved focus lock (default: %(default)s)")
    p.add_argument("--version", action="version", version=SERVER_VERSION)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)

    from libcamera import controls  # OS package (python3-picamera2 / libcamera)
    from picamera2 import Picamera2
    from picamera2.encoders import JpegEncoder
    from picamera2.outputs import FileOutput

    cam = Picamera2()
    cfg = cam.create_video_configuration(main={"size": (a.width, a.height)}, controls={"FrameRate": a.fps})
    cam.configure(cfg)
    focus = Focus(cam, a.controls, manual_mode=controls.AfModeEnum.Manual,
                  continuous_mode=controls.AfModeEnum.Continuous)
    focus.apply_saved()
    frames = FrameBuffer()
    cam.start_recording(JpegEncoder(q=a.quality), FileOutput(frames))
    srv = Server(("0.0.0.0", a.port), Handler)
    srv.frames, srv.cam, srv.focus = frames, cam, focus
    try:
        srv.serve_forever()
    finally:
        cam.stop_recording()


if __name__ == "__main__":
    main()
