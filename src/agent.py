"""
RemoteRender agent -- runs on a render PC and renders the scenes it is asked to.

It is a small HTTP service:

    GET  /status   what this PC is doing now and how the last job ended
    POST /render   {"scene": path, "user": name, "size": bytes, "fingerprint": text}
    POST /cancel   stop the job that is running

One job at a time: while a render is running, /render answers 409 with the job
that holds the PC. The render itself is done by Render-Scene.ps1, which opens
its own minimized 3ds Max and presses Batch Render in Pulze Scene Manager.

Standard library only, so it runs on the Python that ships with 3ds Max:

    "C:\\Program Files\\Autodesk\\3ds Max 2024\\Python\\python.exe" agent.py

It has to run in the session of a logged-in user: 3ds Max needs a desktop.
"""

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "a0.005"
DEFAULT_PORT = 47800
FINGERPRINT_CHUNK = 1024 * 1024             # the first and the last megabyte of the file
SYNC_TIMEOUT = 60 * 60                      # seconds to wait for the scene to arrive
SYNC_POLL = 5
LOG_LINES = 40                              # of the render's log kept with a job
HERE = os.path.dirname(os.path.abspath(__file__))
RENDER_SCRIPT = os.path.join(HERE, "Render-Scene.ps1")
CREATE_NO_WINDOW = 0x08000000
SW_SHOWMINNOACTIVE = 7


def fingerprint(path):
    """A cheap identity of a file: its size, first and last megabyte. Enough
    to tell whether the copy on this PC is the one the artist has just saved,
    without reading a gigabyte."""
    size = os.path.getsize(path)
    digest = hashlib.sha1(str(size).encode("ascii"))
    with open(path, "rb") as handle:
        digest.update(handle.read(FINGERPRINT_CHUNK))
        if size > FINGERPRINT_CHUNK:
            handle.seek(max(FINGERPRINT_CHUNK, size - FINGERPRINT_CHUNK))
            digest.update(handle.read(FINGERPRINT_CHUNK))
    return digest.hexdigest()


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Agent(object):
    """The state of this render PC and the one job it may be running."""

    def __init__(self, name, max_version, token=""):
        self.name = name
        self.max_version = max_version
        self.token = token
        self.lock = threading.Lock()
        self.job = None                     # the job running now
        self.last = None                    # the job that ended last
        self.process = None                 # Render-Scene.ps1
        self.max_pid = None                 # the 3ds Max it started
        self.cancelled = False
        self._ids = 0

    # -- what the panel sees ------------------------------------------------
    def status(self):
        with self.lock:
            return {
                "agent": "RemoteRender", "version": VERSION, "name": self.name,
                "max": self.max_version,
                "state": self.job["state"] if self.job else "idle",
                "job": dict(self.job) if self.job else None,
                "last": dict(self.last) if self.last else None,
                "time": now(),
            }

    # -- starting and stopping ----------------------------------------------
    def start(self, scene, user, size=None, mark=None):
        """Take the job, or say who holds the PC. Returns (accepted, job)."""
        with self.lock:
            if self.job is not None:
                return False, dict(self.job)
            self._ids += 1
            self.job = {
                "id": self._ids, "scene": scene, "scene_name": os.path.basename(scene),
                "user": user or "", "state": "waiting", "queued_at": now(), "started_at": None,
                "done": 0, "total": 0, "camera": "",
                "message": "Waiting for the scene to arrive on this PC",
            }
            self.cancelled = False
            job = dict(self.job)
        threading.Thread(target=self._run, args=(scene, size, mark), daemon=True).start()
        return True, job

    def cancel(self):
        with self.lock:
            if self.job is None:
                return False
            self.cancelled = True
            process, max_pid = self.process, self.max_pid
        for pid in (max_pid, process.pid if process else None):
            if pid:
                subprocess.call(["taskkill", "/PID", str(pid), "/T", "/F"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
        return True

    def _update(self, **fields):
        with self.lock:
            if self.job is not None:
                self.job.update(fields)

    def _finish(self, status, message):
        with self.lock:
            job = self.job or {}
            job.update({"state": status, "status": status, "message": message,
                        "finished_at": now()})
            self.last = job
            self.job = None
            self.process = None
            self.max_pid = None
        print("{} job {}: {} -- {}".format(now(), job.get("id"), status, message), flush=True)

    # -- the job ------------------------------------------------------------
    def _wait_for_scene(self, scene, size, mark):
        """The scene comes over a file sync (Dropbox), so right after the
        artist saved it this PC may still hold the previous version."""
        if not mark:
            return os.path.isfile(scene), "the scene is not on this PC: {}".format(scene)
        deadline = time.time() + SYNC_TIMEOUT
        while time.time() < deadline:
            if self.cancelled:
                return False, "cancelled"
            try:
                if os.path.isfile(scene) and (size is None or os.path.getsize(scene) == size):
                    if fingerprint(scene) == mark:
                        return True, ""
            except OSError:
                pass                        # the file is being written right now
            time.sleep(SYNC_POLL)
        return False, "the saved scene did not arrive on this PC in {} minutes".format(
            SYNC_TIMEOUT // 60)

    def read_line(self, line):
        """Follow the render by what Render-Scene.ps1 prints. Returns the
        closing message when the line is the last one, else None."""
        found = re.search(r"3ds Max pid (\d+)", line)
        if found:
            with self.lock:
                self.max_pid = int(found.group(1))
        found = re.search(r"attention: (.*)", line)
        if found:                           # somebody has to look at this PC, see Render-Scene.ps1
            self._update(state="attention", message=found.group(1))
        found = re.search(r"switched on for render: (\d+)", line)
        if found:
            self._update(state="starting", total=int(found.group(1)),
                         message="Opening the scene in 3ds Max")
        if "Batch Render pressed" in line:
            self._update(state="rendering", message="Rendering")
        found = re.search(r"Rendering \[(.*?)\]\s*\[(\d+)\s*/\s*(\d+)\]", line)
        if found:
            self._update(state="rendering", camera=found.group(1), done=int(found.group(2)),
                         total=int(found.group(3)), message="Rendering")
        found = re.search(r"\d\d:\d\d:\d\d (DONE|ERROR): (.*)", line)
        return found.group(2) if found else None

    def _run(self, scene, size, mark):
        ok, problem = self._wait_for_scene(scene, size, mark)
        if not ok:
            self._finish("cancelled" if self.cancelled else "error", problem)
            return

        self._update(state="starting", started_at=now(), message="Opening the scene in 3ds Max")
        # The script runs the way it does when somebody starts it by hand: in a console
        # window of its own (minimized), nothing piped. Started without a console and with
        # its output piped to the agent, the render it launched was seen to abort in Corona
        # on a render PC where the same script run by hand rendered fine. So the agent
        # follows the run by reading a copy of the script's log instead.
        handle, log_copy = tempfile.mkstemp(prefix="remoterender_", suffix=".log")
        os.close(handle)
        command = ["powershell.exe", "-ExecutionPolicy", "Bypass",
                   "-File", RENDER_SCRIPT, "-ScenePath", scene, "-MaxVersion", self.max_version,
                   "-LogCopy", log_copy]
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = SW_SHOWMINNOACTIVE
        try:
            process = subprocess.Popen(command, creationflags=subprocess.CREATE_NEW_CONSOLE,
                                       startupinfo=startup)
        except OSError as error:
            self._finish("error", "could not start the render script: {}".format(error))
            return
        with self.lock:
            self.process = process

        final = ""
        pending = b""
        offset = 0
        while True:
            ended = process.poll() is not None          # asked before reading: no line is lost
            try:
                with open(log_copy, "rb") as log:       # not kept open between the readings
                    log.seek(offset)
                    fresh = log.read()
            except OSError:
                fresh = b""
            offset += len(fresh)
            *lines, pending = (pending + fresh).split(b"\n")
            for raw in lines:
                line = raw.decode("utf-8-sig", "replace").strip()
                if not line:
                    continue
                print("  " + line, flush=True)
                final = self.read_line(line) or final
                with self.lock:             # the last lines travel to the panel with the status
                    if self.job is not None:
                        self.job["log"] = (self.job.get("log", []) + [line])[-LOG_LINES:]
            if ended:
                break
            time.sleep(0.5)
        code = process.wait()
        try:
            os.remove(log_copy)
        except OSError:
            pass

        if self.cancelled:
            self._finish("cancelled", "cancelled")
        elif code == 0:
            with self.lock:
                if self.job is not None:
                    self.job["done"] = self.job["total"]
            self._finish("done", final or "rendered")
        else:
            self._finish("error", final or "the render script ended with code {}".format(code))


class Handler(BaseHTTPRequestHandler):
    agent = None
    server_version = "RemoteRender/" + VERSION

    def log_message(self, fmt, *args):      # the job lines are the log; requests are noise
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self):
        token = self.agent.token
        if token and self.headers.get("X-RemoteRender-Token", "") != token:
            self._send(401, {"error": "wrong or missing token"})
            return False
        return True

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self):
        if not self._allowed():
            return
        if self.path.split("?")[0] == "/status":
            self._send(200, self.agent.status())
        else:
            self._send(404, {"error": "unknown address"})

    def do_POST(self):
        if not self._allowed():
            return
        path = self.path.split("?")[0]
        data = self._body()
        if path == "/render":
            scene = data.get("scene")
            if not isinstance(scene, str) or not scene.lower().endswith(".max"):
                self._send(400, {"error": "scene must be the path of a .max file"})
                return
            size = data.get("size") if isinstance(data.get("size"), int) else None
            mark = data.get("fingerprint") if isinstance(data.get("fingerprint"), str) else None
            accepted, job = self.agent.start(scene, str(data.get("user") or ""), size, mark)
            self._send(202 if accepted else 409, {"accepted": accepted, "job": job})
        elif path == "/cancel":
            self._send(200, {"cancelled": self.agent.cancel()})
        else:
            self._send(404, {"error": "unknown address"})


def main():
    parser = argparse.ArgumentParser(description="RemoteRender agent for a render PC")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--bind", default="0.0.0.0", help="address to listen on")
    parser.add_argument("--name", default=socket.gethostname(), help="how this PC is shown in the panel")
    parser.add_argument("--max-version", default="2024")
    parser.add_argument("--token", default=os.environ.get("REMOTE_RENDER_TOKEN", ""),
                        help="shared secret the panel must send (optional)")
    parser.add_argument("--log", default="", help="write the log to this file instead of the console")
    args = parser.parse_args()

    if args.log:                            # started hidden at logon: there is no console to read
        sys.stdout = sys.stderr = open(args.log, "a", encoding="utf-8", buffering=1)

    Handler.agent = Agent(args.name, args.max_version, args.token)
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print("RemoteRender agent {} -- {} on {}:{}, 3ds Max {}".format(
        VERSION, args.name, args.bind, args.port, args.max_version), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
