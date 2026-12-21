# amflow-picam

A small HTTP server for a Raspberry Pi CSI camera (Camera Module 3 and others) built on
Picamera2. It serves camera-streamer's URL shape, so OctoPrint and AMFlow can use it as
a drop-in, and adds a focus API for calibration.

| Request | What it does |
|---|---|
| `GET /?action=snapshot` | latest JPEG |
| `GET /?action=stream` | MJPEG stream |
| `GET /?action=metadata` | camera metadata of the next frame (JSON) |
| `GET /?action=controls` | focus state, saved lock, lens limits, server version |
| `POST /?action=focus&mode=manual&lens=<dioptres>[&persist=1]` | fixed focus; `persist=1` saves it as the lock, reapplied at every start (localhost only) |
| `POST /?action=focus&mode=continuous` | continuous autofocus (localhost only) |
| `POST /?action=unlock` | forget the saved lock, back to autofocus (localhost only) |

## Install

Picamera2 and libcamera come from the operating system, not from pip:

```bash
sudo apt install python3-picamera2
```

```bash
python3 -m venv --system-site-packages ~/amflow/venvs/picam
```

```bash
~/amflow/venvs/picam/bin/pip install "amflow-picam @ git+https://github.com/Additive-Manufacturing-Flow/amflow-picam.git@v0.1.0"
```

```bash
~/amflow/venvs/picam/bin/amflow-picam --port 8080 --width 1920 --height 1080 --fps 10
```

The user running it needs to be in the `video` group. The saved focus lock lives in
`~/.config/amflow/picam-controls.json` (`--controls` to change). On AMFlow stations,
`amflow-station`'s `install.sh --camera picam` does all of this.

## Origin

Packaged from `picam_http.py` 2026-09-24.2 (station_prusa_mk4s_02, amflow-camera-calib)
with the HTTP API unchanged; the AMFlow calibration app's `picam_http` backend talks to
it as before. Changes: the default lock file moved from next to the script to
`~/.config/amflow/`, `server_version` reads `amflow-picam <version> (api 2026-09-24.2)`,
and Picamera2 is imported only when a camera is opened.

## Network and privacy

The server listens on all network interfaces. Its HTTP stream and metadata have no authentication or encryption. Anyone who can reach the port can view the camera. Run it on a trusted network, restrict access with a firewall, and avoid exposing it to the internet. Focus control requests are accepted only from localhost.

## Development

Install with `pip install -e ".[dev]"` and run `python -m pytest`. Tests use a fake camera and do not require Raspberry Pi hardware.

## Citation and license

See [CITATION.cff](CITATION.cff) for citation metadata and [LICENSE](LICENSE) for the Apache 2.0 license.
