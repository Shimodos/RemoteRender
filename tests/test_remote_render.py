"""Headless checks for remote_render.py and agent.py.

Run inside 3ds Max through tests/run_tests.ps1 (3dsmaxbatch). Starts two real
agents on local ports (their render step replaced by a stand-in, so no 3ds Max
is launched), opens the panel against them and writes a report to
%RR_OUT%\\report_<max year>.txt and pictures of the panel next to it.
"""
import importlib.util
import os
import sys
import threading
import time
import traceback

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets

from pymxs import runtime as rt

# The checks save a scene: never in a 3ds Max someone is working in.
if not rt.maxOps.isInNonInteractiveMode():
    raise RuntimeError("test_remote_render.py changes the scene: run it with "
                       "tests/run_tests.ps1, not in an open 3ds Max")

SRC = os.environ["RR_SRC"]
AGENT_SRC = os.path.join(os.path.dirname(SRC), "agent.py")
OUT = os.environ["RR_OUT"]
YEAR = int(list(rt.maxVersion())[7])
REPORT = os.path.join(OUT, "report_{}.txt".format(YEAR))
FREE_PORT, BUSY_PORT, DEAD_PORT = 47811, 47812, 47813

failed = []
report = open(REPORT, "w", encoding="utf-8")


def log(*args):
    # Flushed line by line: if Max itself dies, the report shows how far we got.
    report.write(" ".join(str(a) for a in args) + "\n")
    report.flush()
    os.fsync(report.fileno())


def check(name, condition, detail=""):
    if condition:
        log("ok    ", name)
    else:
        failed.append(name)
        log("FAIL  ", name, detail)


def pump(ms=0):
    """Let Qt timers and queued events run."""
    app = QtWidgets.QApplication.instance()
    end = time.time() + ms / 1000.0
    app.processEvents()
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_for(condition, ms=4000):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        pump(50)
        if condition():
            return True
    return False


def shot(panel, name):
    pump(150)
    pixmap = QtGui.QPixmap(panel.size())
    panel.render(pixmap, QtCore.QPoint(0, 0))
    pixmap.save(os.path.join(OUT, "{}_{}.png".format(name, YEAR)))


def load_agent():
    spec = importlib.util.spec_from_file_location("rr_agent", AGENT_SRC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def serve(agent_mod, agent, port):
    handler = type("Handler{}".format(port), (agent_mod.Handler,), {"agent": agent})
    server = agent_mod.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def stand_in_run(agent):
    """Instead of launching 3ds Max: hold the job until it is cancelled."""
    def run(scene, size, mark):
        while not agent.cancelled:
            time.sleep(0.05)
        agent._finish("cancelled", "cancelled")
    return run


def pure_checks(mod, agent_mod):
    nodes = mod.parse_nodes("Render-01 = 100.64.0.1\n# note\n\nRender-02=10.0.0.2:5000\n10.0.0.3\n"
                            "Twin = 100.64.0.1")
    check("nodes: names, addresses, comments, a bare address, no duplicates",
          nodes == [("Render-01", "100.64.0.1"), ("Render-02", "10.0.0.2:5000"),
                    ("10.0.0.3", "10.0.0.3")], nodes)
    check("nodes: the text form reads back the same",
          mod.parse_nodes(mod.format_nodes(nodes)) == nodes)
    check("nodes: the default port is added, a given one is kept",
          mod.node_url("100.64.0.1", "/status") == "http://100.64.0.1:47800/status"
          and mod.node_url("10.0.0.2:5000", "/render") == "http://10.0.0.2:5000/render")

    path = os.path.join(OUT, "fingerprint.bin")
    with open(path, "wb") as handle:
        handle.write(os.urandom(3 * 1024 * 1024 + 17))
    check("fingerprint: the panel and the agent agree",
          mod.fingerprint(path) == agent_mod.fingerprint(path))
    first = mod.fingerprint(path)
    with open(path, "r+b") as handle:
        handle.seek(-5, os.SEEK_END)
        handle.write(b"12345")
    check("fingerprint: a change at the end of the file shows", mod.fingerprint(path) != first)
    os.remove(path)

    check("describe: no answer is offline", mod.describe(None)[0] == "offline")
    check("describe: idle is free", mod.describe({"job": None, "last": None})[:2] == ("free", "Free"))
    kind, headline, detail, share = mod.describe(
        {"job": {"state": "rendering", "done": 3, "total": 10, "scene_name": "a.max", "user": "kate"}})
    check("describe: a render shows its count, scene, user and share",
          (kind, headline, detail) == ("busy", "Rendering 3 / 10", "a.max · kate")
          and abs(share - 0.3) < 1e-9, (kind, headline, detail, share))
    check("describe: waiting for the file is busy without a share",
          mod.describe({"job": {"state": "waiting", "scene_name": "a.max"}})
          == ("busy", "Waiting for the scene", "a.max", None))
    kind, headline, detail, share = mod.describe(
        {"job": {"state": "attention", "scene_name": "a.max", "user": "kate", "message": "x"}})
    check("describe: a render waiting for somebody at the server says so",
          kind == "busy" and headline == "Needs you on the server" and "log in" in detail
          and detail.endswith("a.max · kate") and share is None, (kind, headline, detail))

    agent = agent_mod.Agent("x", "2024")
    agent.job = {"state": "starting", "done": 0, "total": 0}
    agent.read_line("17:38:40 3ds Max pid 4242")
    agent.read_line("17:39:30 attention: Scene Manager is not showing the setups, it may be asking "
                    "to log in. Window text: Sign in")
    check("agent: a window that asks to log in turns the job to 'attention'",
          agent.max_pid == 4242 and agent.job["state"] == "attention"
          and "Sign in" in agent.job["message"], agent.job)
    agent.read_line("17:42:01 setups in the scene: 10, switched on for render: 2")
    check("agent: once the setups show the job goes on", agent.job["state"] == "starting"
          and agent.job["total"] == 2, agent.job)
    agent.read_line("17:42:02 Batch Render pressed")
    agent.read_line("17:44:10 progress: Batch Render Current Task: Rendering [Cam_A][1 / 2] Cancel")
    check("agent: progress lines give the camera and the count",
          (agent.job["state"], agent.job["camera"], agent.job["done"], agent.job["total"])
          == ("rendering", "Cam_A", 1, 2), agent.job)
    check("agent: the closing line is the message of the job",
          agent.read_line("17:46:00 DONE: rendered 2 setup(s)") == "rendered 2 setup(s)"
          and agent.read_line("17:46:00 ERROR: no setup is switched on") == "no setup is switched on"
          and agent.read_line("17:44:10 progress: nothing") is None)

    check("log: the lines of the job running, else of the last one, none when offline",
          mod.log_text({"job": {"log": ["a", "b"]}, "last": {"log": ["old"]}}) == "a\nb"
          and mod.log_text({"job": None, "last": {"log": ["old"]}}) == "old"
          and mod.log_text(None) == "" and mod.log_text({"job": None, "last": None}) == "")

    check("describe: the last job that failed shows why",
          "no setup" in mod.describe({"job": None, "last": {
              "status": "error", "scene_name": "a.max", "message": "no setup is switched on"}})[2])


def agent_checks(mod, agent_mod, free_agent):
    url = "http://127.0.0.1:{}".format(FREE_PORT)
    code, answer = mod.http_json(url + "/status")
    check("agent: status answers and names itself",
          code == 200 and answer["agent"] == "RemoteRender" and answer["state"] == "idle"
          and answer["name"] == "Render-01", answer)
    code, answer = mod.http_json(url + "/render", {"scene": "C:\\x\\notes.txt"})
    check("agent: only a .max file is taken", code == 400, (code, answer))
    code, answer = mod.http_json(url + "/nothing")
    check("agent: an unknown address is 404", code == 404, code)
    check("agent: cancel with no job says so",
          mod.http_json(url + "/cancel", {})[1] == {"cancelled": False})
    check("agent: still idle after the refused requests", free_agent.job is None)


def panel_checks(mod, agent_mod, free_agent, busy_agent):
    mod.save_nodes([("Render-01", "127.0.0.1:{}".format(FREE_PORT)),
                    ("Render-02", "127.0.0.1:{}".format(BUSY_PORT)),
                    ("Render-03", "127.0.0.1:{}".format(DEAD_PORT))])
    mod.save_text("language", "en")
    mod.save_text("theme", "dark")
    mod.main()
    panel = mod.panel
    check("panel: opens with a row per render PC", panel is not None and len(panel.rows) == 3)
    panel.resize(300, 430)
    pump(200)
    bar = panel.titleBarWidget().height()
    body = panel._root.geometry()
    check("panel: the body fits under the title bar at the default size",
          body.top() >= bar and body.bottom() < panel.height(),
          (body, panel.size(), panel._root.minimumSizeHint()))
    free = "127.0.0.1:{}".format(FREE_PORT)
    busy = "127.0.0.1:{}".format(BUSY_PORT)
    dead = "127.0.0.1:{}".format(DEAD_PORT)

    check("panel: the PCs answer within a few seconds",
          wait_for(lambda: panel.rows[free].kind == "free" and panel.rows[busy].kind == "busy"),
          [(a, r.kind) for a, r in panel.rows.items()])
    check("panel: a PC that does not answer is offline", panel.rows[dead].kind == "offline")
    check("panel: a busy PC shows the count, the scene and who started it",
          panel.rows[busy].state_label.text() == "Rendering 3 / 10"
          and panel.rows[busy].detail_label.text() == "kitchen_v012.max · kate"
          and panel.rows[busy].bar.value() == 300,
          (panel.rows[busy].state_label.text(), panel.rows[busy].detail_label.text()))
    check("panel: nothing picked, nothing to press",
          not panel.render_button.isEnabled() and panel.stop_button.isHidden()
          and panel.render_button.text() == "Choose a render PC")

    plain = [b for b in panel.findChildren(QtWidgets.QPushButton) if type(b).__name__ != "Button"]
    check("panel: every button takes a click anywhere on it", not plain,
          [b.text() or b.objectName() for b in plain])

    panel.select(busy)
    check("panel: a busy PC cannot be rendered on, but can be stopped",
          not panel.render_button.isEnabled() and not panel.stop_button.isHidden()
          and panel.render_button.text() == "Render-02 is busy")
    panel.select(dead)
    check("panel: an offline PC cannot be rendered on",
          not panel.render_button.isEnabled() and panel.stop_button.isHidden()
          and panel.render_button.text() == "Render-03 is offline")
    panel.select(free)
    check("panel: a free PC can be rendered on",
          panel.render_button.isEnabled() and panel.render_button.text() == "Render on Render-01"
          and mod.load_text("selected") == free)

    # An unsaved scene is not sent.
    rt.resetMaxFile(rt.name("noPrompt"))
    panel.poll()
    panel.render_selected()
    check("panel: a scene with no file is not sent",
          panel.status_label.text() == "Save the scene to a file first." and free_agent.job is None,
          panel.status_label.text())
    shot(panel, "panel_dark")

    # A saved scene is sent with its size and fingerprint.
    scene = os.path.join(OUT, "rr_test_scene.max")
    rt.saveMaxFile(scene, quiet=True)
    panel.poll()
    check("panel: the scene card names the file",
          panel.scene_label.text() == "rr_test_scene.max", panel.scene_label.text())
    panel.render_selected()
    job = free_agent.job or {}
    check("panel: the scene is sent to the PC picked",
          panel.status_label.text() == "Sent to Render-01"
          and os.path.normcase(job.get("scene", "")) == os.path.normcase(scene)
          and job.get("user") == mod.who_am_i(), (panel.status_label.text(), job))
    check("panel: that PC turns busy",
          wait_for(lambda: panel.rows[free].kind == "busy")
          and not panel.render_button.isEnabled() and not panel.stop_button.isHidden())
    code, answer = mod.http_json("http://{}/render".format(free), {"scene": scene, "user": "other"})
    check("agent: a second job is refused while the first runs, naming who holds the PC",
          code == 409 and answer["job"]["user"] == mod.who_am_i(), (code, answer))

    # A render of mine that waits for a login on the server is announced, once.
    me = mod.who_am_i()
    mine = {"job": {"state": "attention", "user": me, "scene_name": "a.max"}}
    check("needs_me: only my own render that waits for somebody",
          mod.needs_me(mine, me)
          and not mod.needs_me({"job": {"state": "attention", "user": "kate"}}, me)
          and not mod.needs_me({"job": {"state": "rendering", "user": me}}, me)
          and not mod.needs_me({"job": None}, me) and not mod.needs_me(None, me))
    panel._alert(free, "Render-01", {"job": {"state": "attention", "user": "kate"}})
    check("panel: somebody else's login request is not announced to me", panel.notified == [])
    panel._alert(free, "Render-01", mine)
    panel._alert(free, "Render-01", mine)
    check("panel: my render waiting for a login is announced once, naming the PC",
          len(panel.notified) == 1 and "Render-01" in panel.notified[0][1]
          and "Sign in" in panel.notified[0][1], panel.notified)
    panel._alert(free, "Render-01", {"job": {"state": "rendering", "user": me}})
    panel._alert(free, "Render-01", mine)
    check("panel: it is announced again when it comes back after the render went on",
          len(panel.notified) == 2, panel.notified)

    # A changed scene is saved first, when the user agrees.
    rt.Box()
    rt.setSaveRequired(True)
    asked = []
    panel._ask = lambda text, yes: asked.append(text) or False
    panel.select(busy)
    panel.stop_selected()
    check("panel: stopping a render asks first, naming the scene and its owner",
          asked and "kitchen_v012.max" in asked[-1] and "kate" in asked[-1] and busy_agent.job, asked)
    panel._ask = lambda text, yes: True
    panel.select(free)
    panel.stop_selected()
    check("panel: a stopped PC is free again and says how the last job ended",
          wait_for(lambda: panel.rows[free].kind == "free")
          and panel.rows[free].detail_label.text() == "last: rr_test_scene.max — stopped",
          panel.rows[free].detail_label.text())
    check("panel: the scene shows it has unsaved changes",
          mod.scene_dirty() and panel.scene_note.objectName() in ("warn", "caption"))
    panel.poll()
    panel.render_selected()
    check("panel: unsaved changes are saved before the scene is sent",
          not mod.scene_dirty() and free_agent.job is not None
          and free_agent.job.get("fingerprint", None) is None)
    free_agent.cancel()
    wait_for(lambda: free_agent.job is None)

    # The other theme and languages.
    panel.select(busy)
    panel.toggle_theme()
    check("panel: the theme button switches to light",
          mod.T["window"] == mod.LIGHT["window"] and mod.load_text("theme") == "light")
    shot(panel, "panel_light")
    for code in ("ru", "uk"):
        mod.save_text("language", code)
        mod.save_text("theme", "dark")
        mod.main()
        panel = mod.panel
        panel.resize(300, 430)
        wait_for(lambda: panel.rows[busy].kind == "busy")
        panel.select(free)
        check("panel: {} texts are in place".format(code),
              panel.render_button.text() == mod.TR[code]["Render on {}"].format("Render-01")
              and panel.rows[busy].state_label.text() == mod.TR[code]["Rendering {} / {}"].format(3, 10),
              panel.render_button.text())
        shot(panel, "panel_{}".format(code))

    missing = sorted(set(mod.TR["ru"]) ^ set(mod.TR["uk"]))
    check("translations: Russian and Ukrainian cover the same texts", not missing, missing)
    source = open(SRC, encoding="utf-8").read()
    unused = [text for text in mod.TR["ru"] if 'tr("{}")'.format(text) not in source
              and 'tr("{}"'.format(text) not in source.replace("\n            ", " ")]
    check("translations: every text is used by the panel", not unused, unused)
    panel.close()
    os.remove(scene)


def shared_checks(mod):
    """The list of render PCs kept in one file for everybody."""
    path = os.path.join(OUT, "shared_nodes.txt")
    a, b, c = ("127.0.0.1:{}".format(p) for p in (FREE_PORT, DEAD_PORT, BUSY_PORT))
    with open(path, "w", encoding="utf-8-sig") as handle:       # with a BOM, as PowerShell writes it
        handle.write("# the render PCs\nA = {}\nB = {}\n".format(a, b))
    mod.save_text("language", "en")
    mod.save_text("shared_list", path)
    mod.save_nodes([("Old", "10.0.0.9")])
    mod.main()
    panel = mod.panel
    check("shared list: the panel shows the PCs of the file, not its own old list",
          list(panel.rows) == [a, b] and panel.rows[a].name == "A", list(panel.rows))
    check("shared list: a copy is kept on this PC", mod.load_nodes() == [("A", a), ("B", b)])

    with open(path, "a", encoding="utf-8") as handle:
        handle.write("C = {}\n".format(c))
    os.utime(path, (time.time() + 5, time.time() + 5))
    panel.poll()
    check("shared list: a PC somebody else added shows up at the next refresh",
          list(panel.rows) == [a, b, c], list(panel.rows))

    panel.apply_nodes([("Solo", a)], path)
    check("shared list: an edit in the panel is written to the file",
          mod.read_shared(path) == [("Solo", a)] and list(panel.rows) == [a]
          and open(path, encoding="utf-8").read().startswith("#"), open(path, encoding="utf-8").read())

    dialog = mod.NodesDialog([("Mine", "1.1.1.1")], "", panel)
    dialog.path_edit.setText(path)
    dialog._path_changed()
    check("shared list: naming an existing file shows its PCs instead of overwriting it",
          dialog.nodes() == [("Solo", a)] and dialog.shared_path() == path, dialog.nodes())
    dialog.deleteLater()

    os.remove(path)
    mod.main()
    panel = mod.panel
    check("shared list: when the file cannot be reached the copy is shown and the panel says so",
          list(panel.rows) == [a] and panel.status_label.text().startswith(
              "The shared list could not be read"), (list(panel.rows), panel.status_label.text()))

    panel.apply_nodes([("Solo", a)], "")
    check("shared list: without a file the panel is back to its own list",
          mod.load_text("shared_list") == "" and list(panel.rows) == [a]
          and panel.status_label.text() == "")
    panel.close()


try:
    QtCore.QSettings("AD Tools", os.environ["REMOTE_RENDER_SETTINGS"]).clear()
    rt.python.ExecuteFile(SRC)
    mod = sys.modules["adtools_remote_render"]
    if mod.panel is not None:
        mod.panel.close()
    agent_mod = load_agent()

    free_agent = agent_mod.Agent("Render-01", "2024")
    free_agent._run = stand_in_run(free_agent)
    busy_agent = agent_mod.Agent("Render-02", "2024")
    busy_agent.job = {"id": 1, "scene": "D:\\Projects\\kitchen_v012.max",
                      "scene_name": "kitchen_v012.max", "user": "kate", "state": "rendering",
                      "done": 3, "total": 10, "camera": "Cam_03", "message": "Rendering"}
    servers = [serve(agent_mod, free_agent, FREE_PORT), serve(agent_mod, busy_agent, BUSY_PORT)]

    mod.LANG = "en"                         # the checks compare English texts
    pure_checks(mod, agent_mod)
    agent_checks(mod, agent_mod, free_agent)
    panel_checks(mod, agent_mod, free_agent, busy_agent)
    shared_checks(mod)
    for server in servers:
        server.shutdown()
except Exception:
    failed.append("exception")
    log("EXCEPTION\n" + traceback.format_exc())

log("RESULT: {}".format("PASSED" if not failed else "FAILED ({})".format(len(failed))))
report.close()
