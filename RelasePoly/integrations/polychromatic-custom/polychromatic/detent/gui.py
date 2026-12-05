"""detent-config — graphical editor for the Detent configuration.

A thin client: it edits the same TOML the daemon reads (validated with
the daemon's own validator before every write, written atomically; the
running daemon live-reloads within a tick) and shows live state over the
org.detent D-Bus service via QtDBus. Hand-written comments in the config
file are not preserved when the GUI saves.

Requires PyQt6 (the `gui` extra); QtDBus ships inside PyQt6, so the GUI
needs no other D-Bus bindings.
"""
import argparse
import inspect
import os
import shlex
import sys

try:
    from PyQt6.QtCore import Qt, QFileSystemWatcher, QTimer, pyqtSlot
    from PyQt6.QtDBus import (QDBusConnection, QDBusInterface, QDBusMessage,
                              QDBusServiceWatcher)
    from PyQt6.QtGui import QColor, QIcon, QPixmap
    from PyQt6.QtWidgets import (
        QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
        QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
        QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
        QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
    )
except ImportError:
    sys.stderr.write("detent-config needs PyQt6: install the 'gui' extra "
                     "or your distro's python-pyqt6\n")
    raise SystemExit(1)

from . import actions

from . import __version__
from . import config as config_mod
from .daemon import DEFAULT_MODES
from .modes import ModeSet

BUS = "org.detent"
PATH = "/org/detent"
IFACE = "org.detent.Daemon1"

# behavior-first descriptions — the Konsole lesson: name the mechanism,
# because "zoom" and "font size" keybinds diverge per application
ACTION_INFO = [
    ("vscroll", "Vertical scroll — wheel on the window under the pointer"),
    ("hscroll", "Horizontal scroll — sideways wheel under the pointer"),
    ("zoom", "Zoom — Ctrl + wheel on the window under the pointer"),
    ("appswitch", "App switch — Alt+Tab, Alt held between clicks"),
    ("tabswitch", "Tab switch — next or previous tab in the focused app"),
    ("brightness", "Keyboard brightness — via openrazer (Razer profile)"),
    ("keys", "Keys — send a shortcut to the FOCUSED window"),
    ("mouse", "Mouse button — click a button per detent"),
    ("launch", "Launch — run a program or open a URL per detent"),
    ("text", "Type text — types a string (ASCII, US layout)"),
    ("disable", "Disabled — rotation does nothing in this mode"),
]
CHORD_HINT = ("Space-separated evdev key names (e.g. LEFTCTRL EQUAL).\n"
              "Apps often bind the SHIFTED variant: Konsole enlarges font\n"
              "on Ctrl+Shift+= — add LEFTSHIFT explicitly if needed.")
MOUSE_BUTTONS = ["", "BTN_LEFT", "BTN_MIDDLE", "BTN_RIGHT",
                 "BTN_SIDE", "BTN_EXTRA"]


def action_default(action_name, param, fallback):
    """Read a parameter default from the action registry — one source of
    truth with actions.py's constructors."""
    try:
        sig = inspect.signature(actions.REGISTRY[action_name])
        default = sig.parameters[param].default
        return fallback if default is inspect.Parameter.empty else default
    except (KeyError, ValueError):
        return fallback


def parse_chord(text):
    return [t for t in text.split() if t]


def format_chord(value):
    return " ".join(str(t) for t in (value or []))


def parse_launch(text, as_url):
    text = text.strip()
    if not text:
        return None
    return text if as_url else shlex.split(text)


def format_launch(value):
    """-> (text, as_url)."""
    if value is None:
        return "", False
    if isinstance(value, str):
        return value, True
    return shlex.join([str(p) for p in value]), False


def color_icon(rgb, size=14):
    pix = QPixmap(size, size)
    pix.fill(QColor(*rgb) if rgb else QColor(0, 0, 0, 0))
    return QIcon(pix)


class ModeEditor(QWidget):
    """Form for one mode spec; changed() fires on any edit."""

    def __init__(self, on_change):
        super().__init__()
        self._on_change = on_change
        self._loading = False
        self._rgb = None

        form = QFormLayout(self)
        self.name = QLineEdit()
        self._icon_passthrough = ""  # optional hand-written icon override:
        #                              not edited here (the icon is derived
        #                              from the LED color), but never dropped
        self.action = QComboBox()
        for name, desc in ACTION_INFO:
            self.action.addItem(desc, userData=name)
        self.color_btn = QPushButton("choose…")
        self.color_none = QCheckBox("no LED color")
        color_row = QHBoxLayout()
        color_row.addWidget(self.color_btn)
        color_row.addWidget(self.color_none)
        color_row.addStretch()
        self.invert = QCheckBox("invert rotation direction")

        form.addRow("Name", self.name)
        form.addRow("Action", self.action)
        form.addRow("LED color", color_row)
        form.addRow("", self.invert)

        # per-action parameter panels
        self.params = QStackedWidget()
        self._panels = {}
        self._build_panels()
        form.addRow(self.params)

        self.name.editingFinished.connect(self._changed)
        self.action.currentIndexChanged.connect(self._action_switched)
        self.invert.toggled.connect(self._changed)
        self.color_btn.clicked.connect(self._pick_color)
        self.color_none.toggled.connect(self._color_none_toggled)

    def _panel(self, key, rows):
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 8, 0, 0)
        for label, widget in rows:
            f.addRow(label, widget)
        self._panels[key] = w
        self.params.addWidget(w)
        return w

    def _build_panels(self):
        self._panel("none", [])

        self.hold_s = QDoubleSpinBox()
        self.hold_s.setRange(0.1, 60.0)
        self.hold_s.setDecimals(3)  # match get_spec's round(., 3)
        self.hold_s.setSingleStep(0.1)
        self.hold_s.valueChanged.connect(self._changed)
        self._panel("hold", [("Hold seconds", self.hold_s)])

        self.step = QDoubleSpinBox()
        self.step.setRange(1, 100)
        self.step.valueChanged.connect(self._changed)
        self._panel("brightness", [("Step %", self.step)])

        self.keys_cw = QLineEdit()
        self.keys_ccw = QLineEdit()
        hint = QLabel(CHORD_HINT)
        hint.setStyleSheet("color: gray")
        self.keys_cw.editingFinished.connect(self._changed)
        self.keys_ccw.editingFinished.connect(self._changed)
        self._panel("keys", [("Clockwise", self.keys_cw),
                             ("Counter-clockwise", self.keys_ccw),
                             ("", hint)])

        self.mouse_cw = QComboBox()
        self.mouse_ccw = QComboBox()
        for b in (self.mouse_cw, self.mouse_ccw):
            b.addItems(MOUSE_BUTTONS)
            b.currentIndexChanged.connect(self._changed)
        self._panel("mouse", [("Clockwise", self.mouse_cw),
                              ("Counter-clockwise", self.mouse_ccw)])

        self.launch_cw = QLineEdit()
        self.launch_cw_url = QCheckBox("URL/file (xdg-open)")
        self.launch_ccw = QLineEdit()
        self.launch_ccw_url = QCheckBox("URL/file (xdg-open)")
        for w in (self.launch_cw, self.launch_ccw):
            w.editingFinished.connect(self._changed)
        for w in (self.launch_cw_url, self.launch_ccw_url):
            w.toggled.connect(self._changed)
        self._panel("launch", [("Clockwise", self.launch_cw),
                               ("", self.launch_cw_url),
                               ("Counter-clockwise", self.launch_ccw),
                               ("", self.launch_ccw_url)])

        self.text_cw = QLineEdit()
        self.text_ccw = QLineEdit()
        self.text_cw.editingFinished.connect(self._changed)
        self.text_ccw.editingFinished.connect(self._changed)
        self._panel("text", [("Clockwise", self.text_cw),
                             ("Counter-clockwise", self.text_ccw)])

    _PANEL_FOR = {"zoom": "hold", "appswitch": "hold",
                  "brightness": "brightness", "keys": "keys",
                  "mouse": "mouse", "launch": "launch", "text": "text"}

    def _action_switched(self):
        action = self.action.currentData()
        self.params.setCurrentWidget(
            self._panels[self._PANEL_FOR.get(action, "none")])
        self._changed()

    def _pick_color(self):
        start = QColor(*(self._rgb or (255, 255, 255)))
        color = QColorDialog.getColor(start, self, "Mode LED color")
        if color.isValid():
            self._rgb = (color.red(), color.green(), color.blue())
            self.color_none.setChecked(False)
            self._refresh_color()
            self._changed()

    def _color_none_toggled(self):
        self._refresh_color()
        self._changed()

    def _refresh_color(self):
        rgb = None if self.color_none.isChecked() else self._rgb
        self.color_btn.setIcon(color_icon(rgb))
        self.color_btn.setText("choose…" if rgb is None
                               else "#%02x%02x%02x" % rgb)

    def _changed(self):
        if not self._loading:
            self._on_change()

    # -- spec <-> widgets ---------------------------------------------------
    def set_spec(self, spec):
        self._loading = True
        try:
            action = spec.get("action")
            params = spec.get("params") or {}
            self.name.setText(spec.get("name", ""))
            self._icon_passthrough = spec.get("icon", "")
            idx = self.action.findData(action)
            self.action.setCurrentIndex(max(idx, 0))
            self._rgb = tuple(spec["rgb"]) if spec.get("rgb") else None
            self.color_none.setChecked(self._rgb is None)
            self._refresh_color()
            self.invert.setChecked(bool(spec.get("invert", False)))

            # Reset EVERY panel to defaults, then fill only the one this
            # action owns: cross-mode leakage (a launch mode's firefox argv
            # surfacing when another mode switches to "launch", a text
            # mode's "Hi!" exploding into an H-i-! chord) must be impossible.
            self.hold_s.setValue(action_default(action or "zoom",
                                                "hold_s", 0.8)
                                 if action in ("zoom", "appswitch") else 0.8)
            self.step.setValue(action_default("brightness", "step", 10))
            self.keys_cw.clear()
            self.keys_ccw.clear()
            self.mouse_cw.setCurrentIndex(0)
            self.mouse_ccw.setCurrentIndex(0)
            self.launch_cw.clear()
            self.launch_cw_url.setChecked(False)
            self.launch_ccw.clear()
            self.launch_ccw_url.setChecked(False)
            self.text_cw.clear()
            self.text_ccw.clear()

            if action in ("zoom", "appswitch"):
                self.hold_s.setValue(float(params.get(
                    "hold_s", action_default(action, "hold_s", 0.8))))
            elif action == "brightness":
                self.step.setValue(float(params.get(
                    "step", action_default("brightness", "step", 10))))
            elif action == "keys":
                self.keys_cw.setText(format_chord(params.get("cw")))
                self.keys_ccw.setText(format_chord(params.get("ccw")))
            elif action == "mouse":
                self.mouse_cw.setCurrentText(str(params.get("cw") or ""))
                self.mouse_ccw.setCurrentText(str(params.get("ccw") or ""))
            elif action == "launch":
                text, url = format_launch(params.get("cw"))
                self.launch_cw.setText(text)
                self.launch_cw_url.setChecked(url)
                text, url = format_launch(params.get("ccw"))
                self.launch_ccw.setText(text)
                self.launch_ccw_url.setChecked(url)
            elif action == "text":
                self.text_cw.setText(str(params.get("cw", "")))
                self.text_ccw.setText(str(params.get("ccw", "")))
            self.params.setCurrentWidget(self._panels[
                self._PANEL_FOR.get(action, "none")])
        finally:
            self._loading = False

    def get_spec(self):
        action = self.action.currentData()
        spec = {"name": self.name.text().strip() or action,
                "action": action}
        if self._icon_passthrough:
            spec["icon"] = self._icon_passthrough
        if not self.color_none.isChecked() and self._rgb:
            spec["rgb"] = list(self._rgb)
        if self.invert.isChecked():
            spec["invert"] = True
        params = {}
        if action in ("zoom", "appswitch"):
            default = action_default(action, "hold_s", 0.8)
            value = round(self.hold_s.value(), 3)
            if abs(value - default) > 1e-9:
                params["hold_s"] = value
        elif action == "brightness":
            value = self.step.value()
            if value != action_default("brightness", "step", 10):
                params["step"] = int(value) if value.is_integer() else value
        elif action == "keys":
            if parse_chord(self.keys_cw.text()):
                params["cw"] = parse_chord(self.keys_cw.text())
            if parse_chord(self.keys_ccw.text()):
                params["ccw"] = parse_chord(self.keys_ccw.text())
        elif action == "mouse":
            if self.mouse_cw.currentText():
                params["cw"] = self.mouse_cw.currentText()
            if self.mouse_ccw.currentText():
                params["ccw"] = self.mouse_ccw.currentText()
        elif action == "launch":
            cw = parse_launch(self.launch_cw.text(),
                              self.launch_cw_url.isChecked())
            ccw = parse_launch(self.launch_ccw.text(),
                               self.launch_ccw_url.isChecked())
            if cw is not None:
                params["cw"] = cw
            if ccw is not None:
                params["ccw"] = ccw
        elif action == "text":
            if self.text_cw.text():
                params["cw"] = self.text_cw.text()
            if self.text_ccw.text():
                params["ccw"] = self.text_ccw.text()
        if params:
            spec["params"] = params
        return spec


class MainWindow(QMainWindow):
    def __init__(self, config_path):
        super().__init__()
        self.setWindowTitle(f"Detent {__version__}")
        self.config_path = config_path
        cfg = config_mod.load_or_create(config_path, DEFAULT_MODES)
        self.specs = cfg.specs
        self.settings = cfg.raw_settings

        # -- widgets --------------------------------------------------------
        self.mode_list = QListWidget()
        self.mode_list.setDragDropMode(
            QListWidget.DragDropMode.InternalMove)
        add = QPushButton("Add")
        remove = QPushButton("Remove")
        activate = QPushButton("Activate")
        btns = QHBoxLayout()
        for b in (add, remove, activate):
            btns.addWidget(b)

        left = QVBoxLayout()
        left.addWidget(QLabel("Profiles · press the dial to cycle in list order"))
        self.active_label = QLabel("Waiting for dial service")
        self.active_label.setTextFormat(Qt.TextFormat.PlainText)
        left.addWidget(self.active_label)
        left.addWidget(self.mode_list)
        left.addLayout(btns)

        self.editor = ModeEditor(self.schedule_save)
        settings_box = QGroupBox("Settings")
        sform = QFormLayout(settings_box)
        self.led_mode = QComboBox()
        self.led_mode.addItems(["auto", "on", "off"])
        self.led_mode.currentIndexChanged.connect(self.schedule_save)
        sform.addRow("LED feedback", self.led_mode)

        right = QVBoxLayout()
        right.addWidget(self.editor)
        right.addWidget(settings_box)
        right.addStretch()

        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(right, 2)
        central = QWidget()
        central.setLayout(body)
        self.setCentralWidget(central)
        self.status = self.statusBar()

        # -- state ------------------------------------------------------------
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.save)
        self._current_daemon_mode = None
        self.tray = None  # created last; reload_list checks it

        self.led_mode.setCurrentText(
            str(self.settings.get("led_feedback", "auto")))
        self.reload_list(select=0)

        add.clicked.connect(self.add_mode)
        remove.clicked.connect(self.remove_mode)
        activate.clicked.connect(self.activate_mode)
        self.mode_list.currentRowChanged.connect(self.row_changed)
        self.mode_list.model().rowsMoved.connect(self.rows_reordered)

        # -- D-Bus ------------------------------------------------------------
        bus = QDBusConnection.sessionBus()
        self.daemon = QDBusInterface(BUS, PATH, IFACE, bus)
        bus.connect(BUS, PATH, IFACE, "ModeChanged",
                    self.on_mode_changed)
        self._svc_watcher = QDBusServiceWatcher(
            BUS, bus,
            QDBusServiceWatcher.WatchModeFlag.WatchForRegistration, self)
        self._svc_watcher.serviceRegistered.connect(
            lambda _n: self.refresh_daemon_state())
        self.refresh_daemon_state()

        # -- external config changes (watch the dir: atomic renames swap the
        # inode, so watching the file itself would go blind after one save)
        self._record_disk_state()
        self._fs_watcher = QFileSystemWatcher(
            [os.path.dirname(os.path.abspath(config_path))], self)
        self._fs_watcher.directoryChanged.connect(self.check_external_change)

    # -- mode list management --------------------------------------------------
    def commit_current_row(self):
        """Fold the editor's state into the spec it is displaying."""
        row = self.mode_list.currentRow()
        if 0 <= row < len(self.specs):
            self.specs[row] = self.editor.get_spec()
            item = self.mode_list.item(row)
            if item is not None:
                spec = self.specs[row]
                item.setText(spec.get("name", "?"))
                item.setIcon(color_icon(spec.get("rgb")))

    def schedule_write(self):
        """Queue a debounced save WITHOUT committing editor state — for
        structural changes (add/remove/reorder) where the editor may be
        showing a different row than the one that changed."""
        led = self.led_mode.currentText()
        if led == "auto":
            self.settings.pop("led_feedback", None)
        else:
            self.settings["led_feedback"] = led
        self._save_timer.start()

    def reload_list(self, select=None):
        row = self.mode_list.currentRow() if select is None else select
        self.mode_list.blockSignals(True)
        self.mode_list.clear()
        for spec in self.specs:
            item = QListWidgetItem(color_icon(spec.get("rgb")),
                                   spec.get("name", "?"))
            if spec.get("name") == self._current_daemon_mode:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.mode_list.addItem(item)
        self.mode_list.blockSignals(False)
        row = max(0, min(row if row >= 0 else 0, len(self.specs) - 1))
        self.mode_list.setCurrentRow(row)
        self.editor.set_spec(self.specs[row])
        if self.tray:
            self.rebuild_tray_menu()

    def row_changed(self, row):
        if 0 <= row < len(self.specs):
            self.editor.set_spec(self.specs[row])

    def rows_reordered(self, _parent, src, _end, _dst, dest):
        spec = self.specs.pop(src)
        self.specs.insert(dest if dest < src else dest - 1, spec)
        self.reload_list()
        self.schedule_write()

    def add_mode(self):
        if len(self.specs) >= 8:
            self.status.showMessage("All eight profile slots are in use.", 4000)
            return
        self.commit_current_row()  # keep pending edits of the shown row
        base = "New profile"
        names = {s.get("name") for s in self.specs}
        name, n = base, 2
        while name in names:
            name, n = f"{base} {n}", n + 1
        palette = [(180, 72, 255), (0, 220, 220), (255, 80, 160),
                   (255, 180, 0), (255, 255, 255), (255, 0, 0), (0, 90, 255), (0, 255, 60)]
        used = {tuple(s.get("rgb") or ()) for s in self.specs}
        color = next(rgb for rgb in palette if rgb not in used)
        self.specs.append({"name": name, "action": "vscroll", "rgb": list(color)})
        self.reload_list(select=len(self.specs) - 1)
        self.schedule_write()

    def remove_mode(self):
        row = self.mode_list.currentRow()
        if len(self.specs) <= 1:
            self.status.showMessage("a config needs at least one mode", 4000)
            return
        if 0 <= row < len(self.specs):
            # deliberately NO commit here: the editor shows the mode being
            # deleted, and committing it would overwrite its successor
            del self.specs[row]
            self.reload_list(select=max(0, row - 1))
            self.schedule_write()

    def dbus_set_mode(self, name):
        reply = self.daemon.call("SetMode", name)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            self.status.showMessage(f"daemon: {reply.errorMessage()}", 6000)

    def activate_mode(self):
        row = self.mode_list.currentRow()
        if 0 <= row < len(self.specs):
            self.dbus_set_mode(self.specs[row].get("name", ""))

    # -- persistence -------------------------------------------------------------
    def schedule_save(self):
        """Editor-originated change: commit the shown row, then write."""
        self.commit_current_row()
        self.schedule_write()

    def save(self):
        try:
            ModeSet.from_specs(self.specs)  # daemon's own validation
            names = [s.get("name") for s in self.specs]
            if len(set(names)) != len(names):
                raise ValueError("mode names must be unique")
        except (ValueError, TypeError) as ex:
            self.status.showMessage(f"not saved — {ex}", 8000)
            return
        text = config_mod.render_config(
            self.specs, self.settings,
            header=["# Managed by detent-config; hand-written comments are",
                    "# replaced on save. The daemon reloads automatically."])
        try:
            config_mod.write_atomic(self.config_path, text)
        except OSError as ex:
            self.status.showMessage(f"write failed: {ex}", 8000)
            return
        self._record_disk_state()
        self.refresh_tray_tint()  # current mode may have been recolored
        self.status.showMessage("saved — daemon reloads automatically", 3000)

    def flush_pending(self):
        """Write pending debounced edits NOW (quit/close must never lose
        the user's last change — get_spec reads live widget text, so even
        an un-editingFinished rename is captured)."""
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.commit_current_row()
            self.schedule_write()
            self._save_timer.stop()
            self.save()

    # -- external changes ---------------------------------------------------------
    def _record_disk_state(self):
        try:
            st = os.stat(self.config_path)
            self._disk_sig = (st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            self._disk_sig = None

    def check_external_change(self, _path=None):
        try:
            st = os.stat(self.config_path)
            sig = (st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            return
        if sig == self._disk_sig:
            return
        self._disk_sig = sig
        try:
            cfg = config_mod.load(self.config_path)
        except config_mod.ConfigError as ex:
            self.status.showMessage(
                f"config changed on disk but is invalid: {ex}", 8000)
            return
        dropped = self._save_timer.isActive()
        self._save_timer.stop()
        self.specs = cfg.specs
        self.settings = cfg.raw_settings
        self.led_mode.blockSignals(True)
        self.led_mode.setCurrentText(
            str(self.settings.get("led_feedback", "auto")))
        self.led_mode.blockSignals(False)
        self.reload_list(select=0)
        self.status.showMessage(
            "config changed on disk — reloaded"
            + (" (your unsaved edit was discarded)" if dropped else ""),
            6000)

    # -- daemon state ---------------------------------------------------------
    @pyqtSlot(str, int)
    def on_mode_changed(self, name, _index):
        self._current_daemon_mode = name
        self.active_label.setText(f"Active profile: {name}")
        self.status.showMessage(f"daemon mode: {name}", 3000)
        for i, spec in enumerate(self.specs):
            item = self.mode_list.item(i)
            if item is None:
                continue
            font = item.font()
            font.setBold(spec.get("name") == name)
            item.setFont(font)
        if self.tray:
            spec = next((s for s in self.specs if s.get("name") == name), {})
            self.tray.setIcon(color_icon(spec.get("rgb") or (128, 128, 128)))
            self.tray.setToolTip(f"Detent — {name}")

    def refresh_daemon_state(self):
        self.daemon = QDBusInterface(BUS, PATH, IFACE, QDBusConnection.sessionBus())
        if not self.daemon.isValid():
            self.status.showMessage(
                "daemon not reachable on org.detent — config still editable",
                8000)
            return
        props = QDBusInterface(BUS, PATH,
                               "org.freedesktop.DBus.Properties",
                               QDBusConnection.sessionBus())
        current = props.call("Get", "", "CurrentMode")
        args = current.arguments()
        if args:
            value = args[0]
            if hasattr(value, "variant"):
                value = value.variant()
            self.on_mode_changed(str(value), -1)

    def refresh_tray_tint(self):
        if self.tray and self._current_daemon_mode:
            spec = next((s for s in self.specs
                         if s.get("name") == self._current_daemon_mode), {})
            self.tray.setIcon(color_icon(spec.get("rgb") or (128, 128, 128)))

    def rebuild_tray_menu(self):
        self.tray_modes.clear()
        for spec in self.specs:
            name = spec.get("name", "?")
            self.tray_modes.addAction(
                color_icon(spec.get("rgb")), name,
                lambda checked=False, n=name: self.dbus_set_mode(n))
        self.refresh_tray_tint()

    def closeEvent(self, event):
        self.flush_pending()
        if self.tray is not None:
            self.hide()  # keep living in the tray; Quit is in its menu
            event.ignore()
        else:
            event.accept()


def main():
    parser = argparse.ArgumentParser(
        prog="detent-config", description="Graphical editor for Detent.")
    parser.add_argument("--config", metavar="PATH",
                        default=config_mod.default_path(),
                        help="config file (default: %(default)s)")
    parser.add_argument("--tray", action="store_true",
                        help="start minimized to the tray")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("detent-config")
    try:
        win = MainWindow(args.config)
    except config_mod.ConfigError as ex:
        QMessageBox.critical(None, "Detent", str(ex))
        return 1
    if win.tray is not None:
        app.setQuitOnLastWindowClosed(False)
    app.aboutToQuit.connect(win.flush_pending)
    win.resize(760, 480)
    if not (args.tray and win.tray is not None):
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
