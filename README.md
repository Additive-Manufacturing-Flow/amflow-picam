# amflow-picam

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/amflow-picam-dark.svg">
    <img src="docs/assets/amflow-picam-light.svg" alt="AMFlow PiCam logo" width="420">
  </picture>
</p>

A small HTTP server for Raspberry Pi CSI cameras, built on Picamera2. It provides
JPEG snapshots, an MJPEG stream, camera metadata and focus controls. Its camera
URLs are compatible with camera-streamer clients such as OctoPrint and AMFlow.

## Requirements

- Raspberry Pi with a supported CSI camera and Raspberry Pi OS
- Python 3.9 or later, Picamera2 and libcamera
- A user account with access to the camera, typically through the `video` group

## Installation

Install Picamera2 from the operating system and create a virtual environment that
can access system packages. Then install the tagged release from GitHub.

```bash
sudo apt install python3-picamera2
python3 -m venv --system-site-packages ~/amflow/venvs/picam
~/amflow/venvs/picam/bin/pip install "amflow-picam @ git+https://github.com/Additive-Manufacturing-Flow/amflow-picam.git@v0.1.0"
```

## Run

```bash
~/amflow/venvs/picam/bin/amflow-picam --port 8080 --width 1920 --height 1080 --fps 10
```

On the Pi, open `http://localhost:8080/?action=stream` to view the stream or
`http://localhost:8080/?action=snapshot` to get a JPEG. Use the Pi's network
address in place of `localhost` when connecting from another device.

Run `amflow-picam --help` for all options. A saved focus lock is stored in
`~/.config/amflow/picam-controls.json` by default. Set `XDG_CONFIG_HOME` or use
`--controls` to change its location.

## Network and privacy

The server listens on all network interfaces. Its HTTP stream and metadata have
no authentication or encryption, so anyone who can reach the port can view the
camera. Use a trusted network, restrict access with a firewall and avoid exposing
the server to the internet. Focus control requests are accepted only from
localhost.

## HTTP API

Requests use the root path with an `action` query parameter.

| Method and action | Result |
| --- | --- |
| `GET ?action=snapshot` | Latest JPEG frame |
| `GET ?action=stream` | MJPEG stream |
| `GET ?action=metadata` | Camera metadata for the next frame |
| `GET ?action=controls` | Focus state, saved lock, lens limits and server version |
| `POST ?action=focus&mode=manual&lens=<dioptres>&persist=1` | Set and save a manual focus position |
| `POST ?action=focus&mode=continuous` | Enable continuous autofocus |
| `POST ?action=unlock` | Delete the saved focus lock and enable continuous autofocus |

The `persist=1` parameter is optional. When supplied, the manual focus position
is reapplied on startup. Focus controls require a camera with adjustable focus.

## Development

```bash
pip install -e ".[dev]"
python -m pytest
```

The tests use a fake camera and do not require Raspberry Pi hardware. See
[CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance.

## Origin and citation

The server was packaged from `picam_http.py` version 2026-09-24.2 in the AMFlow
camera calibration project, retaining its HTTP API. See [CITATION.cff](CITATION.cff)
for citation metadata and [LICENSE](LICENSE) for the Apache 2.0 license.
