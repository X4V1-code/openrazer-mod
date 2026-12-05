# SPDX-License-Identifier: GPL-3.0-or-later
"""Original device diagrams in the coordinate systems used by the controls."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap


def keyboard(controls):
    image = QPixmap(1500, 1000)
    image.fill(QColor('#171717'))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('#47ed89'), 3))
    painter.setBrush(QColor('#222222'))
    painter.drawRoundedRect(171, 591, 1132, 199, 14, 14)
    short_labels = {
        14: 'PrtSc', 15: 'ScrLk', 16: 'Pause', 71: 'Super', 80: 'PgUp', 83: 'PgDn',
        113: '⏮', 114: '▶Ⅱ', 115: '⏭', 116: 'Mute', 117: 'Dial',
    }
    for control in controls:
        if not control.overlay:
            continue
        rect = QRectF(*control.rect)
        painter.setPen(QPen(QColor('#515151'), 1))
        painter.setBrush(QColor('#0a0a0a'))
        if control.round:
            painter.drawEllipse(rect)
        else:
            painter.drawRoundedRect(rect, 4, 4)
        if control.legend:
            continue
        label = control.name.removeprefix('Numpad ').replace('Left ', 'L ').replace('Right ', 'R ')
        label = short_labels.get(control.physical_id, label)
        font = QFont('Sans Serif')
        font.setPixelSize(16)
        painter.setFont(font)
        while painter.fontMetrics().horizontalAdvance(label) > rect.width()-4 and font.pixelSize() > 8:
            font.setPixelSize(font.pixelSize()-1)
            painter.setFont(font)
        painter.setPen(QColor('#96ffbc'))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    return image


def mouse():
    image = QPixmap(340, 320)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    shell = QPainterPath()
    shell.moveTo(112, 64)
    shell.cubicTo(116, 29, 217, 25, 232, 68)
    shell.cubicTo(237, 143, 284, 221, 234, 271)
    shell.cubicTo(189, 310, 99, 266, 73, 228)
    shell.cubicTo(117, 192, 104, 138, 112, 64)
    shade = QLinearGradient(90, 0, 260, 0)
    shade.setColorAt(0, QColor('#121212'))
    shade.setColorAt(.55, QColor('#424242'))
    shade.setColorAt(1, QColor('#101010'))
    painter.setBrush(shade)
    painter.setPen(QPen(QColor('#4bea89'), 2))
    painter.drawPath(shell)
    painter.drawLine(173, 40, 173, 123)
    painter.setBrush(QColor('#101010'))
    painter.drawRoundedRect(165, 72, 16, 42, 6, 6)
    for y in (135, 159):
        painter.drawRoundedRect(166, y - 1, 14, 11, 3, 3)
    painter.drawEllipse(163, 221, 20, 20)
    painter.end()
    return image


def bars():
    image = QPixmap(610, 490)
    image.fill(QColor('#101914'))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 50, 0, 420)
    for i, color in enumerate(('#ff385f', '#ffbc38', '#52ff84', '#00dfff', '#795aff', '#ef48ff')):
        gradient.setColorAt(i/5, QColor(color))
    for x in (190, 420):
        painter.setPen(QPen(QColor('#505050'), 2))
        painter.setBrush(QColor('#222222'))
        painter.drawEllipse(x-73, 396, 146, 41)
        painter.drawRoundedRect(x-27, 40, 54, 378, 13, 13)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(x-17, 49, 34, 354, 9, 9)
    painter.end()
    return image
