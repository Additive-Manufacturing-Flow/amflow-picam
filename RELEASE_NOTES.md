# amflow-picam v0.1.0

Initial public release of the Raspberry Pi CSI camera HTTP server. Provides JPEG snapshots, MJPEG streaming, camera metadata and local focus controls. Requires Raspberry Pi OS with Picamera2 and libcamera.

The camera stream has no authentication or encryption. Restrict access to trusted networks. Automated tests use a fake camera.
