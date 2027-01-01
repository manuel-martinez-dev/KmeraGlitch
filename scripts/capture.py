import hmac
import os
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from signal import pause

from picamera2 import Picamera2
from gpiozero import Button

import config

TOKEN = os.environ.get("KMERA_TOKEN", "").strip().lower()


class TriggerHandler(BaseHTTPRequestHandler):
    timeout = 10  # drop stalled clients
    server_version = "KmeraGlitch"  # hide Python version in headers
    sys_version = ""

    def do_POST(self):
        if self.path.rstrip("/") != "/capture":
            self._reply(404, "not found")
            return
        sent = self.headers.get("X-Kmera-Token", "").strip().lower()
        if not TOKEN or not hmac.compare_digest(sent.encode(), TOKEN.encode()):
            print(f"Trigger auth failed from {self.client_address[0]}")
            time.sleep(1)  # slow down guessing
            self._reply(401, "unauthorized")
            return
        result = self.server.capture()
        if result == "busy":
            self._reply(409, "busy")
        elif result:
            self._reply(200, result)
        else:
            self._reply(500, "capture failed")

    def do_GET(self):
        self._reply(405, "method not allowed")

    def _reply(self, code, msg):
        body = msg.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # own logging only


class TriggerServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # one line instead of a traceback (e.g. phone dropped the connection)
        print(f"Trigger connection error from {client_address[0]}: {sys.exc_info()[1]!r}")


def main():
    os.makedirs(config.SAVE_PATH, exist_ok=True)

    camera = Picamera2()
    camera_config = camera.create_still_configuration(
        main={"size": config.RESOLUTION}
    )
    camera.configure(camera_config)
    camera.start()

    _lock = threading.Lock()

    def capture_photo():
        if not _lock.acquire(blocking=False):
            print("Capture in progress, ignoring trigger.")
            return "busy"
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filename = f"photo_{timestamp}.png"
            filepath = os.path.join(config.SAVE_PATH, filename)
            camera.capture_file(filepath)
            print(f"Captured: {filepath}")
            return filename
        except Exception as e:
            print(f"Capture failed: {e}")
            return None
        finally:
            _lock.release()

    button = Button(config.GPIO_PIN, pull_up=True, bounce_time=0.1)
    button.when_pressed = capture_photo

    server = None
    if not TOKEN:
        print("KMERA_TOKEN not set, HTTP trigger disabled.")
    else:
        try:
            server = TriggerServer((config.HTTP_HOST, config.HTTP_PORT), TriggerHandler)
            server.capture = capture_photo
            threading.Thread(target=server.serve_forever, daemon=True).start()
            print(f"HTTP trigger listening on port {config.HTTP_PORT}")
        except OSError as e:
            print(f"HTTP trigger failed to start: {e}")  # button keeps working

    print(f"KmeraGlitch ready. Waiting for button press on GPIO {config.GPIO_PIN}...")

    try:
        pause()
    finally:
        if server:
            server.shutdown()
            server.server_close()
        camera.stop()
        camera.close()


if __name__ == "__main__":
    main()
