# SPDX-License-Identifier: GPL-3.0-or-later
"""Integrated Qt assignments editor; execution is handled by Input Remapper."""
import copy
import uuid
import time
from pathlib import Path

import evdev
from evdev import ecodes as e
from inputremapper.utils import get_device_hash
from PyQt6.QtCore import Qt, QTimer, QSignalBlocker
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QPlainTextEdit,
    QMessageBox, QInputDialog, QCheckBox, QSplitter, QGroupBox, QDialog,
    QDialogButtonBox, QSpinBox, QCompleter, QListWidget, QListWidgetItem,
)
from .assignment_store import Store, discover, controls, validated_mapping, input_label, event_name


class CaptureDialog(QDialog):
    """Read only the selected device, only during an explicit capture window."""
    def __init__(self, group, macro=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Record macro' if macro else 'Capture a button, key or dial')
        self.setMinimumWidth(510)
        self.macro = macro
        self.inputs = None
        self.pending_shift = None
        self.output = ''
        self.capture_error = ''
        self.devices = []
        self.parts = []
        self.held = set()
        self.last_time = None
        self.start_time = time.monotonic() + 2
        layout = QVBoxLayout(self)
        self.message = QLabel('Starting in 2 seconds…')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addWidget(QLabel('Records the selected device and BlackWidow keyboard.' if macro
                                else 'Press one control, then Shift + Enter to save and close. Shift + Enter before capture skips it.'))
        layout.addWidget(QLabel('Input still reaches your desktop while recording.'))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if macro:
            self.stop_button = buttons.addButton('Stop recording', QDialogButtonBox.ButtonRole.ActionRole)
            self.stop_button.setAutoDefault(False)
            self.stop_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.stop_button.pressed.connect(self.finish_macro)
        else:
            self.save_input = buttons.addButton('Use input', QDialogButtonBox.ButtonRole.ActionRole)
            self.save_input.setAutoDefault(False)
            self.save_input.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.save_input.setEnabled(False)
            self.save_input.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        try:
            paths = list(group.paths)
            if macro:
                names = set(group.names)
                for other in discover():
                    if 'BlackWidow' in other.name or other.key == group.key:
                        paths.extend(other.paths)
                        names.update(other.names)
                forwarded = {f'input-remapper {name} forwarded' for name in names}
                for node in Path('/sys/class/input').glob('event*/device/name'):
                    if node.read_text().strip() in forwarded:
                        paths.append('/dev/input/' + node.parents[1].name)
            for path in dict.fromkeys(paths):
                dev = evdev.InputDevice(path)
                self.devices.append((dev, get_device_hash(dev)))
        except OSError:
            self.close_devices()
            raise RuntimeError('Cannot read this device. Reconnect it or check input permissions.')
        if not self.devices:
            raise RuntimeError('Device is disconnected. Refresh devices first.')
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(20)
        self.finished.connect(self.cleanup)

    def keyPressEvent(self, event):
        if self.macro:
            event.accept()
            return
        # Qt would otherwise reject Escape or activate Cancel on Return.
        event.accept()
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                and not event.isAutoRepeat()):
            if self.inputs:
                self.accept()
            else:
                self.reject()

    def close_devices(self):
        for dev, _ in self.devices:
            dev.close()
        self.devices = []

    def cleanup(self, *_):
        self.timer.stop()
        self.close_devices()

    def finish_macro(self):
        self.poll()
        if self.capture_error:
            return
        for name in sorted(self.held):
            self.parts.append(f'key_up({name})')
        self.held.clear()
        self.output = '.\n'.join(self.parts)
        if self.output:
            self.accept()
        else:
            self.reject()

    def poll(self):
        now = time.monotonic()
        if self.inputs:
            return
        ready = now >= self.start_time
        self.message.setText(('Recording…' if self.macro
                             else 'Listening… press a control on the selected device.') if ready
                             else f'Starting in {int(self.start_time-now)+1} seconds…')
        for dev, origin in self.devices:
            try:
                events = list(dev.read())
            except BlockingIOError:
                continue
            except OSError:
                self.capture_error = 'The device disconnected while listening.'
                self.reject()
                return
            if not ready:
                continue
            for event in events:
                if self.macro:
                    if event.type != e.EV_KEY or event.value not in (0, 1):
                        continue
                    if event.code == e.BTN_LEFT and self.stop_button.underMouse() and event.value == 1:
                        continue
                    name = event_name(event.type, event.code)
                    if event.value == 0 and name not in self.held:
                        continue
                    if event.value == 1 and name in self.held:
                        continue
                    stamp = event.timestamp()
                    if self.last_time is not None:
                        self.parts.append(f'wait({max(1, round((stamp-self.last_time)*1000))})')
                    self.last_time = stamp
                    self.parts.append(f'key_{"down" if event.value else "up"}({name})')
                    if event.value:
                        self.held.add(name)
                    else:
                        self.held.discard(name)
                    continue
                inp = {'type': event.type, 'code': event.code, 'origin_hash': origin}
                if event.type == e.EV_KEY and event.code in (e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT):
                    # A Shift tap is learnable; holding it to close is a shortcut.
                    if event.value == 1:
                        self.pending_shift = inp
                    if event.value != 0 or self.pending_shift != inp:
                        continue
                    self.pending_shift = None
                elif event.type == e.EV_KEY and event.value == 1:
                    if self.pending_shift and event.code in (e.KEY_ENTER, e.KEY_KPENTER):
                        self.reject()
                        return
                elif ((event.type == e.EV_REL and event.code in (e.REL_WHEEL, e.REL_HWHEEL))
                      or (event.type == e.EV_ABS and event.code == e.ABS_VOLUME)) and event.value:
                    inp['analog_threshold'] = 1 if event.value > 0 else -1
                else:
                    continue
                self.inputs = [inp]
                self.save_input.setEnabled(True)
                self.timer.stop()
                self.message.setText('Captured ' + input_label(self.inputs) + '. Press Shift + Enter to save and close.')
                return


from pathlib import Path
import json
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QStackedWidget, QToolButton, QTabWidget
from .device_canvas import DeviceCanvas, Control
from .key_groups import ORDER, category, populate_groups, populate_keys
from .macro_library import MacroLibrary, output_choices
from .assignment_store import atomic_json
from .tab_style import TAB_STYLESHEET


class AssignmentsTab(QWidget):
    def __init__(self,app):
        super().__init__();self.app=app;self.store=Store();self.library=MacroLibrary(self.store.root)
        self.groups=[];self.rows=[];self.loaded_key=None;self.loaded_profile='Default';self.current_control=None
        self.current_inputs=None;self.dirty=False;self.editor_dirty=False;self.initialized=False
        self.build_ui()
        self.status_timer=QTimer(self);self.status_timer.timeout.connect(self.update_status);self.status_timer.start(3000)

    def build_ui(self):
        self.setObjectName('AssignmentsTab')
        self.setStyleSheet(TAB_STYLESHEET)
        root=QVBoxLayout(self);root.setContentsMargins(22,16,22,16)
        self.pages=QStackedWidget();root.addWidget(self.pages)
        chooser=QWidget();cl=QVBoxLayout(chooser)
        title=QLabel('Your devices');title.setObjectName('pageTitle');cl.addWidget(title)
        subtitle=QLabel('Choose a device to customize its controls and profiles.')
        subtitle.setObjectName('mutedText');cl.addWidget(subtitle)
        cards=QHBoxLayout();self.cards={}
        for kind,name in [('mouse','Basilisk V3 Pro 35K'),('keyboard','BlackWidow V4 Pro')]:
            card=QToolButton();card.setText(name+'\nNot connected');card.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            card.setMinimumSize(300,280);card.setIconSize(QSize(400,220))
            canvas=DeviceCanvas();canvas.set_device(kind)
            im=QImage(480,250,QImage.Format.Format_ARGB32);im.fill(Qt.GlobalColor.transparent)
            painter=QPainter(im);canvas.scene().render(painter);painter.end();card.setIcon(QIcon(QPixmap.fromImage(im)));canvas.deleteLater()
            card.setStyleSheet('QToolButton { background:#101a14; color:#e6f5eb; border:1px solid #285e3b; border-radius:14px; padding:20px; font-size:16px; } QToolButton:hover {border:2px solid #63e88b; background:#17291d;} QToolButton:disabled {color:#75857a;}')
            card.clicked.connect(lambda checked=False,k=kind:self.open_device(k));cards.addWidget(card);self.cards[kind]=card
        cl.addStretch();cl.addLayout(cards);cl.addStretch()
        cl.addWidget(QLabel('Other peripherals'))
        other = QHBoxLayout()
        self.other_devices = QComboBox()
        self.other_devices.setPlaceholderText('No other input devices connected')
        other.addWidget(self.other_devices, 1)
        self.open_other = QPushButton('Learn and assign inputs')
        self.open_other.clicked.connect(self.open_peripheral)
        other.addWidget(self.open_other)
        cl.addLayout(other)
        refresh=QPushButton('Refresh devices');refresh.clicked.connect(self.refresh_devices);cl.addWidget(refresh)
        self.pages.addWidget(chooser)
        editor=QWidget();layout=QVBoxLayout(editor);layout.setContentsMargins(0,0,0,0)
        top=QHBoxLayout();back=QPushButton('← Devices');back.clicked.connect(self.go_back);top.addWidget(back)
        self.product_title=QLabel();self.product_title.setStyleSheet('font-size:19px;color:#63e88b;font-weight:bold;');top.addWidget(self.product_title,1)
        self.device=QComboBox();self.device.hide()
        self.profile=QComboBox();self.profile.setMinimumWidth(150);self.profile.currentTextChanged.connect(self.switch_profile);top.addWidget(self.profile)
        new=QPushButton('+ New profile');new.clicked.connect(self.new_profile);top.addWidget(new);layout.addLayout(top)
        self.autoload=QCheckBox('Apply this profile when the device connects');self.autoload.toggled.connect(self.mark_dirty);layout.addWidget(self.autoload)
        split=QSplitter();left=QWidget();ll=QVBoxLayout(left);ll.setContentsMargins(0,0,12,0)
        self.canvas=DeviceCanvas();self.canvas.selected.connect(self.choose_control);ll.addWidget(self.canvas,1)
        self.learn_button = QPushButton('+ Learn input')
        self.learn_button.clicked.connect(self.learn_input)
        self.learned = QListWidget()
        self.learned.itemClicked.connect(self.select_learned)
        self.learned.itemActivated.connect(self.select_learned)
        self.learn_button.hide()
        self.learned.hide()
        ll.addWidget(self.learn_button)
        ll.addWidget(self.learned, 1)
        self.control_search = QLineEdit()
        self.control_search.setPlaceholderText('Search for a key or button…')
        self.control_search.setClearButtonEnabled(True)
        self.control_search.textChanged.connect(lambda: self.filter_controls(self.control_category.currentText()))
        self.control_search.returnPressed.connect(self.select_search_result)
        self.control_picker = QComboBox()
        self.control_picker.activated.connect(self.select_control_result)
        self.control_category = QComboBox()
        self.control_category.setAccessibleName('Control category')
        self.control_category.currentTextChanged.connect(self.filter_controls)
        ll.addWidget(self.control_category)
        ll.addWidget(self.control_search)
        ll.addWidget(self.control_picker)
        split.addWidget(left)
        panel=QGroupBox('KEY MAPPING');panel.setObjectName('card');self.remap_panel=panel;panel.setMaximumWidth(280);panel.setEnabled(False);form=QVBoxLayout(panel);form.setSpacing(10)
        control_header=QHBoxLayout()
        self.selected_title=QLabel('Select a control');self.selected_title.setWordWrap(True);self.selected_title.setMinimumHeight(48);self.selected_title.setStyleSheet('font-size:18px;color:#63e88b;');control_header.addWidget(self.selected_title,1)
        self.capture_button=QPushButton('Identify');self.capture_button.setMaximumWidth(88);self.capture_button.clicked.connect(self.capture_input);control_header.addWidget(self.capture_button)
        form.addLayout(control_header)
        self.selected_hint=QLabel('Select a key or button on the device.');self.selected_hint.setObjectName('mutedText');self.selected_hint.setWordWrap(True);form.addWidget(self.selected_hint)
        self.action=QComboBox();self.action.addItems(['Key / mouse button','Shortcut','My macros','Disable','Advanced'])
        self.action.currentIndexChanged.connect(self.action_changed);form.addWidget(self.action)
        self.action_pages=QStackedWidget();self.action_pages.setMaximumHeight(55);form.addWidget(self.action_pages)
        self.key_output=QComboBox();self.key_output.setEditable(True);self.key_output.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        populate_keys(self.key_output, output_choices())
        self.key_count = self.key_output.count()
        self.key_output.completer().setFilterMode(Qt.MatchFlag.MatchContains);self.key_output.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.key_output.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.key_output.lineEdit().setPlaceholderText('Search keys, buttons or macros')
        self.key_output.lineEdit().textEdited.connect(self.mark_editor_dirty)
        self.key_output.activated.connect(self.select_output)
        self.action_pages.addWidget(self.key_output)
        self.shortcut=QComboBox()
        for label,code in [('Copy · Ctrl+C','hold_keys(KEY_LEFTCTRL,KEY_C)'),('Paste · Ctrl+V','hold_keys(KEY_LEFTCTRL,KEY_V)'),('Cut · Ctrl+X','hold_keys(KEY_LEFTCTRL,KEY_X)'),('Undo · Ctrl+Z','hold_keys(KEY_LEFTCTRL,KEY_Z)'),('Save · Ctrl+S','hold_keys(KEY_LEFTCTRL,KEY_S)'),('Select all · Ctrl+A','hold_keys(KEY_LEFTCTRL,KEY_A)'),('Switch window · Alt+Tab','hold_keys(KEY_LEFTALT,KEY_TAB)')]:self.shortcut.addItem(label,code)
        self.shortcut.activated.connect(self.mark_editor_dirty);self.action_pages.addWidget(self.shortcut)
        self.action_pages.addWidget(QWidget())
        form.addWidget(QLabel('My macros'))
        self.macro_choice = QComboBox()
        self.macro_choice.activated.connect(self.select_macro)
        form.addWidget(self.macro_choice)
        self.macro_link = QPushButton('Manage macros')
        self.macro_link.clicked.connect(self.open_macros)
        form.addWidget(self.macro_link)
        self.action_pages.addWidget(QLabel('This control will do nothing.'))
        self.output=QPlainTextEdit();self.output.setPlaceholderText('Advanced key or macro expression');self.output.setMaximumHeight(140)
        self.output.setStyleSheet('background:#172019;color:#e6f4eb;');self.output.textChanged.connect(self.mark_editor_dirty);self.action_pages.addWidget(self.output)
        form.addStretch()
        self.apply_assignment_button = QPushButton('Save and apply assignment')
        self.apply_assignment_button.setObjectName('primaryAction')
        self.apply_assignment_button.clicked.connect(self.apply_assignment)
        form.addWidget(self.apply_assignment_button)
        reset=QPushButton('Restore default and apply');reset.clicked.connect(self.remove_assignment);form.addWidget(reset)
        split.addWidget(panel);split.setSizes([900,260]);layout.addWidget(split,1)
        footer=QHBoxLayout();self.status=QLabel('No mappings active');self.status.setWordWrap(True);footer.addWidget(self.status,1)
        for title,fn in [('Save profile',self.save_profile),('Apply profile',self.apply_profile),('Stop',self.stop_profile)]:
            b=QPushButton(title);b.clicked.connect(fn);footer.addWidget(b)
        layout.addLayout(footer);self.pages.addWidget(editor)
        self.label=QLineEdit();self.label.hide() # Existing profile names remain preserved.


    @property
    def group(self):
        index=self.device.currentIndex();return self.groups[index] if 0<=index<len(self.groups) else None
    def error(self,err):QMessageBox.warning(self,'Assignments',str(err))
    def mark_dirty(self,*_):self.dirty=True;self.status.setText('Profile changes not saved')
    def mark_editor_dirty(self,*_):
        if self.current_control or self.current_inputs:self.editor_dirty=True;self.status.setText('Assignment not saved')
    def confirm_discard(self):
        if not (self.dirty or self.editor_dirty):return True
        return QMessageBox.question(self,'Unsaved changes','Discard unsaved changes?',QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Discard
    def set_tab(self):
        if self.app:self.app.tab_devices.set_title('Assignments')
        if not self.initialized:self.refresh_devices();self.initialized=True
        self.reload_macros();self.update_status()
    def refresh_devices(self):
        if not self.confirm_discard():return
        try:
            devices = discover()
            self.groups=[g for g in devices if 'BlackWidow V4 Pro' in g.name or 'Mouse Dock Pro' in g.name or 'Basilisk V3 Pro' in g.name]
            self.other_devices.clear()
            for group in devices:
                if group not in self.groups and group.paths:
                    self.other_devices.addItem(group.name, group)
            self.open_other.setEnabled(bool(self.other_devices.count()))
            self.other_devices.setCurrentIndex(0)
            self.device.blockSignals(True);self.device.clear()
            for g in self.groups:self.device.addItem(g.name,g.key)
            self.device.blockSignals(False)
            for kind,card in self.cards.items():
                online=any(('BlackWidow' in g.name)==(kind=='keyboard') for g in self.groups)
                card.setEnabled(online);card.setText(('BlackWidow V4 Pro' if kind=='keyboard' else 'Basilisk V3 Pro 35K')+'\n'+('Connected' if online else 'Not connected'))
            self.dirty=False;self.editor_dirty=False
        except Exception as err:self.error(err)
    def open_device(self,kind):
        if not self.confirm_discard():return
        models = ('BlackWidow V4 Pro',) if kind == 'keyboard' else ('Mouse Dock Pro', 'Basilisk V3 Pro')
        index = next((i for i, group in enumerate(self.groups) if any(model in group.name for model in models)), None)
        if index is None:return
        self.device.setCurrentIndex(index);self.loaded_key=self.group.key
        self.show_trainer(False)
        self.canvas.set_device(kind)
        self.control_picker.clear()
        groups = {name: [] for name in (ORDER if kind == 'keyboard' else
                                      ('Primary buttons', 'Scroll wheel', 'Thumb buttons', 'Device settings'))}
        for item in self.canvas.items_by_id.values():
            control = item.control
            if kind == 'keyboard':
                symbol = event_name(control.type, control.code) if control.code is not None else ''
                group = category(control.name, symbol)
                if control.physical_id == 118:
                    group = 'Media and volume'
            elif control.id in ('left', 'right'):
                group = 'Primary buttons'
            elif control.id in ('middle', 'wheel_up', 'wheel_down', 'tilt_left', 'tilt_right', 'wheel_mode'):
                group = 'Scroll wheel'
            elif control.id in ('back', 'forward', 'clutch'):
                group = 'Thumb buttons'
            else:
                group = 'Device settings'
            groups[group].append((control.name, control.id))
        self.control_groups = {name: entries for name, entries in groups.items() if entries}
        with QSignalBlocker(self.control_category):
            self.control_category.clear()
            self.control_category.addItems(['All controls', *self.control_groups])
        self.control_search.clear()
        self.filter_controls('All controls')
        self.product_title.setText('BlackWidow V4 Pro' if kind=='keyboard' else 'Basilisk V3 Pro 35K')
        self.open_profiles()

    def show_trainer(self, enabled):
        for widget in (self.canvas, self.control_picker, self.control_category, self.control_search):
            widget.setVisible(not enabled)
        self.learn_button.setVisible(enabled)
        self.learned.setVisible(enabled)

    def open_peripheral(self):
        group = self.other_devices.currentData()
        if not group or not self.confirm_discard():
            return
        index = self.device.findData(group.key)
        if index < 0:
            index = len(self.groups)
            self.groups.append(group)
            self.device.addItem(group.name, group.key)
        self.device.setCurrentIndex(index)
        self.loaded_key = group.key
        self.product_title.setText(group.name)
        self.show_trainer(True)
        self.open_profiles()

    def select_learned(self, item):
        control = item.data(Qt.ItemDataRole.UserRole)
        if control != self.current_control:
            self.choose_control(control)

    def learn_input(self):
        if not self.confirm_discard():
            return
        try:
            if self.store.state(self.group) in ('RUNNING', 'STARTING'):
                if QMessageBox.question(self, 'Pause remapping', 'Stop mappings to learn inputs? Click Apply profile to resume afterward.') != QMessageBox.StandardButton.Yes:
                    return
                self.store.stop(self.group)
            dialog = CaptureDialog(self.group, False, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                if dialog.capture_error:
                    self.error(dialog.capture_error)
                return
            data = self.calibration()
            device = data.setdefault(self.group.key, {})
            names = device.setdefault('_learned_names', {})
            existing = next((key for key in names if device.get(key) == dialog.inputs), None)
            name, ok = QInputDialog.getText(self, 'Learn input', 'Control name',
                                            text=names.get(existing, input_label(dialog.inputs)))
            if not ok or not name.strip():
                return
            key = existing or uuid.uuid4().hex
            names[key] = name.strip()
            device[key] = dialog.inputs
            atomic_json(self.calibration_path(), data)
            self.editor_dirty = False
            self.refresh_assignment_markers()
            for index in range(self.learned.count()):
                item = self.learned.item(index)
                if item.data(Qt.ItemDataRole.UserRole).id == key:
                    self.learned.setCurrentItem(item)
                    self.choose_control(item.data(Qt.ItemDataRole.UserRole))
                    break
        except Exception as err:
            self.error(err)

    def open_profiles(self):
        self.profile.blockSignals(True);self.profile.clear();self.profile.addItems(self.store.profiles(self.group.name));self.profile.blockSignals(False)
        self.load_profile();self.pages.setCurrentIndex(1);QTimer.singleShot(0,self.canvas.fit)
    def go_back(self):
        if self.confirm_discard():self.dirty=False;self.editor_dirty=False;self.pages.setCurrentIndex(0)
    def switch_profile(self,*_):
        if not self.confirm_discard():
            self.profile.blockSignals(True);self.profile.setCurrentText(self.loaded_profile);self.profile.blockSignals(False);return
        self.load_profile()
    def load_profile(self):
        if not self.group:return
        try:
            self.rows=self.store.load(self.group.name,self.profile.currentText());self.loaded_profile=self.profile.currentText()
            self.autoload.blockSignals(True);self.autoload.setChecked(self.store.autoloaded(self.group.key,self.loaded_profile));self.autoload.blockSignals(False)
            self.dirty=False;self.editor_dirty=False;self.current_control=None;self.current_inputs=None
            self.control_picker.setCurrentIndex(-1)
            for item in self.canvas.items_by_id.values():
                item.selected = False
                item.update()
            self.selected_title.setText('Select a control');self.remap_panel.setEnabled(False);self.label.clear();self.refresh_assignment_markers();self.reload_macros()
        except Exception as err:self.error(err)
    def new_profile(self):
        if not self.group or not self.confirm_discard():return
        name,ok=QInputDialog.getText(self,'New profile','Name:')
        if not ok:return
        try:
            if self.store.path(self.group.name,name).exists():raise ValueError('That profile already exists.')
            self.store.save(self.group.name,name,[]);self.dirty=False;self.editor_dirty=False;self.profile.addItem(name);self.profile.setCurrentText(name)
        except Exception as err:self.error(err)
    def calibration_path(self):return self.store.root/'polychromatic-controls.json'
    def calibration(self):return json.loads(self.calibration_path().read_text()) if self.calibration_path().exists() else {}
    def is_main_keyboard_key(self,control):
        return ('BlackWidow' in self.group.name and control.type==e.EV_KEY and
                control.code is not None and control.code<e.KEY_F13 and
                control.id not in ('volume_up','volume_down'))
    def filter_controls(self, category_name):
        groups = self.control_groups
        if category_name in groups:
            groups = {category_name: groups[category_name]}
        query = self.control_search.text().strip().casefold()
        if query:
            groups = {name: [(label, value) for label, value in entries if query in label.casefold()]
                      for name, entries in groups.items()}
        self.control_picker.clear()
        populate_groups(self.control_picker, groups)
        self.control_picker.setPlaceholderText('No matching controls' if not self.control_picker.count()
                                               else 'Choose a matching control' if query else 'Choose a control')
        self.control_picker.setCurrentIndex(-1)

    def select_control_result(self, index):
        item = self.canvas.items_by_id.get(self.control_picker.itemData(index))
        if item:
            self.canvas.choose(item.control)

    def select_search_result(self):
        query = self.control_search.text().strip().casefold()
        matches = [i for i in range(self.control_picker.count()) if self.control_picker.itemData(i)]
        for i in matches:
            if self.control_picker.itemText(i).casefold() == query:
                self.select_control_result(i)
                return
        if len(matches) == 1:
            self.select_control_result(matches[0])
        elif matches:
            self.control_picker.showPopup()

    def choose_control(self,control):
        if self.editor_dirty and not self.confirm_discard():
            if not self.learned.isHidden():
                for index in range(self.learned.count()):
                    if self.learned.item(index).data(Qt.ItemDataRole.UserRole) == self.current_control:
                        self.learned.setCurrentRow(index)
                return
            if self.current_control:
                with QSignalBlocker(self.canvas):
                    self.canvas.choose(self.current_control)
                self.control_picker.setCurrentIndex(self.control_picker.findData(self.current_control.id))
            return
        self.remap_panel.setEnabled(True)
        if self.learned.isHidden() and self.control_picker.findData(control.id) < 0:
            self.control_search.clear()
            self.control_category.setCurrentText('All controls')
        self.current_control=control;self.editor_dirty=False;self.current_inputs=None
        self.control_picker.setCurrentIndex(self.control_picker.findData(control.id))
        self.label.setText(control.name);self.selected_title.setText(control.name)
        existing=next((r for r in self.rows if r.get('_control_id')==control.id),None)
        if existing is None and control.code is not None:
            existing=next((r for r in self.rows if len(r['input_combination'])==1 and r['input_combination'][0]['code']==control.code and r['input_combination'][0]['type']==control.type and r['input_combination'][0].get('analog_threshold')==control.direction),None)
        calibration = self.calibration().get(self.group.key, {})
        calibrated = calibration.get(control.id)
        if existing:
            self.load_assignment(existing)
        else:
            self.action.setCurrentIndex(0)
            symbol = event_name(control.type, control.code) if control.code is not None else None
            self.key_output.setCurrentIndex(self.key_output.findData(symbol))

        if calibrated:
            self.current_inputs = calibrated
        elif not existing and control.code is not None:
            inp = {'type': control.type, 'code': control.code}
            if control.direction is not None:
                inp['analog_threshold'] = control.direction
            # Backend resolves device interfaces when it writes the native preset.
            # A previous explicit keyboard capture also works for other ordinary keys.
            if self.is_main_keyboard_key(control) and calibration.get('_keyboard_origin_hash'):
                inp['origin_hash'] = calibration['_keyboard_origin_hash']
            self.current_inputs = [inp]

        self.selected_hint.setText('Click Identify, then press this control on your device.')
        self.selected_hint.setVisible(not self.current_inputs)
        self.capture_button.setText('Re-identify' if self.current_inputs else 'Identify')
        self.editor_dirty=False
    def reload_macros(self):
        selected = self.macro_choice.currentData()
        macros = sorted(self.library.all().items(), key=lambda pair: pair[1]['name'].casefold())
        entries = [(macro['name'], macro_id) for macro_id, macro in macros]
        with QSignalBlocker(self.macro_choice), QSignalBlocker(self.key_output):
            self.macro_choice.clear()
            self.macro_choice.setPlaceholderText('Choose a saved macro' if entries else 'No saved macros')
            self.macro_choice.setEnabled(bool(entries))
            for name, macro_id in entries:
                self.macro_choice.addItem(name, macro_id)
            if self.action.currentIndex() == 2:
                self.macro_choice.setCurrentIndex(self.macro_choice.findData(selected))
            while self.key_output.count() > self.key_count:
                self.key_output.removeItem(self.key_output.count() - 1)
            populate_groups(self.key_output, {'My macros': entries})

    def select_macro(self, index):
        self.action.setCurrentIndex(2)
        self.macro_choice.setCurrentIndex(index)
        self.mark_editor_dirty()

    def select_output(self, index):
        if index >= self.key_count:
            macro_id = self.key_output.itemData(index)
            self.select_macro(self.macro_choice.findData(macro_id))
        else:
            self.mark_editor_dirty()

    def action_changed(self, index):
        self.action_pages.setVisible(index != 2)
        self.action_pages.setMaximumHeight(160 if index == 4 else 55)
        self.action_pages.setCurrentIndex(index)
        if index == 2:
            if self.macro_choice.currentIndex() < 0:
                self.macro_choice.setCurrentIndex(0)
        else:
            self.macro_choice.setCurrentIndex(-1)
            if self.key_output.currentIndex() >= self.key_count:
                self.key_output.setCurrentIndex(-1)
        self.mark_editor_dirty()

    def assignment_output(self):
        kind=self.action.currentIndex()
        if kind==0:
            index=self.key_output.findText(self.key_output.currentText(),Qt.MatchFlag.MatchFixedString)
            if index<0 or not self.key_output.itemData(index):raise ValueError('Choose a key from the results.')
            if index >= self.key_count:
                self.select_output(index)
                return self.library.resolve(self.macro_choice.currentData())
            return self.key_output.itemData(index)
        if kind==1:return self.shortcut.currentData()
        if kind==2:
            if not self.macro_choice.currentData():raise ValueError('Create a macro in the Macros section first.')
            return self.library.resolve(self.macro_choice.currentData())
        if kind==3:return 'disable'
        return self.output.toPlainText()
    def load_assignment(self,row):
        self.current_inputs=row['input_combination'];self.label.setText(row.get('name',''))
        if row.get('_macro_id'):
            self.action.setCurrentIndex(2);self.macro_choice.setCurrentIndex(self.macro_choice.findData(row['_macro_id']))
        elif row['output_symbol']=='disable':self.action.setCurrentIndex(3)
        elif self.key_output.findData(row['output_symbol'])>=0:self.action.setCurrentIndex(0);self.key_output.setCurrentIndex(self.key_output.findData(row['output_symbol']))
        elif self.shortcut.findData(row['output_symbol'])>=0:self.action.setCurrentIndex(1);self.shortcut.setCurrentIndex(self.shortcut.findData(row['output_symbol']))
        else:self.action.setCurrentIndex(4);self.output.setPlainText(row['output_symbol'])
        self.editor_dirty=False
    def refresh_assignment_markers(self):
        assigned = {row.get('_control_id') for row in self.rows}
        if self.learned.isHidden():
            self.canvas.mark_assigned(assigned)
            return
        self.learned.clear()
        names = self.calibration().get(self.group.key, {}).get('_learned_names', {})
        for key, name in names.items():
            item = QListWidgetItem(name + ('   ✓' if key in assigned else ''))
            item.setData(Qt.ItemDataRole.UserRole, Control(key, name, name, (0, 0, 0, 0)))
            self.learned.addItem(item)
            if self.current_control and self.current_control.id == key:
                self.learned.setCurrentItem(item)

    def save_assignment(self):
        if not self.group:return False
        try:
            if not self.current_inputs:raise ValueError('Click a control on the product, then identify it if prompted.')
            output=self.assignment_output();row=validated_mapping(self.current_inputs,output,self.label.text())
            if self.current_control:row['_control_id']=self.current_control.id
            if self.action.currentIndex()==2:row['_macro_id']=self.macro_choice.currentData()
            index=next((i for i,r in enumerate(self.rows) if (row.get('_control_id') and r.get('_control_id')==row['_control_id']) or self.store.mapping_key(r)==self.store.mapping_key(row)),None)
            updated=copy.deepcopy(self.rows)
            if index is None:updated.append(row)
            else:updated[index]=row
            self.rows = self.store.save_for_device(self.group, self.profile.currentText(), updated)
            self.editor_dirty = False
            self.refresh_assignment_markers()
            self.status.setText('Assignment saved.')
            return True
        except Exception as err:self.error(err);return False
    def apply_assignment(self):
        if self.save_assignment() and self.save_autoload():
            self.activate_profile()

    def remove_assignment(self):
        if not self.current_inputs:return
        try:
            updated=[r for r in self.rows if not ((self.current_control and r.get('_control_id')==self.current_control.id) or self.store.mapping_key(r)==json.dumps(self.current_inputs,sort_keys=True))]
            if len(updated) == len(self.rows):
                return
            self.rows = self.store.save_for_device(self.group, self.profile.currentText(), updated)
            self.editor_dirty = False
            if not self.rows:
                self.autoload.setChecked(False)
            self.refresh_assignment_markers()
            if self.save_autoload():
                self.activate_profile()
        except Exception as err:self.error(err)
    def save_profile(self):
        if not self.group:return False
        if self.editor_dirty:
            if not self.save_assignment():
                return False
        else:
            try:
                self.rows = self.store.save_for_device(self.group, self.profile.currentText(), self.rows)
            except Exception as err:
                self.error(err)
                return False
        return self.save_autoload()

    def save_autoload(self):
        try:
            if self.autoload.isChecked() and not self.rows:
                raise ValueError('Add an assignment before enabling autoload.')
            self.store.set_autoload(self.group.key, self.profile.currentText(), self.autoload.isChecked())
            self.dirty = False
            return True
        except Exception as err:self.error(err);return False
    def apply_profile(self):
        if self.save_profile():
            self.activate_profile()

    def activate_profile(self):
        try:
            if self.rows:
                self.store.apply(self.group, self.profile.currentText())
                self.rows = self.store.load(self.group.name, self.profile.currentText())
                self.refresh_assignment_markers()
                self.status.setText('Starting profile…')
            else:
                self.store.stop(self.group)
                self.status.setText('No assignments in this profile. Device mappings stopped.')
            QTimer.singleShot(600,self.update_status)
        except Exception as err:self.error(err)
    def stop_profile(self):
        if self.group:
            try:self.store.stop(self.group);self.status.setText('Stopped — normal input restored.')
            except Exception as err:self.error(err)
    def update_status(self):
        if not self.isVisible() or self.pages.currentIndex() != 1 or not self.group or self.dirty or self.editor_dirty:
            return
        try:
            state = self.store.state(self.group)
            messages = {
                'RUNNING': 'Remapper running on this device',
                'STOPPED': 'Device mappings stopped',
                'UNKNOWN': 'No mappings active',
                'STARTING': 'Starting profile…',
                'NO_GRAB': 'Cannot take control of the device. Reconnect it and apply again.',
                'FAILED': 'Remapping failed. Check the device connection and apply again.',
                'UPGRADE_EVDEV': 'Remapping failed. Input Remapper requires a newer evdev.',
            }
            self.status.setText(messages.get(state, f'Remapper reported {state}'))
        except Exception:self.status.setText('Input Remapper service unavailable')
    def capture_input(self):
        if not self.current_control or not self.group:return
        try:
            if self.store.state(self.group) in ('RUNNING','STARTING'):raise ValueError('Stop mappings before identifying a control.')
            dialog=CaptureDialog(self.group,False,self)
            if dialog.exec()!=QDialog.DialogCode.Accepted:
                if dialog.capture_error:self.error(dialog.capture_error)
                return
            data=self.calibration();device_calibration=data.setdefault(self.group.key,{})
            device_calibration[self.current_control.id]=dialog.inputs
            if self.is_main_keyboard_key(self.current_control):
                device_calibration['_keyboard_origin_hash']=dialog.inputs[0].get('origin_hash')
            atomic_json(self.calibration_path(),data)
            self.current_inputs=dialog.inputs;self.selected_hint.setVisible(False);self.editor_dirty=True
        except Exception as err:self.error(err)
    def open_macros(self):
        if self.app:self.app.main_window.findChild(QTabWidget,'MainTabWidget').setCurrentIndex(3)
