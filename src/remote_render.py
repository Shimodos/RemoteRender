"""
Remote Render for 3ds Max  (a0.006)

Floating Qt panel that sends the scene you have open to a render PC:
  - a list of the render PCs with what each is doing right now
    (free / rendering 3 of 10 for whom / offline), refreshed every few seconds
  - pick a free PC, press Render: the scene is saved, the PC waits until the
    saved file has arrived there (Dropbox), opens it in its own 3ds Max and
    presses Batch Render in Pulze Scene Manager
  - which setups are rendered is decided in the scene: the ones whose render
    switch (the teapot) is on in Scene Manager
  - follows the 3ds Max UI theme (dark / light)
  - interface in English, Ukrainian or Russian (button in the title bar)

Each render PC runs agent.py from this folder. Works with PySide2
(3ds Max 2021 - 2024) and PySide6 (3ds Max 2025+).
"""

# python.ExecuteFile runs every script in the one shared __main__ namespace.
# Another AD Tools panel started later would replace this panel's functions
# under it. So when run that way this file loads itself again as a module of
# its own and hands __main__ back as it found it -- see the end of the file
# (same as Composer, Backdrop and Layer Manager).
_SHARED = dict(globals()) if __name__ == "__main__" else None
MODULE_NAME = "adtools_remote_render"

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

try:                                     # 3ds Max 2025+
    from PySide6 import QtCore, QtGui, QtWidgets, QtSvg
except ImportError:                         # 3ds Max 2021 - 2024
    from PySide2 import QtCore, QtGui, QtWidgets, QtSvg

import qtmax
from pymxs import runtime as rt

VERSION = "a0.006"
OBJECT_NAME = "ADToolsRemoteRender"
DEFAULT_PORT = 47800
POLL_MS = 3000                              # how often the render PCs are asked
HTTP_TIMEOUT = 3                            # seconds; a PC that is silent longer reads as offline
ALERT_REPEAT = 300                          # seconds between reminders that a server waits for a login
FINGERPRINT_CHUNK = 1024 * 1024
Qt = QtCore.Qt

# ---------------------------------------------------------------------------
# Interface language
# ---------------------------------------------------------------------------
UI_LANGUAGES = (("en", "English"), ("uk", "Українська"), ("ru", "Русский"))
LANG = "en"

TR = {
    "uk": {
        "Scene": "Сцена",
        "The scene is not saved to a file yet": "Сцену ще не збережено у файл",
        "Unsaved changes: the scene is saved before it is sent":
            "Є незбережені зміни: перед відправкою сцену буде збережено",
        "Saved": "Збережено",
        "Render PCs": "Рендер-комп'ютери",
        "No render PCs yet. Add them with the button above.":
            "Комп'ютерів ще немає. Додайте їх кнопкою вище.",
        "Edit the list of render PCs": "Змінити список комп'ютерів",
        "Offline": "Не на зв'язку",
        "Free": "Вільний",
        "Waiting for the scene": "Чекає на сцену",
        "Needs you on the server": "Потрібна увага на сервері",
        "Scene Manager is not showing the setups: it may be asking to log in.":
            "Scene Manager не показує сетапи: можливо, просить увійти в обліковий запис.",
        "Remote Render: needs you on the server": "Remote Render: потрібна увага на сервері",
        "{}: Scene Manager asks to log in. Sign in on the server, the render goes on.":
            "{}: Scene Manager просить увійти. Зайдіть на сервер і пройдіть авторизацію, "
            "рендер продовжиться сам.",
        "Opening the scene": "Відкриває сцену",
        "Rendering {} / {}": "Рендер {} / {}",
        "Rendering": "Рендер",
        "last: {} — done": "останнє: {} — готово",
        "last: {} — stopped": "останнє: {} — зупинено",
        "last: {} — error: {}": "останнє: {} — помилка: {}",
        "Choose a render PC": "Оберіть комп'ютер",
        "Render on {}": "Рендерити на {}",
        "{} is offline": "{} не на зв'язку",
        "{} is busy": "{} зайнятий",
        "Stop the render on {}": "Зупинити рендер на {}",
        "Save the scene to a file first.": "Спочатку збережіть сцену у файл.",
        "The scene has unsaved changes. Save it and send to {}?":
            "У сцені є незбережені зміни. Зберегти та відправити на {}?",
        "Save and render": "Зберегти й рендерити",
        "Cancel": "Скасувати",
        "The scene could not be saved.": "Не вдалося зберегти сцену.",
        "Sent to {}": "Відправлено на {}",
        "{} is already rendering for {}": "{} вже рендерить для {}",
        "{} did not answer: {}": "{} не відповів: {}",
        "Stop the render of {} started by {}?": "Зупинити рендер {}, який запустив {}?",
        "Stop": "Зупинити",
        "Stopped on {}": "Зупинено на {}",
        "One PC per line:  name = address": "По одному на рядок:  назва = адреса",
        "Shared list: a file in a synced folder, the same for everyone (optional)":
            "Спільний список: файл у синхронізованій папці, один для всіх (необов'язково)",
        "Browse": "Огляд",
        "The shared list could not be read: {}": "Не вдалося прочитати спільний список: {}",
        "The shared list could not be saved: {}": "Не вдалося зберегти спільний список: {}",
        "Save": "Зберегти",
        "Interface language": "Мова інтерфейсу",
        "Switch to the light theme": "Світла тема",
        "Switch to the dark theme": "Темна тема",
        "Expand panel": "Розгорнути панель",
        "Collapse panel": "Згорнути панель",
        "Close": "Закрити",
        "Setups to render are chosen in Scene Manager (the teapot).":
            "Що рендерити, обирається в Scene Manager (чайник).",
    },
    "ru": {
        "Scene": "Сцена",
        "The scene is not saved to a file yet": "Сцена ещё не сохранена в файл",
        "Unsaved changes: the scene is saved before it is sent":
            "Есть несохранённые изменения: перед отправкой сцена будет сохранена",
        "Saved": "Сохранена",
        "Render PCs": "Рендер-компьютеры",
        "No render PCs yet. Add them with the button above.":
            "Компьютеров пока нет. Добавьте их кнопкой выше.",
        "Edit the list of render PCs": "Изменить список компьютеров",
        "Offline": "Не на связи",
        "Free": "Свободен",
        "Waiting for the scene": "Ждёт сцену",
        "Needs you on the server": "Нужно внимание на сервере",
        "Scene Manager is not showing the setups: it may be asking to log in.":
            "Scene Manager не показывает сетапы: возможно, просит войти в учётную запись.",
        "Remote Render: needs you on the server": "Remote Render: нужно внимание на сервере",
        "{}: Scene Manager asks to log in. Sign in on the server, the render goes on.":
            "{}: Scene Manager просит войти. Зайдите на сервер и пройдите авторизацию, "
            "рендер продолжится сам.",
        "Opening the scene": "Открывает сцену",
        "Rendering {} / {}": "Рендер {} / {}",
        "Rendering": "Рендер",
        "last: {} — done": "последнее: {} — готово",
        "last: {} — stopped": "последнее: {} — остановлено",
        "last: {} — error: {}": "последнее: {} — ошибка: {}",
        "Choose a render PC": "Выберите компьютер",
        "Render on {}": "Рендерить на {}",
        "{} is offline": "{} не на связи",
        "{} is busy": "{} занят",
        "Stop the render on {}": "Остановить рендер на {}",
        "Save the scene to a file first.": "Сначала сохраните сцену в файл.",
        "The scene has unsaved changes. Save it and send to {}?":
            "В сцене есть несохранённые изменения. Сохранить и отправить на {}?",
        "Save and render": "Сохранить и рендерить",
        "Cancel": "Отмена",
        "The scene could not be saved.": "Не удалось сохранить сцену.",
        "Sent to {}": "Отправлено на {}",
        "{} is already rendering for {}": "{} уже рендерит для {}",
        "{} did not answer: {}": "{} не ответил: {}",
        "Stop the render of {} started by {}?": "Остановить рендер {}, который запустил {}?",
        "Stop": "Остановить",
        "Stopped on {}": "Остановлено на {}",
        "One PC per line:  name = address": "По одному на строку:  имя = адрес",
        "Shared list: a file in a synced folder, the same for everyone (optional)":
            "Общий список: файл в синхронизируемой папке, один для всех (необязательно)",
        "Browse": "Обзор",
        "The shared list could not be read: {}": "Не удалось прочитать общий список: {}",
        "The shared list could not be saved: {}": "Не удалось сохранить общий список: {}",
        "Save": "Сохранить",
        "Interface language": "Язык интерфейса",
        "Switch to the light theme": "Светлая тема",
        "Switch to the dark theme": "Тёмная тема",
        "Expand panel": "Развернуть панель",
        "Collapse panel": "Свернуть панель",
        "Close": "Закрыть",
        "Setups to render are chosen in Scene Manager (the teapot).":
            "Что рендерить, выбирается в Scene Manager (чайник).",
    },
}


def tr(text):
    return TR.get(LANG, {}).get(text, text)


# ---------------------------------------------------------------------------
# Render PCs: the list, asking them, reading their answer
# ---------------------------------------------------------------------------
def fingerprint(path):
    """A cheap identity of a file: its size, first and last megabyte (the
    agent computes the same to tell when the saved scene has arrived)."""
    size = os.path.getsize(path)
    digest = hashlib.sha1(str(size).encode("ascii"))
    with open(path, "rb") as handle:
        digest.update(handle.read(FINGERPRINT_CHUNK))
        if size > FINGERPRINT_CHUNK:
            handle.seek(max(FINGERPRINT_CHUNK, size - FINGERPRINT_CHUNK))
            digest.update(handle.read(FINGERPRINT_CHUNK))
    return digest.hexdigest()


def parse_nodes(text):
    """'name = address' lines -> [(name, address)]. A line without a name
    is shown by its address; blank lines and # comments are skipped."""
    nodes = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, address = line.partition("=")
        if not sep:
            name, address = line, line
        name, address = name.strip(), address.strip()
        if address and all(address != a for _n, a in nodes):
            nodes.append((name or address, address))
    return nodes


def format_nodes(nodes):
    return "\n".join("{} = {}".format(name, address) for name, address in nodes)


SHARED_HEADER = "# Remote Render: the render PCs, one per line:  name = address\n"


def read_shared(path):
    """The list of render PCs everybody shares: a text file in a synced
    folder, in the same 'name = address' form."""
    with open(path, encoding="utf-8-sig") as handle:
        return parse_nodes(handle.read())


def write_shared(path, nodes):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(SHARED_HEADER + format_nodes(nodes) + "\n")


def node_url(address, path):
    host = address.split("//")[-1].strip("/")
    if ":" not in host:
        host = "{}:{}".format(host, DEFAULT_PORT)
    return "http://{}{}".format(host, path)


def http_json(url, data=None, token="", timeout=HTTP_TIMEOUT):
    """GET, or POST when data is given. Returns (http code, answer)."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-RemoteRender-Token"] = token
    body = json.dumps(data).encode("utf-8") if data is not None else None
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.getcode(), json.loads(answer.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read().decode("utf-8"))
        except ValueError:
            return error.code, {}


def describe(status):
    """What a row shows for the answer of a render PC (None: no answer).
    Returns (kind, headline, detail, share done or None); kind is one of
    'offline', 'free', 'busy'."""
    if not isinstance(status, dict):
        return "offline", tr("Offline"), "", None
    job = status.get("job")
    if not job:
        last = status.get("last") or {}
        detail = ""
        if last:
            name, how = last.get("scene_name", ""), last.get("status")
            if how == "done":
                detail = tr("last: {} — done").format(name)
            elif how == "cancelled":
                detail = tr("last: {} — stopped").format(name)
            else:
                detail = tr("last: {} — error: {}").format(name, last.get("message", ""))
        return "free", tr("Free"), detail, None
    state = job.get("state")
    detail = " · ".join(part for part in (job.get("scene_name", ""), job.get("user", "")) if part)
    total, done = int(job.get("total") or 0), int(job.get("done") or 0)
    if state == "attention":            # the render stands until somebody looks at that PC
        return ("busy", tr("Needs you on the server"),
                tr("Scene Manager is not showing the setups: it may be asking to log in.")
                + ("\n" + detail if detail else ""), None)
    if state == "waiting":
        return "busy", tr("Waiting for the scene"), detail, None
    if state == "starting":
        return "busy", tr("Opening the scene"), detail, None
    if total:
        return "busy", tr("Rendering {} / {}").format(done, total), detail, float(done) / total
    return "busy", tr("Rendering"), detail, None


def log_text(status):
    """The last lines of the render's log a render PC sent with its status:
    of the job running, else of the one that ended last."""
    if not isinstance(status, dict):
        return ""
    job = status.get("job") or status.get("last") or {}
    lines = job.get("log") or []
    return "\n".join(str(line) for line in lines[-20:])


def who_am_i():
    return os.environ.get("USERNAME") or os.environ.get("COMPUTERNAME") or "?"


def needs_me(status, me):
    """True while a render this user started stands on a render PC until
    somebody looks at it (Scene Manager there asks to log in)."""
    job = status.get("job") if isinstance(status, dict) else None
    return bool(job) and job.get("state") == "attention" and job.get("user") == me


# ---------------------------------------------------------------------------
# Themes (shared look of the AD Tools panels, see Composer and Layer Manager)
# ---------------------------------------------------------------------------
DARK = {
    "window": "#1f2125", "titlebar": "#17181b", "surface": "#262930",
    "hover": "#2f333b", "border": "#363a42", "text": "#e7e9ec",
    "text_dim": "#a3a9b3", "text_faint": "#6c727d", "icon_off": "#4d535d",
    "accent": "#2cc6ea", "accent_hover": "#55d4f2", "accent_pressed": "#1fa7c8",
    "accent_text": "#04222b", "select": "#1d4250", "pill": "#343841",
    "button": "#2d3138", "button_hover": "#383d46",
    "warn": "#f5a524", "danger": "#e5484d", "scroll": "#444a54", "ok": "#3ecf8e",
}
LIGHT = {
    "window": "#f3f4f6", "titlebar": "#e6e8eb", "surface": "#ffffff",
    "hover": "#eef1f4", "border": "#d8dbe0", "text": "#1d2126",
    "text_dim": "#555c68", "text_faint": "#959ca7", "icon_off": "#c2c7ce",
    "accent": "#0aa3c6", "accent_hover": "#0cb3d9", "accent_pressed": "#0889a6",
    "accent_text": "#ffffff", "select": "#d3f1f8", "pill": "#eaecef",
    "button": "#ffffff", "button_hover": "#eef1f4",
    "warn": "#b86e00", "danger": "#d13438", "scroll": "#c5cad1", "ok": "#1f9d63",
}
T = dict(DARK)                              # active theme, see apply_theme()


def max_is_dark():
    """True when the 3ds Max UI uses a dark colour scheme."""
    try:
        c = rt.colorMan.getColor(rt.name("background"))
        return (c.x + c.y + c.z) / 3.0 < 0.5
    except Exception:
        return True


def themed(css):
    """Replace @token@ placeholders with colours of the active theme."""
    for key, value in T.items():
        css = css.replace("@" + key + "@", value)
    return css


STYLESHEET = """
QWidget#root, QDialog#root { background-color: @window@; }
QScrollArea#scroll { background-color: @window@; border: none; }
QWidget#list { background-color: @window@; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @scroll@; border-radius: 3px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: @text_faint@; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QLabel { color: @text@; font: 12px "Segoe UI"; background: transparent; }
QLabel#status { color: @text_faint@; font: 11px "Segoe UI"; }
QLabel#caption { color: @text_faint@; font: 11px "Segoe UI"; }
QLabel#heading { color: @text@; font: 600 12px "Segoe UI"; }
QLabel#name { color: @text@; font: 600 12px "Segoe UI"; }
QLabel#state { color: @text_dim@; font: 11px "Segoe UI"; }
QLabel#warn { color: @warn@; font: 11px "Segoe UI"; }
QFrame#card {
    background-color: @surface@; border: 1px solid @border@; border-radius: 8px;
}
QFrame#node {
    background-color: @surface@; border: 1px solid @border@; border-radius: 8px;
}
QFrame#node:hover { border: 1px solid @text_faint@; }
QFrame#node[selected="true"] { background-color: @select@; border: 1px solid @accent@; }
QPushButton {
    background-color: @button@; color: @text@;
    border: 1px solid @border@; border-radius: 7px;
    padding: 6px 12px; font: 12px "Segoe UI";
}
QPushButton:hover { background-color: @button_hover@; border: 1px solid @text_faint@; }
QPushButton:pressed { background-color: @hover@; }
QPushButton:disabled { color: @text_faint@; }
QPushButton#primary {
    background-color: @accent@; color: @accent_text@; border: 1px solid @accent@;
    font: 600 12px "Segoe UI"; padding: 8px 12px;
}
QPushButton#primary:hover { background-color: @accent_hover@; border: 1px solid @accent_hover@; }
QPushButton#primary:pressed { background-color: @accent_pressed@; }
QPushButton#primary:disabled {
    background-color: @pill@; color: @text_faint@; border: 1px solid @border@;
}
QPushButton#danger { color: @danger@; }
QPushButton#danger:hover { border: 1px solid @danger@; }
QPushButton#flat {
    border: none; background: transparent; border-radius: 6px; padding: 0;
    min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px;
}
QPushButton#flat:hover { background-color: @hover@; border: none; }
QProgressBar { background: @pill@; border: none; border-radius: 2px; }
QProgressBar::chunk { background: @accent@; border-radius: 2px; }
QPlainTextEdit {
    background-color: @window@; color: @text@;
    border: 1px solid @border@; border-radius: 6px;
    padding: 4px 6px; font: 12px "Consolas";
    selection-background-color: @accent@; selection-color: @accent_text@;
}
QPlainTextEdit:focus { border: 1px solid @accent@; }
QLineEdit {
    background-color: @window@; color: @text@;
    border: 1px solid @border@; border-radius: 6px;
    padding: 4px 6px; font: 12px "Segoe UI";
    selection-background-color: @accent@; selection-color: @accent_text@;
}
QLineEdit:focus { border: 1px solid @accent@; }
"""

TITLEBAR_STYLE = """
QWidget#titlebar { background-color: @titlebar@; }
QLabel#title { color: @text@; font: 600 12px "Segoe UI"; background: transparent; }
QLabel#version { color: @text_faint@; font: 11px "Segoe UI"; background: transparent; }
QPushButton { border: none; background: transparent; border-radius: 5px; }
QPushButton:hover { background-color: @hover@; }
QPushButton#close:hover { background-color: @danger@; }
QPushButton#language { color: @text_dim@; font: 600 10px "Segoe UI"; }
"""

MENU_STYLE = """
QMenu {
    background-color: @surface@; color: @text@;
    border: 1px solid @border@; border-radius: 8px;
    padding: 5px; font: 12px "Segoe UI";
}
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 5px; }
QMenu::item:selected { background-color: @select@; color: @text@; }
QMenu::item:checked { color: @accent@; }
QMenu::indicator { width: 0; }
"""

# ---------------------------------------------------------------------------
# Vector icons (24x24 stroke icons, drawn with QtSvg so they stay sharp)
# ---------------------------------------------------------------------------
ICONS = {
    "send": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "edit": '<path d="M4 20h4l10-10-4-4L4 16v4z"/><path d="M13 7l4 4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2'
           'M4.900 4.900l1.400 1.400M17.700 17.700l1.400 1.400M19.100 4.900l-1.400 1.400'
           'M6.300 17.700l-1.400 1.400"/>',
    "moon": '<path d="M21 12.800A9 9 0 1 1 11.200 3a7 7 0 0 0 9.800 9.800z"/>',
}
SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{color}" stroke-width="{width}" stroke-linecap="round" '
    'stroke-linejoin="round">{body}</svg>'
)
_renderers = {}


def svg_renderer(name, color, width=2.0):
    key = (name, color, width)
    renderer = _renderers.get(key)
    if renderer is None:
        data = SVG_TEMPLATE.format(color=color, width=width, body=ICONS[name])
        renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(data.encode("utf-8")))
        _renderers[key] = renderer
    return renderer


def make_icon(name, color, size=16):
    """QIcon for buttons; rendered oversized so it stays crisp on HiDPI."""
    scale = 4
    pixmap = QtGui.QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    try:
        svg_renderer(name, color).render(
            painter, QtCore.QRectF(0, 0, size * scale, size * scale))
    finally:
        painter.end()
    return QtGui.QIcon(pixmap)


# ---------------------------------------------------------------------------
# Asking the render PCs without holding up 3ds Max
# ---------------------------------------------------------------------------
class Poller(QtCore.QObject):
    """Asks every render PC for its status on a thread of its own and hands
    the answer back as a signal (None when the PC did not answer)."""
    answered = QtCore.Signal(str, object)

    def __init__(self, parent=None):
        super(Poller, self).__init__(parent)
        self._busy = set()                  # addresses being asked right now
        self._lock = threading.Lock()
        self.token = ""

    def ask(self, addresses):
        for address in addresses:
            with self._lock:
                if address in self._busy:
                    continue
                self._busy.add(address)
            threading.Thread(target=self._ask, args=(address,), daemon=True).start()

    def _ask(self, address):
        status = None
        try:
            code, answer = http_json(node_url(address, "/status"), token=self.token)
            if code == 200 and answer.get("agent") == "RemoteRender":
                status = answer
        except Exception:
            status = None
        finally:
            with self._lock:
                self._busy.discard(address)
        try:
            self.answered.emit(address, status)
        except RuntimeError:
            pass                            # the panel was closed meanwhile


# ---------------------------------------------------------------------------
# Widgets
# ---------------------------------------------------------------------------
class Button(QtWidgets.QPushButton):
    """A push button that takes a click anywhere on it. Qt 5.15 (3ds Max
    2021 - 2024) counts a click on the padding a stylesheet gives a button as
    a miss (QTBUG-86587)."""

    def hitButton(self, pos):
        return self.rect().contains(pos)


class Dot(QtWidgets.QWidget):
    """The status light of a row."""

    def __init__(self, parent=None):
        super(Dot, self).__init__(parent)
        self.setFixedSize(10, 16)
        self._color = T["text_faint"]

    def set_color(self, color):
        if color != self._color:
            self._color = color
            self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QtGui.QColor(self._color))
            painter.drawEllipse(QtCore.QRectF(1, 4, 8, 8))
        finally:
            painter.end()


class NodeRow(QtWidgets.QFrame):
    """One render PC: its light, name, what it is doing, the progress."""
    clicked = QtCore.Signal(str)

    def __init__(self, name, address, parent=None):
        super(NodeRow, self).__init__(parent)
        self.setObjectName("node")
        self.setCursor(Qt.PointingHandCursor)
        self.name, self.address = name, address
        self.status = None
        self.kind = "offline"

        self.dot = Dot()
        self.name_label = QtWidgets.QLabel(name)
        self.name_label.setObjectName("name")
        self.state_label = QtWidgets.QLabel("")
        self.state_label.setObjectName("state")
        self.detail_label = QtWidgets.QLabel("")
        self.detail_label.setObjectName("caption")
        self.detail_label.setWordWrap(True)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.setRange(0, 1000)

        top = QtWidgets.QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        top.addWidget(self.dot)
        top.addWidget(self.name_label)
        top.addStretch()
        top.addWidget(self.state_label)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.detail_label)
        layout.addWidget(self.bar)
        self.set_status(None)

    def set_status(self, status):
        self.status = status
        self.kind, headline, detail, share = describe(status)
        stuck = isinstance(status, dict) and (status.get("job") or {}).get("state") == "attention"
        self.dot.set_color(T["danger"] if stuck else
                           {"offline": T["icon_off"], "free": T["ok"], "busy": T["warn"]}[self.kind])
        self.state_label.setStyleSheet("color: {};".format(T["danger"]) if stuck else "")
        # Hovering a row shows the last lines of the render's log on that PC.
        self.setToolTip(log_text(status))
        self.state_label.setText(headline)
        self.detail_label.setText(detail)
        self.detail_label.setVisible(bool(detail))
        self.bar.setVisible(self.kind == "busy")
        if share is None:
            self.bar.setRange(0, 0 if self.kind == "busy" else 1000)     # 0..0: a running stripe
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(share * 1000))

    def set_selected(self, selected):
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.address)
        super(NodeRow, self).mousePressEvent(event)


class CustomDockWidgetTitleBar(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(CustomDockWidgetTitleBar, self).__init__(parent)
        self.setObjectName("titlebar")
        self.setFixedHeight(32)
        self.setAutoFillBackground(True)
        # A plain QWidget subclass ignores stylesheet backgrounds without this.
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._collapsed = False

        self.logo = QtWidgets.QLabel()
        self.logo.setFixedSize(16, 16)
        self.logo.setScaledContents(True)
        self.titleLabel = QtWidgets.QLabel("Remote Render")
        self.titleLabel.setObjectName("title")
        self.versionLabel = QtWidgets.QLabel(VERSION)
        self.versionLabel.setObjectName("version")

        self.language_button = self._button(self.parentWidget().open_language_menu)
        self.language_button.setObjectName("language")
        self.language_button.setText(LANG.upper())
        self.language_button.setToolTip(tr("Interface language"))
        self.theme_button = self._button(self.parentWidget().toggle_theme)
        self.minimize_button = self._button(self.parentWidget().toggle_collapsed)
        self.close_button = self._button(self.parentWidget().close)
        self.close_button.setObjectName("close")
        self.close_button.setToolTip(tr("Close"))

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 4, 0)
        layout.setSpacing(6)
        layout.addWidget(self.logo)
        layout.addWidget(self.titleLabel)
        layout.addWidget(self.versionLabel)
        layout.addStretch()
        layout.addWidget(self.language_button)
        layout.addWidget(self.theme_button)
        layout.addWidget(self.minimize_button)
        layout.addWidget(self.close_button)
        self.apply_theme()

    # QDockWidget places its body by the size hint of the title bar, not by
    # its fixed height: without these the body starts 7 px under the bar
    # (measured in 3ds Max 2024: body at y = 25 under a 32 px bar).
    def sizeHint(self):
        return QtCore.QSize(super(CustomDockWidgetTitleBar, self).sizeHint().width(), 32)

    def minimumSizeHint(self):
        return QtCore.QSize(super(CustomDockWidgetTitleBar, self).minimumSizeHint().width(), 32)

    def _button(self, slot):
        button = Button()
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(26, 24)
        button.setIconSize(QtCore.QSize(14, 14))
        button.clicked.connect(slot)
        return button

    def apply_theme(self):
        self.setStyleSheet(themed(TITLEBAR_STYLE))
        self.logo.setPixmap(make_icon("send", T["accent"]).pixmap(64, 64))
        self.close_button.setIcon(make_icon("close", T["text_dim"]))
        # The button shows the theme a click switches to.
        dark = T["window"] == DARK["window"]
        self.theme_button.setIcon(make_icon("sun" if dark else "moon", T["text_dim"]))
        self.theme_button.setToolTip(
            tr("Switch to the light theme") if dark else tr("Switch to the dark theme"))
        self.set_collapsed(self._collapsed)

    def set_collapsed(self, collapsed):
        """Flip the minimize glyph between roll-up and roll-down."""
        self._collapsed = collapsed
        self.minimize_button.setIcon(
            make_icon("plus" if collapsed else "minus", T["text_dim"]))
        self.minimize_button.setToolTip(
            tr("Expand panel") if collapsed else tr("Collapse panel"))


class NodesDialog(QtWidgets.QDialog):
    """The list of render PCs as plain text: one 'name = address' per line."""

    def __init__(self, nodes, shared="", parent=None):
        super(NodesDialog, self).__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle(tr("Render PCs"))
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.resize(400, 320)
        self._loaded = shared               # the shared file the text was last read from

        hint = QtWidgets.QLabel(tr("One PC per line:  name = address"))
        hint.setObjectName("caption")
        self.edit = QtWidgets.QPlainTextEdit()
        self.edit.setPlainText(format_nodes(nodes))

        shared_hint = QtWidgets.QLabel(tr("Shared list: a file in a synced folder, the same for everyone (optional)"))
        shared_hint.setObjectName("caption")
        shared_hint.setWordWrap(True)
        self.path_edit = QtWidgets.QLineEdit(shared)
        self.path_edit.editingFinished.connect(self._path_changed)
        browse = Button(tr("Browse"))
        browse.clicked.connect(self._browse)
        path_row = QtWidgets.QHBoxLayout()
        path_row.setSpacing(6)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)

        save = Button(tr("Save"))
        save.setObjectName("primary")
        save.clicked.connect(self.accept)
        cancel = Button(tr("Cancel"))
        cancel.clicked.connect(self.reject)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(hint)
        layout.addWidget(self.edit, 1)
        layout.addWidget(shared_hint)
        layout.addLayout(path_row)
        layout.addLayout(buttons)
        self.setStyleSheet(themed(STYLESHEET))

    def nodes(self):
        return parse_nodes(self.edit.toPlainText())

    def shared_path(self):
        return self.path_edit.text().strip().strip('"')

    def _path_changed(self):
        """A shared file that already exists is shown, not overwritten with
        whatever list happens to be in the box."""
        path = self.shared_path()
        if path and path != self._loaded and os.path.isfile(path):
            try:
                self.edit.setPlainText(format_nodes(read_shared(path)))
                self._loaded = path
            except (OSError, ValueError):
                pass

    def _browse(self):
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("Render PCs"), self.shared_path() or "remote_render_nodes.txt",
            "Text (*.txt)", "", QtWidgets.QFileDialog.DontConfirmOverwrite)
        if path:
            self.path_edit.setText(os.path.normpath(path))
            self._path_changed()


def run_modal(dialog):
    return dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


class RemoteRenderDockWidget(QtWidgets.QDockWidget):
    def __init__(self, parent=None):
        super(RemoteRenderDockWidget, self).__init__(parent)
        self.setWindowFlags(Qt.Tool)
        self.setWindowTitle("Remote Render {}".format(VERSION))
        self.setAttribute(Qt.WA_DeleteOnClose)

        self.shared_path = load_text("shared_list")     # the list everybody shares, if any
        self._shared_stamp = None           # when that file was last changed, as of the last read
        self._shared_problem = ""
        self.nodes = self._read_nodes()     # [(name, address)]
        self.rows = {}                      # address -> NodeRow
        self.selected = load_text("selected")
        # "auto" follows the 3ds Max colour scheme; the title bar button
        # switches to an explicit "dark" / "light" and that choice is kept.
        self._theme_mode = load_theme_mode()

        # Roll-up state (Qt::Tool windows have no real minimize -- see toggle_collapsed)
        self._collapsed = False
        self._expanded_size = QtCore.QSize(300, 420)
        self._expanded_pos = None
        self._saved_min_height = 0
        self._saved_max_height = 16777215

        self._alerted = {}                  # address -> when its login request was last announced
        self._tray = None                   # made with the first notification
        self.notified = []                  # (title, text) of the notifications shown

        self._poller = Poller(self)
        self._poller.token = load_text("token")
        self._poller.answered.connect(self._answered)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)

        self.initUI()
        self.setTitleBarWidget(CustomDockWidgetTitleBar(self))
        self.apply_theme()
        self._build_rows()
        self._say_shared_problem()
        self.poll()
        self._timer.start()

    # -- the list of render PCs ---------------------------------------------
    def _read_nodes(self):
        """The shared list when one is set and can be read, else the list
        kept on this PC -- which is also where a copy of the shared one is
        kept for the times its file cannot be reached."""
        self._shared_problem = ""
        if self.shared_path:
            try:
                nodes = read_shared(self.shared_path)
                self._shared_stamp = os.path.getmtime(self.shared_path)
                save_nodes(nodes)
                return nodes
            except (OSError, ValueError) as error:
                self._shared_problem = str(error)
                self._shared_stamp = None
        return load_nodes()

    def _say_shared_problem(self):
        if self._shared_problem:
            self.say(tr("The shared list could not be read: {}").format(self._shared_problem))

    def _follow_shared(self):
        """Somebody else changed the shared list: show it."""
        if not self.shared_path:
            return
        try:
            stamp = os.path.getmtime(self.shared_path)
        except OSError:
            stamp = None
        if stamp != self._shared_stamp:
            self.nodes = self._read_nodes()
            self._build_rows()
            self._say_shared_problem()

    def apply_nodes(self, nodes, shared_path):
        """Take the list as edited in the dialog: into the shared file when
        one is named, and always into the copy on this PC."""
        self.shared_path = shared_path
        save_text("shared_list", shared_path)
        save_nodes(nodes)
        problem = ""
        if shared_path:
            try:
                write_shared(shared_path, nodes)
            except OSError as error:
                problem = tr("The shared list could not be saved: {}").format(error)
        self.nodes = self._read_nodes()
        self._build_rows()
        self.say(problem)
        if not problem:
            self._say_shared_problem()
        self.poll()

    # -- UI -----------------------------------------------------------------
    def initUI(self):
        root = QtWidgets.QWidget()
        root.setObjectName("root")
        self._root = root
        main_layout = QtWidgets.QVBoxLayout(root)
        main_layout.setContentsMargins(10, 10, 10, 8)
        main_layout.setSpacing(8)

        # The scene that would be sent
        scene_card = QtWidgets.QFrame()
        scene_card.setObjectName("card")
        scene_layout = QtWidgets.QVBoxLayout(scene_card)
        scene_layout.setContentsMargins(10, 8, 10, 8)
        scene_layout.setSpacing(2)
        caption = QtWidgets.QLabel(tr("Scene"))
        caption.setObjectName("caption")
        self.scene_label = QtWidgets.QLabel("")
        self.scene_label.setObjectName("heading")
        self.scene_label.setWordWrap(True)
        self.scene_note = QtWidgets.QLabel("")
        self.scene_note.setObjectName("caption")
        self.scene_note.setWordWrap(True)
        scene_layout.addWidget(caption)
        scene_layout.addWidget(self.scene_label)
        scene_layout.addWidget(self.scene_note)
        main_layout.addWidget(scene_card)

        # The render PCs
        heading = QtWidgets.QHBoxLayout()
        heading.setContentsMargins(2, 0, 0, 0)
        title = QtWidgets.QLabel(tr("Render PCs"))
        title.setObjectName("heading")
        self.edit_button = Button()
        self.edit_button.setObjectName("flat")
        self.edit_button.setCursor(Qt.PointingHandCursor)
        self.edit_button.setIconSize(QtCore.QSize(14, 14))
        self.edit_button.setToolTip(tr("Edit the list of render PCs"))
        self.edit_button.clicked.connect(self.edit_nodes)
        heading.addWidget(title)
        heading.addStretch()
        heading.addWidget(self.edit_button)
        main_layout.addLayout(heading)

        self._list = QtWidgets.QWidget()
        self._list.setObjectName("list")
        self._list_layout = QtWidgets.QVBoxLayout(self._list)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(6)
        self.empty_label = QtWidgets.QLabel(tr("No render PCs yet. Add them with the button above."))
        self.empty_label.setObjectName("caption")
        self.empty_label.setWordWrap(True)
        self._list_layout.addWidget(self.empty_label)
        self._list_layout.addStretch()
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("scroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self._list)
        main_layout.addWidget(scroll, 1)

        # What to do with the PC picked
        self.render_button = Button("")
        self.render_button.setObjectName("primary")
        self.render_button.setCursor(Qt.PointingHandCursor)
        self.render_button.clicked.connect(self.render_selected)
        self.stop_button = Button("")
        self.stop_button.setObjectName("danger")
        self.stop_button.setCursor(Qt.PointingHandCursor)
        self.stop_button.clicked.connect(self.stop_selected)
        main_layout.addWidget(self.render_button)
        main_layout.addWidget(self.stop_button)

        self.hint_label = QtWidgets.QLabel(
            tr("Setups to render are chosen in Scene Manager (the teapot)."))
        self.hint_label.setObjectName("caption")
        self.hint_label.setWordWrap(True)
        main_layout.addWidget(self.hint_label)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        main_layout.addWidget(self.status_label)

        self.setWidget(root)

    def _build_rows(self):
        """Lay the rows out again after the list of PCs changed."""
        for row in self.rows.values():
            self._list_layout.removeWidget(row)
            row.deleteLater()
        self.rows = {}
        for index, (name, address) in enumerate(self.nodes):
            row = NodeRow(name, address)
            row.clicked.connect(self.select)
            self._list_layout.insertWidget(index, row)
            self.rows[address] = row
        self.empty_label.setVisible(not self.nodes)
        if self.selected not in self.rows:
            self.selected = ""
        self._sync()

    def _row(self):
        return self.rows.get(self.selected)

    def _sync(self):
        """The selection and the two buttons under the list."""
        for address, row in self.rows.items():
            row.set_selected(address == self.selected)
        row = self._row()
        self.stop_button.setVisible(bool(row) and row.kind == "busy")
        if row is None:
            self.render_button.setText(tr("Choose a render PC"))
            self.render_button.setEnabled(False)
        elif row.kind == "offline":
            self.render_button.setText(tr("{} is offline").format(row.name))
            self.render_button.setEnabled(False)
        elif row.kind == "busy":
            self.render_button.setText(tr("{} is busy").format(row.name))
            self.render_button.setEnabled(False)
            self.stop_button.setText(tr("Stop the render on {}").format(row.name))
        else:
            self.render_button.setText(tr("Render on {}").format(row.name))
            self.render_button.setEnabled(True)

    def _sync_scene(self):
        name = scene_name()
        if not name:
            self.scene_label.setText(tr("The scene is not saved to a file yet"))
            self.scene_note.setText("")
        else:
            self.scene_label.setText(name)
            dirty = scene_dirty()
            self.scene_note.setObjectName("warn" if dirty else "caption")
            self.scene_note.setText(
                tr("Unsaved changes: the scene is saved before it is sent") if dirty else tr("Saved"))
            self.scene_note.style().unpolish(self.scene_note)
            self.scene_note.style().polish(self.scene_note)
        self.scene_note.setVisible(bool(name))

    # -- the render PCs -----------------------------------------------------
    def poll(self):
        self._sync_scene()
        self._follow_shared()
        self._poller.ask([address for _name, address in self.nodes])

    def _answered(self, address, status):
        row = self.rows.get(address)
        if row is not None:
            row.set_status(status)
            self._sync()
            self._alert(address, row.name, status)

    def _alert(self, address, name, status):
        """A Windows notification when a render of mine waits for me on a
        render PC; repeated every ALERT_REPEAT seconds while it still waits."""
        if not needs_me(status, who_am_i()):
            self._alerted.pop(address, None)
            return
        if time.time() - self._alerted.get(address, 0) < ALERT_REPEAT:
            return
        self._alerted[address] = time.time()
        text = tr("{}: Scene Manager asks to log in. Sign in on the server, the render goes on.").format(name)
        self.say(text)
        self.notify(tr("Remote Render: needs you on the server"), text)

    def notify(self, title, text):
        if self._tray is None:
            self._tray = QtWidgets.QSystemTrayIcon(make_icon("send", T["accent"], 32), self)
            self._tray.setToolTip("Remote Render")
        self._tray.show()
        self._tray.showMessage(title, text, QtWidgets.QSystemTrayIcon.Warning, 20000)
        self.notified.append((title, text))

    def select(self, address):
        self.selected = address
        save_text("selected", address)
        self._sync()

    def edit_nodes(self):
        dialog = NodesDialog(self.nodes, self.shared_path, self)
        if run_modal(dialog):
            self.apply_nodes(dialog.nodes(), dialog.shared_path())

    def say(self, text):
        self.status_label.setText(text)

    def _ask(self, text, yes):
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Remote Render")
        box.setText(text)
        accept = box.addButton(yes, QtWidgets.QMessageBox.AcceptRole)
        box.addButton(tr("Cancel"), QtWidgets.QMessageBox.RejectRole)
        run_modal(box)
        return box.clickedButton() is accept

    def render_selected(self):
        row = self._row()
        if row is None or row.kind != "free":
            return
        path = scene_path()
        if not path:
            self.say(tr("Save the scene to a file first."))
            return
        if scene_dirty():
            if not self._ask(tr("The scene has unsaved changes. Save it and send to {}?").format(
                    row.name), tr("Save and render")):
                return
            if not save_scene(path):
                self.say(tr("The scene could not be saved."))
                return
        try:
            request = {"scene": path, "user": who_am_i(),
                       "size": os.path.getsize(path), "fingerprint": fingerprint(path)}
            code, answer = http_json(node_url(row.address, "/render"), request,
                                     token=self._poller.token, timeout=10)
        except Exception as error:
            self.say(tr("{} did not answer: {}").format(row.name, error))
            return
        if code == 202:
            self.say(tr("Sent to {}").format(row.name))
        elif code == 409:
            self.say(tr("{} is already rendering for {}").format(
                row.name, (answer.get("job") or {}).get("user", "?")))
        else:
            self.say(tr("{} did not answer: {}").format(row.name, answer.get("error", code)))
        self.poll()

    def stop_selected(self):
        row = self._row()
        if row is None or row.kind != "busy":
            return
        job = (row.status or {}).get("job") or {}
        if not self._ask(tr("Stop the render of {} started by {}?").format(
                job.get("scene_name", "?"), job.get("user", "?")), tr("Stop")):
            return
        try:
            http_json(node_url(row.address, "/cancel"), {}, token=self._poller.token, timeout=10)
            self.say(tr("Stopped on {}").format(row.name))
        except Exception as error:
            self.say(tr("{} did not answer: {}").format(row.name, error))
        self.poll()

    # -- theme, language, window --------------------------------------------
    def apply_theme(self):
        """Pick the palette (the user's choice, else the one matching the
        3ds Max UI) and restyle everything."""
        if self._theme_mode in ("dark", "light"):
            dark = self._theme_mode == "dark"
        else:
            dark = max_is_dark()
        T.clear()
        T.update(DARK if dark else LIGHT)
        self.setStyleSheet(themed("QDockWidget { background-color: @window@; }"))
        self._root.setStyleSheet(themed(STYLESHEET))
        self.edit_button.setIcon(make_icon("edit", T["text_dim"]))
        title_bar = self.titleBarWidget()
        if title_bar is not None:
            title_bar.apply_theme()
        for row in self.rows.values():
            row.set_status(row.status)      # the lights are themed too

    def toggle_theme(self):
        """Title bar button: switch between the dark and the light palette."""
        dark_now = T["window"] == DARK["window"]
        self._theme_mode = "light" if dark_now else "dark"
        save_text("theme", self._theme_mode)
        self.apply_theme()

    def open_language_menu(self):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(themed(MENU_STYLE))
        for code, title in UI_LANGUAGES:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(code == LANG)
            action.setData(code)
        button = self.titleBarWidget().language_button
        point = button.mapToGlobal(QtCore.QPoint(0, button.height()))
        chosen = menu.exec(point) if hasattr(menu, "exec") else menu.exec_(point)
        if chosen is not None and chosen.data() != LANG:
            save_text("language", chosen.data())
            QtCore.QTimer.singleShot(0, main)       # the panel is built again in that language

    def showEvent(self, event):
        super(RemoteRenderDockWidget, self).showEvent(event)
        round_window_corners(self)

    def toggle_collapsed(self):
        """Roll the panel up into its title bar and back.

        A floating QDockWidget is a Qt::Tool window, which has no real minimize
        button, so collapsing to the title bar is the workable equivalent.
        """
        body = self.widget()
        if body is None:
            return
        title_bar = self.titleBarWidget()
        bar_height = title_bar.height() if title_bar is not None else 32

        if self._collapsed:
            body.show()
            self.setMinimumHeight(self._saved_min_height)
            self.setMaximumHeight(self._saved_max_height)
            self.resize(self._expanded_size)
            if self._expanded_pos is not None:
                self.move(self._expanded_pos)
            self._collapsed = False
        else:
            self._expanded_size = self.size()
            self._expanded_pos = self.pos()
            self._saved_min_height = self.minimumHeight()
            self._saved_max_height = self.maximumHeight()
            body.hide()
            # Fixing both bounds forces the window to shrink to the bar itself.
            self.setMinimumHeight(bar_height)
            self.setMaximumHeight(bar_height)
            self.resize(self.width(), bar_height)
            self._collapsed = True

        if title_bar is not None:
            title_bar.set_collapsed(self._collapsed)

    def closeEvent(self, event):
        self._timer.stop()
        if self._tray is not None:
            self._tray.hide()
        save_geometry(self)
        super(RemoteRenderDockWidget, self).closeEvent(event)


# ---------------------------------------------------------------------------
# The scene open in 3ds Max
# ---------------------------------------------------------------------------
def scene_name():
    try:
        return str(rt.maxFileName or "")
    except Exception:
        return ""


def scene_path():
    name = scene_name()
    return os.path.join(str(rt.maxFilePath), name) if name else ""


def scene_dirty():
    try:
        return bool(rt.getSaveRequired())
    except Exception:
        return False


def save_scene(path):
    try:
        return bool(rt.saveMaxFile(path, quiet=True))
    except Exception as error:
        print("Remote Render: could not save the scene ({})".format(error))
        return False


# ---------------------------------------------------------------------------
# Settings kept between sessions: the render PCs, window position, theme
# ---------------------------------------------------------------------------
def _settings():
    # REMOTE_RENDER_SETTINGS lets the tests use a store of their own instead
    # of overwriting the user's.
    return QtCore.QSettings("AD Tools", os.environ.get("REMOTE_RENDER_SETTINGS", "RemoteRender"))


def load_text(key):
    try:
        value = _settings().value(key)
    except Exception:
        value = None
    return value if isinstance(value, str) else ""


def save_text(key, value):
    try:
        _settings().setValue(key, value)
    except Exception as error:
        print("Remote Render: could not save {} ({})".format(key, error))


def load_nodes():
    return parse_nodes(load_text("nodes"))


def save_nodes(nodes):
    save_text("nodes", format_nodes(nodes))


def load_theme_mode():
    mode = load_text("theme")
    return mode if mode in ("dark", "light") else "auto"


def system_language():
    try:
        code = QtCore.QLocale.system().name()[:2].lower()
    except Exception:
        code = "en"
    return code if code in dict(UI_LANGUAGES) else "en"


def load_ui_language():
    code = load_text("language")
    return code if code in dict(UI_LANGUAGES) else system_language()


def round_window_corners(widget):
    """Ask Windows 11 to round the corners of the floating panel
    (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)."""
    try:
        import ctypes
        preference = ctypes.c_int(2)
        return ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(widget.window().winId())), 33,
            ctypes.byref(preference), ctypes.sizeof(preference))
    except Exception:
        return None


def save_geometry(widget):
    try:
        collapsed = widget._collapsed
        size = widget._expanded_size if collapsed else widget.size()
        pos = widget._expanded_pos if collapsed and widget._expanded_pos else widget.pos()
        settings = _settings()
        settings.setValue("size", size)
        settings.setValue("pos", pos)
    except Exception as e:
        print("Remote Render: could not save window position ({})".format(e))


def restore_geometry(widget):
    try:
        settings = _settings()
        size = settings.value("size")
        pos = settings.value("pos")
        if isinstance(size, QtCore.QSize) and size.isValid():
            widget.resize(size)
        else:
            widget.resize(300, 420)
        if isinstance(pos, QtCore.QPoint):
            target = QtCore.QRect(pos, widget.size())
            for screen in QtGui.QGuiApplication.screens():
                if screen.availableGeometry().intersects(target):
                    widget.move(pos)
                    break
    except Exception as e:
        print("Remote Render: could not restore window position ({})".format(e))


panel = None


def main():
    global panel, LANG
    try:
        LANG = load_ui_language()
        main_window = qtmax.GetQMaxMainWindow()
        # Running the script again re-creates the module globals, so look the
        # previous panel up in Qt instead of trusting a Python variable.
        for old in main_window.findChildren(QtWidgets.QDockWidget, OBJECT_NAME):
            try:
                old.close()
            except Exception:
                pass

        panel = RemoteRenderDockWidget(parent=main_window)
        panel.setObjectName(OBJECT_NAME)
        panel.setFloating(True)
        restore_geometry(panel)
        panel.show()
        print("Remote Render {} loaded".format(VERSION))
    except Exception:
        import traceback
        print("Remote Render failed to start:\n{}".format(traceback.format_exc()))


def _run_isolated(path):
    """Load this file as the module MODULE_NAME and open the panel from it."""
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE_NAME] = module
    spec.loader.exec_module(module)
    module.main()


def _restore_shared(shared, namespace):
    """Put __main__ back: drop the names this file added, restore the ones it
    replaced (they may belong to another panel that is open)."""
    for name in list(namespace):
        if name in shared:
            namespace[name] = shared[name]
        elif not name.startswith("__"):
            del namespace[name]


if __name__ == '__main__':
    try:
        # Not __file__: under python.ExecuteFile it can still name the script
        # that was run before this one. The code object knows its own file.
        _run_isolated(_run_isolated.__code__.co_filename)
    except Exception:
        import traceback
        print("Remote Render failed to start:\n{}".format(traceback.format_exc()))
    finally:
        _restore_shared(_SHARED, globals())
