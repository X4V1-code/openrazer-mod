"""Account-free Matter lighting and sequence playback for Aether bars."""
import math
import random
import colorsys
import json
import os
import time
from pathlib import Path

from PyQt6.QtCore import QProcess, QTimer, Qt, QSize, QLockFile
from PyQt6.QtGui import QColor, QIcon, QImage, QPixmap
from PIL import Image
from . import device_art
from PyQt6.QtWidgets import (QMessageBox, QColorDialog, QComboBox, QDialog, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QSlider, QVBoxLayout, QListWidget, QListWidgetItem, QWidget)


AETHER_TARGET = 'Razer Aether Light Bars'
RAINBOW = 'Spectrum'
WAVE = 'Wave'


def request_error(command, message):
    details = str(message.get('details', '')).lower()
    if command in ('parse_onboarding_payload', 'commission_with_code'):
        if 'checksum' in details:
            return 'The digits failed the Matter checksum. Check every digit or paste a fresh sharing code.'
        if command == 'parse_onboarding_payload':
            return 'Invalid Matter sharing code. Copy a new code from the app managing your bars.'
        if message.get('reason') == 'device-not-discovered' or 'no commissionable device' in details:
            return 'No matching bars advertised a pairing window. Open sharing on your phone and use the new code while the window is open.'
        return f'Pairing failed (Matter error {message["error_code"]}). Generate a new sharing code and try again.'
    return f'Matter request failed ({message["error_code"]}). Check the device connection.'


def endpoints(nodes):
    for node in nodes:
        attrs = node.get('attributes', {})
        name = str(attrs.get('0/40/3', ''))
        vendor = str(attrs.get('0/40/1', '')).lower()
        if 'bar' not in name.lower() or ('aether' not in name.lower() and 'razer' not in vendor):
            continue
        for path, clusters in attrs.items():
            if not path.endswith('/29/1') or 6 not in clusters or 8 not in clusters:
                continue
            endpoint = int(path.split('/')[0])
            features = attrs.get(f'{endpoint}/768/65532', 0)
            commands = attrs.get(f'{endpoint}/768/65529', [])
            if 6 in commands:
                features |= 1
            if 7 in commands:
                features |= 8
            label = f'{name} · {node["node_id"]}/{endpoint}'
            if not features & 9:
                label += ' (brightness playback)'
            yield label, (node['node_id'], endpoint, features)


def color_commands(rgb, level, features):
    """Scale RGB intensity separately from chromaticity."""
    red, green, blue = (v/255 for v in rgb)
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    brightness = round(254 * value * level / 100)
    if brightness == 0:
        return [(6, 'Off', {})]
    base = {'transitionTime': 0, 'optionsMask': 0, 'optionsOverride': 0}
    cmds = [(8, 'MoveToLevelWithOnOff', dict(base, level=brightness))]
    if features & 1:
        cmds.append((768, 'MoveToHueAndSaturation', dict(base, hue=round(hue*254), saturation=round(saturation*254))))
    elif features & 8:
        r, g, b = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in (red, green, blue)]
        x = .412456*r+.357576*g+.180438*b
        y = .212673*r+.715152*g+.072175*b
        z = .019334*r+.119192*g+.950304*b
        cmds.append((768, 'MoveToColor', dict(base, colorX=round(65535*x/(x+y+z)), colorY=round(65535*y/(x+y+z)))))
    return cmds


def sequence_colors(data):
    frames = []
    for frame in data['frames']:
        pixels = [QColor(color) for column in frame.values() for color in column.values()]
        if any(not p.isValid() for p in pixels):
            raise ValueError('The sequence contains an invalid color.')
        frames.append(tuple(round(sum(getattr(p, channel)() for p in pixels)/max(1,len(pixels)))
                            for channel in ('red','green','blue')))
    if not frames or data['fps'] <= 0:
        raise ValueError('Add frames and set a positive frame rate first.')
    return frames


class RazerHome(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Razer Home')
        self.resize(510, 240)
        self.ws = QProcess(self)
        self.ws.readyReadStandardOutput.connect(self.read_messages)
        self.ws.finished.connect(self.disconnected)
        self.ws.errorOccurred.connect(lambda *_: self.disconnected())
        self.pending = None
        self.off_requested = False
        self.control_lock = None
        self.control_node = None
        self.serial = 0
        self.frames = []
        self.playing = False
        self.ready = False
        self.rgb = (255,255,255)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.active_preset = None
        self.setObjectName("RazerHome")
        self.setStyleSheet("""
            QWidget#RazerHome {background:#151916;}
            QWidget#RazerHome QLabel {color:#e2e9e4;}
            QWidget#RazerHome QPushButton, QWidget#RazerHome QComboBox {
                background:#252c27; color:#e7eee8; border:1px solid #48574c; border-radius:5px;
                padding:5px 9px; min-height:19px;
            }
            QWidget#RazerHome QPushButton:hover {border-color:#63e88b;}
            QWidget#RazerHome QPushButton:disabled {color:#7f8981;}
            QPushButton#apply {background:#264d32; border-color:#5aa66d;}

            QListWidget {background:#171b19; border:1px solid #344039; border-radius:8px; padding:4px;}
            QListWidget::item {padding:9px; border-radius:5px;}
            QListWidget::item:selected {background:#21412c; color:#adffc4;}
            QLabel#hero {background:#0c0e0d; border:1px solid #3b8756; border-radius:8px;}
            QLabel#title {font-size:22px; font-weight:600;}
        """)
        shell = QHBoxLayout(self)
        sidebar = QVBoxLayout()
        shell.addLayout(sidebar,1)
        sidebar.addWidget(QLabel('Devices'))
        self.devices = QListWidget()
        self.devices.setMinimumWidth(226)
        self.devices.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.devices.setIconSize(QSize(64,64))
        sidebar.addWidget(self.devices)
        self.pair_box = QWidget()
        pair_layout = QVBoxLayout(self.pair_box)
        add = QPushButton('Add device')
        add.setCheckable(True)
        add.toggled.connect(self.pair_box.setVisible)
        sidebar.addWidget(add)
        sidebar.addWidget(self.pair_box)
        self.pair_box.hide()
        instructions = QLabel('Enter the temporary sharing code from your existing Matter app.')
        instructions.setWordWrap(True)
        pair_layout.addWidget(instructions)
        layout = QVBoxLayout()
        shell.addLayout(layout,3)
        self.heading = QLabel(AETHER_TARGET)
        self.heading.setObjectName('title')
        layout.addWidget(self.heading)
        original = QPixmap(str(Path(__file__).with_name('assets')/'aether-bars.webp'))
        self.product = device_art.bars() if original.isNull() else original.copy(295,10,610,490)
        self.product_icon = QIcon()
        for mode in QIcon.Mode:
            for state in QIcon.State:
                self.product_icon.addPixmap(self.product, mode, state)
        self.hero = QLabel()
        self.hero.setObjectName('hero')
        self.hero.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.still = self.product.scaled(420,270,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        self.hero.setPixmap(self.still)
        layout.addWidget(self.hero,1)
        self.wave_channels = None
        self.wave_clock = QTimer(self)
        self.wave_clock.setInterval(40)
        self.wave_clock.timeout.connect(self.draw_wave)
        layout.addWidget(QLabel("Lighting"))
        self.code = QLineEdit()
        self.code.setPlaceholderText('Matter pairing code')
        self.code.setEchoMode(QLineEdit.EchoMode.Password)
        row = QHBoxLayout()
        pair_layout.addLayout(row)
        row.addWidget(self.code)
        def button(row, name, fn):
            btn = QPushButton(name)
            btn.clicked.connect(fn)
            row.addWidget(btn)
            return btn
        self.show_code = QPushButton('Show code')
        self.show_code.setCheckable(True)
        self.show_code.toggled.connect(lambda shown: self.code.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password))
        row.addWidget(self.show_code)
        self.pair_btn = button(row, 'Pair', self.pair)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.bars = QComboBox()
        self.bars.currentIndexChanged.connect(self.selection_changed)
        self.bars.hide()
        self.devices.currentRowChanged.connect(self.bars.setCurrentIndex)
        self.refresh_btn = button(sidebar, 'Refresh devices', self.refresh)
        self.gain_btn = button(sidebar, 'Gain control', self.gain_control)
        self.release_btn = button(sidebar, 'Release control', self.release_control)
        self.remove_btn = button(sidebar, 'Remove device…', self.remove_device)
        self.level = QSlider(Qt.Orientation.Horizontal)
        self.level.setRange(0,100)
        self.level.setValue(100)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(QLabel('Brightness'))
        row.addWidget(self.level)
        self.level.sliderReleased.connect(self.apply_level)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.color_btn = button(row, 'Choose color', self.color)
        self.presets = QComboBox()
        self.presets.addItems([WAVE,'Static',RAINBOW,'Fire','Breathing'])
        row.insertWidget(0,self.presets,1)
        self.apply_btn = button(row, 'Apply', self.apply_preset)
        self.apply_btn.setObjectName('apply')
        row = QHBoxLayout()
        layout.addLayout(row)
        self.off_btn = button(row, 'Off', self.off)
        self.play_btn = button(row, 'Play sequence', self.play)
        self.stop_btn = button(row, 'Stop', self.stop)
        self.wave_direction = QComboBox()
        self.wave_direction.addItems(['Preview upward wave', 'Preview downward wave'])
        self.wave_direction.hide()
        layout.addWidget(self.wave_direction)
        self.wave_hint = QLabel('With the bars powered on, hold their power button until Upward Wave or Downward Wave appears, then release.')
        self.wave_hint.setWordWrap(True)
        self.wave_hint.hide()
        layout.addWidget(self.wave_hint)
        self.presets.currentTextChanged.connect(self.preset_selected)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.preset_selected(self.presets.currentText())
        self.update_controls()

    def open_home(self):
        self.activate_tab()

    def connect_home(self):
        if self.ws.state() == QProcess.ProcessState.NotRunning:
            self.status.setText('Connecting to the local Matter controller…')
            binary = Path.home()/'.local/share/polychromatic-matter/runtime/bin/node'
            self.ws.start(str(binary), [str(Path(__file__).with_name('matter_socket.cjs'))])
        elif self.ready and not self.pending and not self.playing:
            self.refresh()

    def selection_changed(self, *_):
        current = self.bars.currentData()
        if self.control_node is not None and (not current or current[0] != self.control_node):
            self.release_control()
        self.update_controls()

    def gain_control(self):
        target = self.bars.currentData()
        if not target or self.control_lock:
            return
        path = Path(os.environ['XDG_RUNTIME_DIR']) / f'polychromatic-aether-{target[0]}.lock'
        lock = QLockFile(str(path))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            self.status.setText('Release control in the other Polychromatic window first.')
            return
        self.control_lock = lock
        self.control_node = target[0]
        self.status.setText('Polychromatic has lighting control.')
        self.update_controls()

    def release_control(self):
        self.off_requested = False
        self.stop()
        if self.control_lock:
            self.control_lock.unlock()
        self.control_lock = self.control_node = None
        self.status.setText('Control released. Choose an effect in Gamer Room.')
        self.update_controls()

    def remove_device(self):
        target = self.bars.currentData()
        if not target:
            return
        result = QMessageBox.question(self, 'Remove device', 'Remove this device from Polychromatic? Adding it again requires a new Matter sharing code.',
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Cancel)
        if result == QMessageBox.StandardButton.Yes:
            self.release_control()
            self.rpc('remove_node', dict(node_id=target[0]), lambda _:self.refresh(), 60)

    def update_controls(self):
        free = self.ready and self.pending is None
        selected = self.bars.currentData() is not None
        self.gain_btn.setEnabled(free and selected and not self.control_lock)
        self.release_btn.setEnabled(bool(self.control_lock))
        self.remove_btn.setEnabled(free and selected)
        selected = selected and self.control_lock is not None
        for widget in (self.color_btn, self.level):
            widget.setEnabled(free and selected and not self.playing)
        self.off_btn.setEnabled(self.ready and selected and not self.off_requested)
        self.color_btn.setEnabled(free and selected and bool(self.bars.currentData()[2] & 9) and not self.playing)
        self.play_btn.setEnabled(free and selected and bool(self.frames) and not self.playing)
        self.apply_btn.setEnabled(free and selected and not self.playing)
        self.devices.setEnabled(free and not self.playing)
        self.play_btn.setVisible(bool(self.frames))
        self.stop_btn.setEnabled(self.playing)
        for widget in (self.pair_btn, self.refresh_btn,self.bars):
            widget.setEnabled(free and not self.playing)

    def disconnected(self, *_):
        self.ready = False
        self.off_requested = False
        self.release_control()
        self.pending = None
        self.status.setText('Local Matter controller disconnected. Reopen Razer Home to reconnect.')
        self.update_controls()

    def rpc(self, command, args, callback, timeout=15):
        self.serial += 1
        self.pending = (str(self.serial), callback, time.monotonic()+timeout, command)
        self.update_controls()
        self.ws.write(json.dumps(dict(message_id=str(self.serial), command=command, args=args)).encode()+b'\n')

    def read_messages(self):
        while self.ws.canReadLine():
            msg = json.loads(bytes(self.ws.readLine()))
            if 'message_id' not in msg:
                if not self.ready and 'schema_version' in msg:
                    self.ready = True
                    self.refresh()
                continue
            if not self.pending or msg['message_id'] != self.pending[0]:
                continue
            command = self.pending[3]
            callback = self.pending[1]
            self.pending = None
            if command in ('device_command', 'read_attribute') and not self.control_lock:
                self.update_controls()
                continue
            if self.off_requested:
                self.issue_off()
            elif 'error_code' in msg and msg['message_id'] == getattr(self, 'off_request_id', None):
                self.dim_to_zero()
            elif 'error_code' in msg:
                self.stop()
                self.status.setText(request_error(command, msg))
            else:
                callback(msg.get('result'))
            self.update_controls()

    def refresh(self):
        def listed(nodes):
            old = self.bars.currentData()
            self.bars.blockSignals(True)
            self.devices.clear()
            self.bars.clear()
            for label, value in endpoints(nodes):
                self.bars.addItem(label,value)
                item = QListWidgetItem(self.product_icon,label.split(' · ')[0])
                item.setToolTip(label)
                self.devices.addItem(item)

            if old and self.bars.findData(old) >= 0:
                self.bars.setCurrentIndex(self.bars.findData(old))
            self.bars.blockSignals(False)
            self.devices.setCurrentRow(self.bars.currentIndex())
            self.selection_changed()
            if self.bars.count():
                self.status.setText('Ready' if self.control_lock else 'Select Gain control to change the lighting.')
            else:
                self.status.setText('No paired Aether light bars found.')
        self.rpc('get_nodes', {}, listed)

    def pair(self):
        code = self.code.text().strip()
        if not code.startswith('MT:'):
            code = ''.join(code.split()).replace('-', '')
            if not (code.isascii() and code.isdigit() and len(code) in (11, 21)):
                self.status.setText('Enter an 11- or 21-digit Matter sharing code, or paste the Matter QR payload.')
                return
        self.show_code.setChecked(False)
        self.status.setText('Checking the sharing code…')

        def paired(_):
            self.code.clear()
            self.refresh()

        def validated(_):
            self.status.setText('Looking for the bars on Wi-Fi. Keep the sharing window open on your phone.')
            self.rpc('commission_with_code', dict(code=code, network_only=True, discovery_timeout_s=60),
                     paired, 240)

        self.rpc('parse_onboarding_payload', dict(code=code), validated)

    def send_commands(self, commands, finished):
        if not self.control_lock:
            return
        node, ep, _ = self.bars.currentData()
        def send(i):
            cluster, name, payload = commands[i]
            self.rpc('device_command', dict(node_id=node, endpoint_id=ep, cluster_id=cluster,
                     command_name=name, payload=payload), lambda _:send(i+1) if i+1 < len(commands) else finished())
        send(0)

    def color(self):
        col = QColorDialog.getColor(QColor(*self.rgb), self)
        if col.isValid():
            self.rgb = col.getRgb()[:3]
            self.send_commands(color_commands(self.rgb, self.level.value(), self.bars.currentData()[2]),
                               lambda:self.status.setText('Color applied'))

    def apply_level(self):
        if self.level.value() == 0:
            self.off()
            return
        self.send_commands([(8, 'MoveToLevelWithOnOff', dict(level=round(254*self.level.value()/100),
                            transitionTime=0,optionsMask=0,optionsOverride=0))], lambda:self.status.setText('Brightness applied'))

    def off(self):
        if not self.control_lock:
            return
        self.stop()
        self.off_requested = True
        if self.pending:
            self.status.setText('Turning bars off…')
            self.update_controls()
        else:
            self.issue_off()

    def issue_off(self):
        # The old request has now completed; discard its remaining animation
        # commands before powering off the endpoint.
        self.off_requested = False
        node, ep, _ = self.bars.currentData()
        path = f'{ep}/6/0'

        def verify(result):
            if result.get(path) in (False, 0):
                self.status.setText('Bars off')
                return
            self.dim_to_zero()

        def read_power():
            self.rpc('read_attribute', dict(node_id=node, attribute_path=path), verify)
            self.off_request_id = self.pending[0]

        self.rpc('device_command', dict(node_id=node, endpoint_id=ep, cluster_id=6,
                 command_name='Off', payload={}), lambda _:read_power())
        self.off_request_id = self.pending[0]

    def dim_to_zero(self):
        node, ep, _ = self.bars.currentData()
        power, level = f'{ep}/6/0', f'{ep}/8/0'

        def verified(values):
            if values.get(power) in (False, 0):
                self.status.setText('Bars off')
            elif values.get(level) == 0:
                self.status.setText('Brightness is zero')
            else:
                self.status.setText('The bars still report power on after the zero-brightness command.')

        def read_level():
            self.rpc('read_attribute', dict(node_id=node, attribute_path=[power, level]), verified)

        self.send_commands([(8, 'MoveToLevelWithOnOff', dict(level=0, transitionTime=0,
                            optionsMask=0, optionsOverride=0))], read_level)

    def choose_effect(self, data):
        self.open_home()
        self.stop()
        try:
            self.frames = sequence_colors(data)
            self.fps = data['fps']
            self.loop = data['loop']
            self.play_btn.setText('Play ' + data['name'])
        except (ValueError, KeyError, TypeError) as err:
            self.frames = []
            self.status.setText(str(err))
        self.update_controls()

    def draw_wave(self):
        if not self.hero.isVisible():
            return
        if self.wave_channels is None:
            image = self.still.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            pixels = image.constBits().asstring(image.sizeInBytes())
            photo = Image.frombytes('RGBA', (image.width(), image.height()), pixels)
            self.wave_channels = photo.convert('RGB').convert('HSV').split()
        hue, saturation, value = self.wave_channels
        phase = int((time.monotonic()-self.wave_start)*256/5)
        if self.wave_direction.currentIndex() == 1:
            phase = -phase
        shifted = hue.point([(n+phase)%256 for n in range(256)])
        rgb = Image.merge('HSV', (shifted,saturation,value)).convert('RGB')
        frame = QImage(rgb.tobytes(),rgb.width,rgb.height,3*rgb.width,QImage.Format.Format_RGB888)
        self.hero.setPixmap(QPixmap.fromImage(frame))

    def preset_selected(self, name):
        onboard = name == WAVE
        self.wave_direction.setVisible(onboard)
        if onboard:
            self.wave_start = time.monotonic()
            self.wave_clock.start()
        else:
            self.wave_clock.stop()
            self.hero.setPixmap(self.still)
        self.wave_hint.setVisible(onboard)
        self.apply_btn.setVisible(not onboard)
        if onboard:
            self.stop()
            self.status.setText('Use the power button on the bars to start Rainbow Wave.')

    def apply_preset(self):
        name = self.presets.currentText()
        if name == WAVE:
            self.preset_selected(name)
            return
        if name == 'Static':
            self.send_commands(color_commands(self.rgb,self.level.value(),self.bars.currentData()[2]),
                               lambda:self.status.setText('Static applied'))
            return
        self.play()
        self.active_preset = name
        self.status.setText(name)
        self.update_controls()

    def preset_color(self, seconds):
        if self.active_preset == RAINBOW:
            return tuple(round(255*v) for v in colorsys.hsv_to_rgb(seconds/10 % 1,1,1))
        if self.active_preset == 'Fire':
            heat = random.random()
            return (int(175+80*heat),int(30+105*heat),int(12*heat))
        gain = (1-math.cos(seconds*math.pi/2))/2
        return tuple(round(v*gain) for v in self.rgb)

    def play(self):
        self.active_preset = None
        self.playing = True
        self.started = time.monotonic()
        self.last_color = None
        self.status.setText('Playing sequence')
        self.update_controls()

    def stop(self, *_):
        self.playing = False
        self.active_preset = None
        self.update_controls()

    def tick(self):
        if self.pending:
            if time.monotonic() > self.pending[2]:
                self.pending = None
                self.stop()
                if self.off_requested:
                    self.issue_off()
                else:
                    self.status.setText('The Matter controller timed out. Refresh to check the device state.')
            return
        if not self.playing:
            return
        elapsed = time.monotonic()-self.started
        if self.active_preset:
            final = False
            rgb = self.preset_color(elapsed)
            if rgb is None:
                return
        else:
            index = int(elapsed*self.fps)
            final = not self.loop and index >= len(self.frames)-1
            rgb = self.frames[-1 if final else index % len(self.frames)]
        if final:
            self.stop()
        if rgb != self.last_color:
            self.last_color = rgb
            self.send_commands(color_commands(rgb,self.level.value(),self.bars.currentData()[2]),
                               lambda:None)
        if final:
            self.status.setText('Sequence finished')
        self.update_controls()
