# SPDX-License-Identifier: GPL-3.0-or-later
"""Scalable, interactive top-down device drawings. Geometry is in logical units."""
from dataclasses import dataclass
import time
from . import device_art
from .photo_lighting import PhotoLighting
from PyQt6.QtCore import QTimer
import json
from pathlib import Path
from PyQt6.QtSvgWidgets import QGraphicsSvgItem
from PyQt6.QtCore import Qt, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QPen, QBrush, QPainter, QPainterPath, QFont, QPixmap
from PyQt6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsObject, QGraphicsItem, QGraphicsPixmapItem
from evdev import ecodes as e

GREEN = QColor('#63e88b')

@dataclass
class Control:
    id: str
    name: str
    legend: str
    rect: tuple
    code: int | None = None
    type: int = e.EV_KEY
    direction: int | None = None
    round: bool = False
    physical_id: int | None = None
    overlay: bool = False


def keyboard_controls():
    """Use photo coordinates for hit areas and the physical inventory for names."""
    inventory = json.loads(Path(__file__).with_name('keyboard-controls.json').read_text())
    controls = []

    def key(number, rect, legend='', round=False):
        row = inventory[number - 1]
        code = getattr(e, row['symbol']) if row['symbol'] else None
        name = row['name'] + (' — Press' if number == 117 else '')
        controls.append(Control(str(code), name, legend, rect, code,
                                round=round, physical_id=number, overlay=not legend))

    def key_row(numbers, centers, y_left, slope=0, widths=None, height=40):
        # The product is photographed from slightly above the front edge.
        for i, (number, x) in enumerate(zip(numbers, centers, strict=True)):
            width = widths[i] if widths else 43
            y = y_left + (x - centers[0]) * slope
            key(number, (x - width / 2, y, width, height))

    key(117, (182, 260, 52, 58), round=True)
    key(1, (244, 265, 41, 49))
    key_row(range(2, 14), [362,410,458,505,576,623,669,716,786,832,878,924],
            265, .022, height=49)
    key_row(range(14, 17), [975,1023,1069], 281, .02, height=43)
    key_row(range(17, 31), [265,313,361,409,456,504,551,598,645,690,737,786,830,899],
            325, .021, [43]*13+[82])
    key_row(range(31, 45), [278,340,387,435,483,530,578,625,672,720,766,813,860,913],
            374, .018, [62]+[43]*12+[57])
    key_row(range(45, 58), [286,354,402,449,497,544,592,639,685,731,778,825,898],
            422, .015, [78]+[43]*11+[93])
    key_row(range(58, 70), [296,378,427,476,523,570,618,665,713,759,805,889],
            469, .012, [98]+[43]*10+[111])
    key_row(range(70, 78), [273,337,398,575,752,812,872,929],
            516, .010, [55,52,53,277,54,49,50,51])
    key_row(range(78, 81), [980,1025,1070], 339, .018)
    key_row(range(81, 84), [981,1027,1072], 386, .014)
    key(84, (1009, 472, 43, 41))
    key_row(range(85, 88), [987,1035,1080], 520, .008)
    key_row(range(88, 92), [1122,1167,1212,1256], 342, .018)
    key_row(range(92, 95), [1125,1170,1215], 390, .015)
    key_row(range(95, 98), [1126,1172,1217], 436, .014)
    key_row(range(98, 101), [1129,1175,1220], 482, .009)
    key(101, (1109, 528, 87, 37))
    key(102, (1201, 528, 41, 38))
    key(103, (1238, 389, 40, 87))
    key(104, (1246, 480, 39, 87))
    for i in range(5):
        key(109 - i, (185, 325 + 46.8*i, 46, 42))
    for i in range(3):
        key(110 + i, (47, 365 + 63*i, 75, 32), f'Side {i + 1}')
    for i, x in enumerate((1110, 1154, 1199, 1242)):
        key(113 + i, (x - 19, 302 + i, 37, 36), round=True)

    for identifier, name, legend, x, direction in (
        ('command_ccw', 'Counterclockwise', 'Turn left', 111, -1),
        ('command_cw', 'Clockwise', 'Turn right', 218, 1),
    ):
        controls.append(Control(identifier, 'Razer Command Dial — ' + name, legend,
                                (x, 200, 93, 32), e.REL_HWHEEL, e.EV_REL, direction,
                                physical_id=117))
    for identifier, direction, y, code in (
        ('volume_up', 'Up', 264, e.KEY_VOLUMEUP),
        ('volume_down', 'Down', 281, e.KEY_VOLUMEDOWN),
    ):
        controls.append(Control(identifier, 'Multifunction Roller — ' + direction, '▲' if direction == 'Up' else '▼',
                                (1095, y, 156, 17), code, physical_id=118, overlay=True))
    return controls


def draw_blackwidow(scene, controls):
    """Clip the product photo to the keyboard and outline the physical chassis."""
    source = Path(__file__).with_name('assets') / 'blackwidow-v4-pro.jpg'
    shell = QPainterPath()
    shell.moveTo(160, 249)
    shell.lineTo(1277, 270)
    shell.lineTo(1317, 784)
    shell.quadTo(1318, 793, 1308, 794)
    shell.lineTo(173, 801)
    shell.quadTo(162, 801, 162, 792)
    shell.lineTo(158, 263)
    shell.closeSubpath()
    clip = scene.addPath(shell, QPen(Qt.PenStyle.NoPen))
    clip.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape)
    image = QPixmap(str(source))
    photo = QGraphicsPixmapItem(device_art.keyboard(controls) if image.isNull() else image, clip)
    photo.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
    scene.addPath(shell, QPen(GREEN, 2))
    for x1, y1, x2, y2 in (
        (158, 232, 193, 264), (265, 232, 222, 265),
        (122, 381, 158, 370), (122, 444, 159, 437), (122, 507, 160, 505),
    ):
        scene.addLine(x1, y1, x2, y2, QPen(GREEN, 1.2))
    scene.setSceneRect(33, 187, 1300, 627)
    return photo


def mouse_controls():
    # Side controls use callouts because they are partly hidden in a top-down view.
    return [Control('left','Left click','Left',(443,66,67,120),e.BTN_LEFT,overlay=True),
            Control('right','Right click','Right',(573,68,65,117),e.BTN_RIGHT,overlay=True),
            Control('middle','Wheel press','●',(526,137,34,30),e.BTN_MIDDLE,overlay=True),
            Control('wheel_up','Scroll up','↑',(526,106,34,28),e.REL_WHEEL,e.EV_REL,1,overlay=True),
            Control('wheel_down','Scroll down','↓',(526,169,34,26),e.REL_WHEEL,e.EV_REL,-1,overlay=True),
            Control('tilt_left','Wheel tilt left','←',(498,157,28,28),e.REL_HWHEEL,e.EV_REL,-1),
            Control('tilt_right','Wheel tilt right','→',(566,157,28,28),e.REL_HWHEEL,e.EV_REL,1),
            Control('wheel_mode','Scroll mode','Scroll mode',(716,225,150,34)),
            Control('dpi','DPI button','DPI',(716,273,150,34)),
            Control('forward','Forward','Forward',(176,218,138,36),e.BTN_EXTRA),
            Control('back','Back','Back',(176,268,138,36),e.BTN_SIDE),
            Control('clutch','Thumb clutch','Thumb clutch',(176,318,138,36)),
            Control('profile','Underside profile','Profile · underside',(716,375,154,36))]



class ControlItem(QGraphicsObject):
    clicked=pyqtSignal(object)
    def __init__(self, control, keyboard=False):
        super().__init__(); self.control=control; self.keyboard=keyboard; self.selected=False; self.assigned=False; self.hover=False
        x,y,w,h=control.rect; self.setPos(x,y); self.rect=QRectF(0,0,w,h)
        self.setAcceptHoverEvents(True); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(control.name)
    def boundingRect(self): return self.rect.adjusted(-2,-2,2,2)
    def shape(self):
        path = QPainterPath()
        if self.control.round: path.addEllipse(self.rect)
        else: path.addRect(self.rect)
        return path
    def paint(self,painter,option,widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.keyboard and self.control.overlay:
            if self.selected or self.hover:
                painter.setPen(QPen(GREEN, 2))
                painter.setBrush(QColor(50, 240, 110, 64 if self.selected else 36))
                if self.control.round:
                    painter.drawEllipse(self.rect)
                else:
                    painter.drawRoundedRect(self.rect, 4, 4)
            if self.control.legend:
                painter.setPen(QColor('#bfebce'))
                painter.setFont(QFont('Sans Serif', 9))
                painter.drawText(self.rect, Qt.AlignmentFlag.AlignCenter, self.control.legend)
            if self.assigned:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(GREEN)
                painter.drawEllipse(QRectF(self.rect.width()-8, 3, 5, 5))
            return
        painter.setPen(QPen(GREEN if self.selected or self.hover else QColor('#34704b'),2 if self.selected else 1))
        painter.setBrush(QColor('#214531' if self.selected else '#1d2c23' if self.hover else '#121a16'))
        if self.control.overlay and not (self.selected or self.hover):painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.control.round: painter.drawEllipse(self.rect)
        else: painter.drawRoundedRect(self.rect,5,5)
        painter.setPen(QColor('#e4f4e9')); font=QFont('Sans Serif',10 if self.rect.width()>45 else 9);painter.setFont(font)
        painter.drawText(self.rect.adjusted(2,1,-2,-1),Qt.AlignmentFlag.AlignCenter,self.control.legend)
        if self.assigned:
            painter.setBrush(GREEN);painter.setPen(Qt.PenStyle.NoPen);painter.drawEllipse(QRectF(self.rect.width()-8,3,4,4))
    def hoverEnterEvent(self,event): self.hover=True;self.update()
    def hoverLeaveEvent(self,event): self.hover=False;self.update()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton: self.clicked.emit(self.control)


class DeviceCanvas(QGraphicsView):
    selected=pyqtSignal(object)
    def __init__(self,parent=None):
        super().__init__(parent);self.setScene(QGraphicsScene(self));self.items_by_id={};self.kind='keyboard'
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor('#090e0b')); self.setFrameShape(self.Shape.NoFrame)
        self.timer=QTimer(self);self.timer.setInterval(110);self.timer.timeout.connect(self.refresh_light)
        self.setMinimumHeight(260)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    def set_device(self,kind):
        self.kind=kind;scene=self.scene();scene.clear();self.items_by_id={}
        if kind=='keyboard':
            controls = keyboard_controls()
            self.photo = draw_blackwidow(scene, controls)
        else:
            scene.setSceneRect(0,0,1030,560)
            image = QPixmap(str(Path(__file__).with_name('assets')/'basilisk-35k.png'))
            diagram = image.isNull()
            self.photo = scene.addPixmap(device_art.mouse() if diagram else image)
            self.photo.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self.photo.setScale(2)
            self.photo.setPos(197,-40)
            for a,b,c,d in [(314,236,432,204),(314,286,431,262),(314,336,406,288),(716,242,544,218),(716,290,544,250),(716,391,611,441)]:
                if diagram and a == 716 and b in (242, 290):
                    c, d = 558, b-4
                scene.addLine(a,b,c,d,QPen(GREEN,1))
            controls=mouse_controls()
        self.lighting = PhotoLighting(self.photo.pixmap(), kind)
        for control in controls:
            item=ControlItem(control,keyboard=kind=='keyboard');item.clicked.connect(self.choose);scene.addItem(item);self.items_by_id[control.id]=item
        self.fit()
    def showEvent(self,event):
        super().showEvent(event)
        self.timer.start()
    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)
    def refresh_light(self):
        if hasattr(self,'lighting'):
            self.lighting.render(self.photo)
    def choose(self,control):
        if hasattr(self,'lighting'):
            point=self.photo.mapFromScene(self.items_by_id[control.id].sceneBoundingRect().center())
            self.lighting.trigger=(time.monotonic(),point.x(),point.y())

        for item in self.items_by_id.values():item.selected=item.control.id==control.id;item.update()
        self.selected.emit(control)
    def mark_assigned(self,ids):
        for key,item in self.items_by_id.items():item.assigned=key in ids;item.update()
    def fit(self):self.fitInView(self.sceneRect().adjusted(-12,-12,12,12),Qt.AspectRatioMode.KeepAspectRatio)
    def resizeEvent(self,event):super().resizeEvent(event);self.fit()
