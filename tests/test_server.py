"""amflow-picam server tests with a fake camera — no Picamera2/libcamera needed."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from amflow_picam import server as srv

MANUAL, CONTINUOUS = "AfModeManual", "AfModeContinuous"


class FakeCam:
    def __init__(self, autofocus=True):
        self.camera_controls = {"AfMode": (0, 2, 0), "LensPosition": (0.0, 15.0, 1.0)} if autofocus else {}
        self.sent = []

    def set_controls(self, c):
        self.sent.append(c)

    def capture_metadata(self):
        return {"ExposureTime": 1000, "LensPosition": 3.0, "Unserialisable": object()}


def make_focus(tmp_path, autofocus=True):
    return srv.Focus(FakeCam(autofocus), str(tmp_path / "cfg" / "picam-controls.json"),
                     manual_mode=MANUAL, continuous_mode=CONTINUOUS)


class TestFocus:
    def test_manual_sets_controls_without_persisting(self, tmp_path):
        f = make_focus(tmp_path)
        f.set_manual(3.0)
        assert f.cam.sent[-1] == {"AfMode": MANUAL, "LensPosition": 3.0}
        assert (f.mode, f.lens) == ("manual", 3.0)
        assert f.saved() is None

    def test_persist_writes_lock_and_creates_directory(self, tmp_path):
        f = make_focus(tmp_path)
        f.set_manual(3.02, persist=True)
        saved = json.loads((tmp_path / "cfg" / "picam-controls.json").read_text())["focus"]
        assert saved["mode"] == "manual" and saved["lens_position"] == 3.02 and saved["locked_at"]

    def test_out_of_range_lens_rejected(self, tmp_path):
        with pytest.raises(ValueError, match="outside"):
            make_focus(tmp_path).set_manual(99.0)

    def test_camera_without_autofocus_rejects_focus(self, tmp_path):
        f = make_focus(tmp_path, autofocus=False)
        with pytest.raises(ValueError, match="no adjustable focus"):
            f.set_manual(1.0)
        f.apply_saved()  # must not raise: nothing to apply
        assert f.cam.sent == []

    def test_unlock_forgets_lock_but_keeps_other_keys(self, tmp_path):
        f = make_focus(tmp_path)
        f.set_manual(2.0, persist=True)
        path = tmp_path / "cfg" / "picam-controls.json"
        data = json.loads(path.read_text())
        data["other"] = 1
        path.write_text(json.dumps(data))
        f.set_continuous(forget_lock=True)
        assert json.loads(path.read_text()) == {"other": 1}
        assert f.cam.sent[-1] == {"AfMode": CONTINUOUS}

    def test_apply_saved_restores_lock(self, tmp_path):
        make_focus(tmp_path).set_manual(4.5, persist=True)
        f = make_focus(tmp_path)
        f.apply_saved()
        assert f.cam.sent[-1] == {"AfMode": MANUAL, "LensPosition": 4.5}

    def test_apply_saved_defaults_to_continuous(self, tmp_path):
        f = make_focus(tmp_path)
        f.apply_saved()
        assert f.cam.sent[-1] == {"AfMode": CONTINUOUS}

    def test_state_reports_version_and_api(self, tmp_path):
        st = make_focus(tmp_path).state()
        assert st["server_version"].startswith("amflow-picam ")
        assert srv.API_VERSION in st["server_version"]
        assert st["lens_limits"] == [0.0, 15.0, 1.0]


def test_default_controls_path_respects_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert srv.default_controls_path() == str(tmp_path / "amflow" / "picam-controls.json")


def test_is_local():
    assert srv.is_local("127.0.0.1") and srv.is_local("::1") and srv.is_local("::ffff:127.0.0.1")
    assert not srv.is_local("192.168.1.20")


@pytest.fixture
def running(tmp_path):
    s = srv.Server(("127.0.0.1", 0), srv.Handler)
    s.frame_timeout = 0.2
    s.frames, s.cam, s.focus = srv.FrameBuffer(), FakeCam(), make_focus(tmp_path)
    s.focus.cam = s.cam
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s, f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()
    s.server_close()


def get(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


class TestHttp:
    def test_snapshot_without_frame_is_503(self, running):
        _, base = running
        with pytest.raises(urllib.error.HTTPError) as e:
            get(f"{base}/?action=snapshot")
        assert e.value.code == 503

    def test_snapshot_returns_latest_frame(self, running):
        s, base = running
        s.frames.write(b"\xff\xd8jpeg")
        status, ctype, body = get(f"{base}/?action=snapshot")
        assert (status, ctype, body) == (200, "image/jpeg", b"\xff\xd8jpeg")

    def test_controls_json(self, running):
        _, base = running
        status, ctype, body = get(f"{base}/?action=controls")
        assert status == 200 and ctype == "application/json"
        assert json.loads(body)["has_autofocus"] is True

    def test_metadata_drops_unserialisable_values(self, running):
        _, base = running
        md = json.loads(get(f"{base}/?action=metadata")[2])
        assert md == {"ExposureTime": 1000, "LensPosition": 3.0}

    def test_unknown_action_404(self, running):
        _, base = running
        with pytest.raises(urllib.error.HTTPError) as e:
            get(f"{base}/?action=nope")
        assert e.value.code == 404

    def test_post_focus_manual_persist(self, running):
        s, base = running
        st = json.loads(get(f"{base}/?action=focus&mode=manual&lens=3.0&persist=1", "POST")[2])
        assert st["mode"] == "manual" and st["saved_lock"]["lens_position"] == 3.0

    def test_post_bad_lens_is_400(self, running):
        _, base = running
        with pytest.raises(urllib.error.HTTPError) as e:
            get(f"{base}/?action=focus&mode=manual&lens=99", "POST")
        assert e.value.code == 400

    def test_post_unknown_is_400(self, running):
        _, base = running
        with pytest.raises(urllib.error.HTTPError) as e:
            get(f"{base}/?action=reboot", "POST")
        assert e.value.code == 400

    def test_post_unlock(self, running):
        _, base = running
        get(f"{base}/?action=focus&mode=manual&lens=2.0&persist=1", "POST")
        st = json.loads(get(f"{base}/?action=unlock", "POST")[2])
        assert st["mode"] == "continuous" and st["saved_lock"] is None


def test_cli_version_does_not_need_a_camera(capsys):
    with pytest.raises(SystemExit) as e:
        srv.main(["--version"])
    assert e.value.code == 0
    assert "amflow-picam" in capsys.readouterr().out
