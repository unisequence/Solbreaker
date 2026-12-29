"""Guided game setup and desktop management for Solbreaker."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime
import json
import os
import platform
import re
import shutil
from pathlib import Path
import sys
import zipfile

from PySide6.QtCore import QLockFile, QPointF, QRectF, QSize, QStandardPaths, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget)

from . import __version__, benchmark_submission, discovery, updates
from .management import (PROJECT, Manager, Settings, friendly_error, has_prepared_copy,
                         log_tail, missing_windows_native_files, parse_custom_env, read_log)
from .build_info import COMPATIBILITY
from .connection import atomic_write
from .replay_inspector import ReplayError, load_replay
from .replay_viewer import ViewerError, build_viewer_html, resolve_map
from .desktop_i18n import bot_difficulty_names, bot_mode_names, tr
from .roster import LARGE_BATTLE_SIZE, TEAM_SIZE

ASSETS = Path(__file__).with_name('assets')


def application_icon():
    source = QPixmap(str(ASSETS/'solbreaker.png'))
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        canvas = QPixmap(size, size)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#211a2b'))
        painter.drawRoundedRect(QRectF(0, 0, size, size), size*.18, size*.18)
        painter.drawPixmap(0, 0, source.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        painter.end()
        icon.addPixmap(canvas)
    return icon


def rail_icon(kind, color='#9d94b8'):
    canvas = QPixmap(24, 24)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    pen = QPen(c, 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == 'play':
        path = QPainterPath()
        path.moveTo(8.0, 5.5)
        path.lineTo(18.5, 12.0)
        path.lineTo(8.0, 18.5)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPath(path)
    elif kind == 'server':
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 5.8), 1.8, 1.8)
        p.drawRoundedRect(QRectF(3.5, 13.7, 17.0, 5.8), 1.8, 1.8)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(7.2, 7.4), 1.1, 1.1)
        p.drawEllipse(QPointF(7.2, 16.6), 1.1, 1.1)
    elif kind == 'replays':
        p.drawEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        path = QPainterPath()
        path.moveTo(10.2, 8.8)
        path.lineTo(15.6, 12.0)
        path.lineTo(10.2, 15.2)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPath(path)
    elif kind == 'bench':
        p.drawLine(QPointF(4.0, 18.5), QPointF(20.0, 18.5))
        p.drawLine(QPointF(6.5, 18.5), QPointF(6.5, 12.5))
        p.drawLine(QPointF(12.0, 18.5), QPointF(12.0, 6.5))
        p.drawLine(QPointF(17.5, 18.5), QPointF(17.5, 10.0))
    elif kind == 'workshop':
        p.drawRoundedRect(QRectF(2.5, 13, 19, 6), 3, 3)
        p.drawRoundedRect(QRectF(6, 7, 10, 5.8), 2, 2)
        p.drawLine(QPointF(15.8, 8.8), QPointF(21, 5.5))
        for x in (6.5, 12, 17.5):
            p.drawEllipse(QPointF(x, 16), .75, .75)
    elif kind == 'packs':
        # Isometric box icon for .sbpack content packs
        box = QPainterPath()
        box.moveTo(12.0, 3.8)
        box.lineTo(19.2, 7.6)
        box.lineTo(19.2, 16.4)
        box.lineTo(12.0, 20.2)
        box.lineTo(4.8, 16.4)
        box.lineTo(4.8, 7.6)
        box.closeSubpath()
        p.drawPath(box)
        p.drawLine(QPointF(4.8, 7.6), QPointF(12.0, 11.4))
        p.drawLine(QPointF(19.2, 7.6), QPointF(12.0, 11.4))
        p.drawLine(QPointF(12.0, 11.4), QPointF(12.0, 20.2))
    elif kind == 'env':
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 15.0), 2.4, 2.4)
        p.drawLine(QPointF(7.2, 9.2), QPointF(10.4, 12.0))
        p.drawLine(QPointF(10.4, 12.0), QPointF(7.2, 14.8))
        p.drawLine(QPointF(12.4, 14.8), QPointF(16.8, 14.8))
    elif kind == 'logs':
        p.drawLine(QPointF(5.0, 6.5), QPointF(19.0, 6.5))
        p.drawLine(QPointF(5.0, 12.0), QPointF(15.0, 12.0))
        p.drawLine(QPointF(5.0, 17.5), QPointF(17.5, 17.5))
    elif kind == 'settings':
        p.drawEllipse(QRectF(8.8, 8.8, 6.4, 6.4))
        for x1, y1, x2, y2 in (
            (12.0, 3.5, 12.0, 6.0), (12.0, 18.0, 12.0, 20.5),
            (3.5, 12.0, 6.0, 12.0), (18.0, 12.0, 20.5, 12.0),
            (5.8, 5.8, 7.6, 7.6), (16.4, 16.4, 18.2, 18.2),
            (5.8, 18.2, 7.6, 16.4), (16.4, 7.6, 18.2, 5.8),
        ):
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.end()
    return QIcon(canvas)


STYLE = '''
QWidget { background: #f8f7fb; color: #312c3c; font-family: "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", sans-serif; font-size: 13px; }
QWidget#sidebar { background: #efedf5; border-right: 1px solid #e3deec; }
QLabel { background: transparent; }
QLabel#mark { background: transparent; border-radius: 10px; padding: 2px; }
QLabel#brand { font-size: 20px; font-weight: 700; }
QLabel#heading { font-size: 22px; font-weight: 700; }
QLabel#muted { color: #776d85; font-size: 12px; }
QLabel#sectionTag { color: #776d85; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; }
QLabel#subheading { font-size: 15px; font-weight: 600; }
QLabel#ready { color: #715593; font-weight: 600; }
QLabel#error { color: #a34d67; background: #fbecf2; padding: 12px; border-radius: 8px; }
QFrame#panel { background: #ffffff; border: 1px solid #e3deec; border-radius: 14px; }
QFrame#launchDock { background: #ffffff; border: 1px solid #d5cce2; border-radius: 14px; }
QFrame#passportCard { background: #ffffff; border: 1px solid #e3deec; border-radius: 12px; }
QPushButton { background: #ffffff; border: 1px solid #d5cce2; padding: 8px 14px; border-radius: 8px; font-size: 13px; }
QPushButton:hover { background: #f0ebf7; border-color: #b29cc9; }
QPushButton:focus { border: 1px solid #9675b4; }
QPushButton:disabled { color: #a39aaa; background: #f1eef5; border-color: #e7e1ee; }
QPushButton#primary { background: #8364a4; color: #ffffff; border-color: #8364a4; font-weight: 700; border-radius: 11px; }
QPushButton#primary:hover { background: #70518e; }
QPushButton#primary:disabled { background: #c8bbd7; border-color: #c8bbd7; }
QPushButton#linkBtn { background: transparent; border: 0; color: #715593; padding: 2px 4px; font-size: 12px; font-weight: 600; }
QPushButton#linkBtn:hover { text-decoration: underline; background: transparent; }
QPushButton#filterBtn { background: #f1eef5; border: 1px solid #e3deec; padding: 5px 10px; border-radius: 7px; font-size: 12px; color: #776d85; }
QPushButton#filterBtn:hover { color: #312c3c; border-color: #b29cc9; }
QPushButton#filterBtn:checked { background: #e5dcee; border-color: #9675b4; color: #54396f; font-weight: 600; }
QToolButton#nav, QToolButton#benchmarkNav, QToolButton#replaysNav {
    background: transparent; border: 1px solid transparent; border-radius: 10px;
    padding: 9px 12px; color: #7c708c; font-size: 13px; font-weight: 500; text-align: left;
}
QToolButton#nav:hover, QToolButton#benchmarkNav:hover, QToolButton#replaysNav:hover {
    background: #f0ebf7; color: #54396f;
}
QToolButton#nav:checked, QToolButton#replaysNav:checked {
    background: #e5dcee; border-color: #b29cc9; color: #54396f; font-weight: 600;
}
QToolButton#benchmarkNav:disabled { background: transparent; color: #a39aaa; }
QFrame#modeSwitch {
    background: rgba(16, 15, 24, 195); border: 1px solid rgba(255, 255, 255, 34); border-radius: 10px;
}
QPushButton#modeTab {
    background: transparent; border: 0; border-radius: 8px;
    padding: 7px 14px; color: #c5c2d4; font-size: 13px; font-weight: 500;
}
QPushButton#modeTab:hover { color: #ffffff; background: rgba(255, 255, 255, 16); }
QPushButton#modeTab:checked {
    background: rgba(204, 182, 255, 56); color: #ffffff; font-weight: 600;
}
QPushButton#heroLink {
    background: rgba(16, 15, 24, 150); border: 1px solid rgba(255, 255, 255, 28);
    border-radius: 8px; padding: 6px 12px; color: #e3e1ef; font-size: 12px; font-weight: 500;
}
QPushButton#heroLink:hover { background: rgba(255, 255, 255, 26); border-color: rgba(204, 182, 255, 110); color: #ffffff; }
QPushButton#heroLink:disabled { color: #8c87a0; background: rgba(16, 15, 24, 90); border-color: rgba(255, 255, 255, 14); }
QPushButton#versionBadge {
    background: #ffffff; border: 1px solid #d5cce2; border-radius: 9px;
    padding: 6px 10px; color: #54396f; font-size: 11px; font-weight: 600;
}
QPushButton#versionBadge:hover { background: #f0ebf7; border-color: #b29cc9; }
QPushButton#versionBadge:disabled { color: #a39aaa; background: #f1eef5; border-color: #e7e1ee; }
QLabel#updateTitle { font-size: 13px; font-weight: 600; }
QLabel#benchmarkMetrics { color: #776d85; font-size: 12px; }
QLabel#updateVersion { font-size: 12px; color: #776d85; }
QComboBox#updateChannel { padding: 8px 30px 8px 11px; }
QPushButton#updateAction { background: #e5dcee; color: #54396f; border-color: #d5cce2;
    padding: 8px 12px; font-weight: 600; }
QPushButton#updateAction:hover { background: #f0ebf7; border-color: #b29cc9; }
QPushButton#updateAction:disabled { color: #a39aaa; background: #f1eef5; border-color: #e7e1ee; }
QLineEdit, QSpinBox, QComboBox { background: #ffffff; border: 1px solid #d5cce2; border-radius: 8px; padding: 8px 10px; selection-background-color: #dac8ee; }
QComboBox { padding: 8px 32px 8px 12px; }
QComboBox:hover { background: #f0ebf7; border-color: #b29cc9; }
QComboBox:on { border-color: #9675b4; }
QComboBox:disabled { color: #a39aaa; background: #f1eef5; border-color: #e7e1ee; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 28px; border: 0; background: transparent; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #b29cc9; border-radius: 10px; padding: 4px; outline: 0;
    selection-background-color: #e5dcee; selection-color: #54396f;
}
QComboBox QAbstractItemView::item { padding: 7px 10px; border-radius: 6px; min-height: 22px; }
QComboBox QAbstractItemView::item:hover { background: #f0ebf7; }
QSpinBox::up-button, QSpinBox::down-button { width: 0px; height: 0px; border: 0; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #9675b4; }
QRadioButton { background: transparent; padding: 6px 0; spacing: 8px; }
QRadioButton::indicator { width: 15px; height: 15px; border: 1px solid #b6a4c9; border-radius: 8px; background: #ffffff; }
QRadioButton::indicator:checked { background: #9675b4; border: 3px solid #eee6f7; }
QCheckBox { background: transparent; padding: 4px 0; }
QPlainTextEdit { background: #f1edf6; border: 1px solid #ddd3e7; border-radius: 10px; padding: 10px; }
QProgressBar { border: 0; background: #e6deef; height: 4px; border-radius: 2px; }
QProgressBar::chunk { background: #9675b4; border-radius: 2px; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: transparent; width: 7px; margin: 2px 0; border: 0; }
QScrollBar::handle:vertical { background: #cbbbdc; min-height: 28px; border-radius: 3px; }
QScrollBar:horizontal { background: transparent; height: 7px; margin: 0 2px; border: 0; }
QScrollBar::handle:horizontal { background: #cbbbdc; min-width: 28px; border-radius: 3px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent; border: 0; width: 0px; height: 0px;
}
'''


DARK_PALETTE = {'#f8f7fb': '#0b0a10',
 '#312c3c': '#edeaf5',
 '#efedf5': '#08070d',
 '#28232f': '#08070d',
 '#776d85': '#968eae',
 '#715593': '#c8b6f7',
 '#a34d67': '#f0a6b3',
 '#fbecf2': '#341e27',
 '#ffffff': '#13111c',
 '#e3deec': '#252034',
 '#d5cce2': '#2d2640',
 '#f0ebf7': '#1d182b',
 '#b29cc9': '#4a3d6b',
 '#9675b4': '#c4b5fd',
 '#a39aaa': '#6c6482',
 '#f1eef5': '#110f19',
 '#e7e1ee': '#231e31',
 '#8364a4': '#d2c2ff',
 '#70518e': '#e1d5ff',
 '#c8bbd7': '#3c3450',
 '#7c708c': '#8a82a3',
 '#e5dcee': '#231c36',
 '#54396f': '#f2edff',
 '#dac8ee': '#4c3e6b',
 '#b6a4c9': '#8d7da8',
 '#eee6f7': '#2c233f',
 '#f1edf6': '#09080e',
 '#ddd3e7': '#252034',
 '#e6deef': '#201b2e',
 '#f4eff8': '#0e0c14',
 '#cbbbdc': '#3d3354'}


def theme_style(name):
    arrow = (ASSETS / ('chevron-down-light.svg' if name == 'light' else 'chevron-down-dark.svg')).as_posix()
    chevron_css = f'\nQComboBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}'
    if name == 'light':
        return STYLE + chevron_css
    style = re.sub(r'#[0-9a-fA-F]{6}', lambda match: DARK_PALETTE.get(match[0], match[0]), STYLE)
    return (style + chevron_css
            + '\nQPushButton#primary { color: #1b1524; }\nQPushButton#primary:disabled { color: #a497b2; }'
            + '\nQPushButton#modeTab:hover, QPushButton#modeTab:checked { color: #ffffff; }'
            + '\nQPushButton#heroLink:hover { color: #ffffff; }')


def label(text, role=None):
    result = QLabel(text)
    result.setWordWrap(True)
    result.setTextFormat(Qt.PlainText)
    if role:
        result.setObjectName(role)
    return result


def button(text, callback, primary=False):
    result = QPushButton(text)
    if primary:
        result.setObjectName('primary')
    result.clicked.connect(callback)
    return result


def document(path):
    try:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > 1 << 20:
            return {}
        result = json.loads(path.read_text(encoding='utf-8'))
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def discovery_interfaces():
    return discovery.local_interfaces()


def prepared_client(settings):
    root = Path(settings.client).expanduser()
    return bool(document(root/'manifest.json')) and (root/'client/wotblitz.exe').is_file()


def prepared_server(settings):
    return (bool(document(settings.local_profile_path.with_name('manifest.json')))
            and bool(document(settings.local_profile_path).get('server_id')))


def remote_profile(settings):
    path = settings.connection.strip()
    try:
        if path and Path(path).expanduser().resolve() != settings.local_profile_path.resolve():
            return path
    except (OSError, RuntimeError):
        pass
    return ''


def server_choice_label(settings, local):
    """Compact, useful label for the connection picker on the home page."""
    if local:
        profile = document(settings.local_profile_path)
        name = profile.get('server_name') or settings.server_name
        return f'{tr("Этот компьютер")} — {name}'
    path = remote_profile(settings)
    profile = document(path) if path else {}
    advertise = profile.get('advertise') if isinstance(profile.get('advertise'), dict) else {}
    name = (profile.get('server_name') or advertise.get('login')
            or settings.server_url.strip() or (Path(path).stem if path else ''))
    return (f'{tr("Другой сервер")} — {name}' if name
            else tr('Подключить другой сервер…'))


def connection_matches(settings, local):
    lab = Path(settings.client).expanduser()
    if not local and settings.server_url.strip():
        from .management_tasks import connection_url_matches
        return connection_url_matches(lab, settings.server_url.strip())
    client = document(lab/'manifest.json')
    profile_path = settings.local_profile_path if local else Path(settings.connection).expanduser()
    from .network import load_network
    try:
        profile = document(profile_path)
        return (bool(profile.get('server_id')) and profile['server_id'] == client.get('server_id')
                and load_network(lab).document()['advertise'] == profile.get('advertise'))
    except (OSError, ValueError, KeyError):
        return False


class LauncherBanner(QFrame):
    def __init__(self):
        super().__init__()
        hero = ASSETS/'launcher-hero.png'
        self.cover = QPixmap(str(hero if hero.is_file() else ASSETS/'launcher-cover.png'))
        self.setMinimumHeight(280)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAccessibleName('Solbreaker — ' + COMPATIBILITY)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        build_short = COMPATIBILITY.replace('Compatible with build ', '').split('_')[0]
        self.version = label(build_short)
        self.version.setWordWrap(False)
        self.version.setStyleSheet(
            'color: #d8cff5; background: rgba(8, 7, 13, 175);'
            'border: 1px solid rgba(255, 255, 255, 28); border-radius: 6px;'
            'padding: 4px 10px; font-size: 11px; font-weight: 600;')
        top.addWidget(self.version)
        self.top_controls = QHBoxLayout()
        self.top_controls.setSpacing(8)
        top.addLayout(self.top_controls)
        top.addStretch()
        self.status_badge = label(tr('ГОТОВ К ЗАПУСКУ'))
        self.status_badge.setWordWrap(False)
        top.addWidget(self.status_badge)
        layout.addLayout(top)

        layout.addStretch()

        self.hero_title = label(tr('Песочница и бои 7×7'))
        self.hero_title.setStyleSheet('color: #ffffff; background: transparent; font-size: 32px; font-weight: 700; letter-spacing: -0.4px;')
        layout.addWidget(self.hero_title)

        self.subtitle = label(tr(
            'Все танки и камуфляжи открыты. Бои 7×7 с ботами, Испытательный полигон, '
            'чит-клавиши в бою и редактор характеристик в «Бое с ботами».'
        ))
        self.subtitle.setStyleSheet('color: #d5d1e5; background: transparent; font-size: 13px;')
        layout.addWidget(self.subtitle)

        self.bottom_controls = QVBoxLayout()
        self.bottom_controls.setSpacing(10)
        layout.addLayout(self.bottom_controls)
        self.set_ready(True)

    def set_ready(self, ready):
        if ready:
            self.status_badge.setText(tr('ГОТОВ К ЗАПУСКУ'))
            self.status_badge.setStyleSheet(
                'color: #a7f3d0; background: rgba(16, 185, 129, 48);'
                'border: 1px solid rgba(52, 211, 153, 85); border-radius: 6px;'
                'padding: 3px 9px; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;')
        else:
            self.status_badge.setText(tr('НУЖНА НАСТРОЙКА'))
            self.status_badge.setStyleSheet(
                'color: #fde68a; background: rgba(245, 158, 11, 48);'
                'border: 1px solid rgba(251, 191, 36, 90); border-radius: 6px;'
                'padding: 3px 9px; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;')

    def sizeHint(self):
        return QSize(480, 380)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(rect, 14, 14)
        painter.setClipPath(shape)
        painter.fillRect(self.rect(), QColor('#100e17'))
        if not self.cover.isNull():
            image = self.cover.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            painter.drawPixmap((self.width()-image.width())//2, (self.height()-image.height())//2, image)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(11, 10, 16, 36))
        grad.setColorAt(0.45, QColor(11, 10, 16, 12))
        grad.setColorAt(0.80, QColor(11, 10, 16, 185))
        grad.setColorAt(1.0, QColor(11, 10, 16, 238))
        painter.fillRect(self.rect(), grad)
        painter.setClipping(False)
        painter.setPen(QPen(QColor('#2a243b'), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 14, 14)


class OnboardingHero(QFrame):
    """Full-window first-run onboarding canvas using the native launcher-hero art."""
    def __init__(self):
        super().__init__()
        hero = ASSETS/'launcher-hero.png'
        self.cover = QPixmap(str(hero if hero.is_file() else ASSETS/'launcher-cover.png'))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor('#0d0c14'))
        if not self.cover.isNull():
            image = self.cover.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            painter.drawPixmap((self.width()-image.width())//2, (self.height()-image.height())//2, image)
        # Left-to-right readability gradient (like the reference installer screen)
        grad = QLinearGradient(0, 0, self.width(), 0)
        grad.setColorAt(0.0, QColor(11, 10, 18, 245))
        grad.setColorAt(0.45, QColor(11, 10, 18, 220))
        grad.setColorAt(0.75, QColor(11, 10, 18, 120))
        grad.setColorAt(1.0, QColor(11, 10, 18, 45))
        painter.fillRect(self.rect(), grad)


class SetupWizard(QDialog):
    """Three concrete steps ending in a serial, observable preparation plan."""
    def __init__(self, window, local, *, reuse_client=False):
        super().__init__(window)
        self.window = window
        self.local = local
        self.first_step = 1 if reuse_client else 0
        self.fields = {}
        self.pending = []
        self.job = None
        self.depot_job = None
        self.depot_lock = None
        self.setup_settings = None
        self.failed = False
        self.complete = False
        title = ('Настройка своего сервера' if local else 'Подключение к серверу') if reuse_client else 'Настройка игры'
        self.setWindowTitle(tr(title)+' — Solbreaker')
        self.setWindowModality(Qt.ApplicationModal)
        self.resize(760, 650)
        self.setMinimumSize(680, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(18)
        self.step_label = label('', 'muted')
        layout.addWidget(self.step_label)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        settings = window.manager.settings
        first = self.add_page()
        first.addWidget(label(tr('Скачай WoT Blitz 11.22 для Solbreaker'), 'heading'))
        first.addWidget(label(tr('Solbreaker работает на отдельной сборке WoT Blitz 11.22 (~21 ГБ). '
                                  'Обычный обновлённый Blitz или Lesta не подойдут — скачай нужную сборку прямо через Steam.'), 'muted'))
        self.download_depot_btn = button(tr('Скачать WoT Blitz 11.22 через Steam'), self.download_depot, True)
        self.download_depot_btn.setMinimumHeight(40)
        first.addWidget(self.download_depot_btn)
        form = QFormLayout()
        client = document(Path(settings.client).expanduser()/'manifest.json') if reuse_client else {}
        initial_game = client.get('game') or settings.game
        if not initial_game:
            from .managed_depot import RECEIPT, read_record
            rec = read_record(self.window.config.parent/RECEIPT)
            if rec and Path(rec['source']).is_dir():
                initial_game = rec['source']
        self.path_field(form, 'game', tr('Папка WoT Blitz 11.22'), initial_game)
        self.path_field(form, 'client', tr('Папка игровой копии Solbreaker'), settings.client)
        self.fields['game'].textChanged.connect(self._update_step1_next)
        self.fields['client'].textChanged.connect(self._update_step1_next)
        first.addLayout(form)
        first.addWidget(label(tr('На одном диске сборка и клиент используют общие файлы (~23 ГБ свободно). '
                                  'Лаунчер также запросит текстуры T49 П и три карты 7.8 (~92 МиБ). '
                                  'Дополнительные танки World of Tanks (~22 ГБ) опциональны и ставятся отдельно.'), 'muted'))
        if sys.platform != 'win32':
            first.addWidget(label(tr('Запуск игры в Linux'), 'subheading'))
            first.addWidget(label(tr('Proton запускает Windows-клиент в Linux. Он устанавливается вместе со Steam.'), 'muted'))
            linux = QFormLayout()
            self.path_field(linux, 'proton', tr('Файл Proton'), settings.proton, 'file')
            self.path_field(linux, 'steam', tr('Папка Steam (необязательно)'), settings.steam)
            first.addLayout(linux)
        first.addStretch()
        second = self.add_page()
        if local:
            second.addWidget(label(tr('Сервер на этом компьютере'), 'heading'))
            second.addWidget(label(tr('Лаунчер подготовит свой сервер. При нажатии «Играть» он будет запускаться автоматически.'), 'muted'))
            second.addWidget(label(tr(
                'В игре нажми «Создать аккаунт». Укажи любую почту (подтверждение не нужно), '
                'ник из 3–24 латинских букв, цифр или _ и новый пароль (данные настоящего Blitz не вводи). '
                'После входа выбери «Бой с ботами».'
            )))
            second.addSpacing(15)
            second.addWidget(label(tr('Где хранятся данные'), 'subheading'))
            second.addWidget(label(settings.state, 'muted'))
            second.addWidget(label(tr('Другую папку и сетевые параметры можно выбрать в разделе «Параметры».'), 'muted'))
        else:
            second.addWidget(label(tr('К какому серверу подключиться?'), 'heading'))
            self.lan_scan = None
            self.lan_started = False
            self.lan_timer = QTimer(self)
            self.lan_timer.timeout.connect(self.show_discovered)
            row = QHBoxLayout()
            self.lan_results = QComboBox()
            self.lan_results.setAccessibleName(tr('Найденные серверы'))
            self.lan_results.setPlaceholderText(tr('Найденные серверы'))
            self.lan_results.setEnabled(False)
            self.lan_results.activated.connect(self.choose_discovered)
            row.addWidget(self.lan_results, 1)
            self.search_button = button(tr('Найти серверы'), self.search_discovery)
            row.addWidget(self.search_button)
            second.addLayout(row)
            self.lan_status = label('', 'muted')
            second.addWidget(self.lan_status)
            second.addWidget(label(tr('Можно также указать адрес или файл от владельца сервера.'), 'muted'))
            self.by_url = QRadioButton(tr('У меня есть адрес сервера'))
            self.by_file = QRadioButton(tr('У меня есть файл подключения'))
            saved_profile = remote_profile(settings)
            self.by_url.setChecked(bool(settings.server_url.strip()) or not saved_profile)
            self.by_file.setChecked(not self.by_url.isChecked())
            second.addWidget(self.by_url)
            self.url = QLineEdit(settings.server_url)
            self.url.setPlaceholderText('https://server.example.org')
            self.url.setAccessibleName(tr('Адрес игрового сервера'))
            second.addWidget(self.url)
            second.addWidget(self.by_file)
            profile = QFormLayout()
            self.path_field(profile, 'connection', tr('Файл подключения'), saved_profile, 'file')
            second.addLayout(profile)
            self.by_url.toggled.connect(self.toggle_connection)
            self.toggle_connection()
        second.addStretch()
        third = self.add_page()
        third.addWidget(label(tr(title if reuse_client else 'Подготовка к первому запуску'), 'heading'))
        self.plan = label(tr('Проверим файлы, подготовим клиент и сохраним подключение.'))
        third.addWidget(self.plan)
        self.activity = label('', 'ready')
        third.addWidget(self.activity)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        third.addWidget(self.progress)
        self.details_toggle = button(tr('Показать подробности ▾'), self.toggle_details)
        details_row = QHBoxLayout()
        details_row.addWidget(self.details_toggle)
        details_row.addStretch()
        third.addLayout(details_row)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(400)
        self.details.setFont(QFont('Monospace', 9))
        self.details.setVisible(False)
        third.addWidget(self.details, 1)
        self.error_label = label('', 'error')
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)
        navigation = QHBoxLayout()
        self.back = button(tr('Назад'), self.previous)
        self.cancel = button(tr('Отмена'), self.reject)
        self.next = button(tr('Далее'), self.advance, True)
        navigation.addWidget(self.back)
        navigation.addStretch()
        navigation.addWidget(self.cancel)
        navigation.addWidget(self.next)
        layout.addLayout(navigation)
        self.show_step(self.first_step)

    def download_depot(self):
        from .desktop_depot import DepotDialog
        steam = self.fields['steam'].text() if 'steam' in self.fields else ''
        client_text = self.fields['client'].text().strip() if 'client' in self.fields else ''
        default_parent = Path(client_text).expanduser().parent if client_text else None
        dialog = DepotDialog(
            self, steam,
            resume_file=self.window.config.parent/'depot-download.json',
            default_parent=default_parent,
        )
        if dialog.exec() == QDialog.Accepted:
            self.fields['game'].setText(dialog.selected_game)
            self.fields['game'].setCursorPosition(0)
            self.fields['game'].setToolTip(dialog.selected_game)

    def add_page(self):
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.pages.addWidget(scroll)
        return column

    def path_field(self, form, key, title, value, kind='directory'):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        field = QLineEdit(value)
        field.setCursorPosition(0)
        field.setToolTip(value)
        field.setAccessibleName(title)
        self.fields[key] = field
        layout.addWidget(field, 1)
        layout.addWidget(button(tr('Выбрать'), lambda: self.choose(key, kind)))
        form.addRow(title, row)

    def choose(self, key, kind):
        current = self.fields[key].text()
        if kind == 'file':
            selected, _ = QFileDialog.getOpenFileName(self, tr('Выбрать файл'), current)
        else:
            selected = QFileDialog.getExistingDirectory(self, tr('Выбрать папку'), current)
            if selected and key == 'client' and not (Path(selected)/'manifest.json').is_file():
                selected = str(Path(selected)/'SolbreakerClient')
        if selected:
            self.fields[key].setText(selected)
            self.fields[key].setCursorPosition(0)
            self.fields[key].setToolTip(selected)
            if key == 'connection' and hasattr(self, 'by_file'):
                self.by_file.setChecked(True)
            if key == 'game' and 'proton' in self.fields and not self.fields['proton'].text():
                candidate = Path(selected).parent/'proton/proton'
                if candidate.is_file():
                    self.fields['proton'].setText(str(candidate))

    def toggle_connection(self):
        self.url.setEnabled(self.by_url.isChecked())
        self.fields['connection'].setEnabled(self.by_file.isChecked())

    def search_discovery(self):
        if self.lan_timer.isActive():
            return
        self.lan_started = True
        self.lan_results.clear()
        self.lan_results.setEnabled(False)
        self.search_button.setEnabled(False)
        self.lan_status.setText(tr('Ищем серверы в LAN и VPN…'))
        executor = ThreadPoolExecutor(max_workers=1)
        self.lan_scan = executor.submit(discovery.discover)
        executor.shutdown(wait=False)
        self.lan_timer.start(100)

    def show_discovered(self):
        if not self.lan_scan.done():
            return
        self.lan_timer.stop()
        self.search_button.setEnabled(True)
        try:
            results = self.lan_scan.result()
        except OSError:
            self.lan_status.setText(tr('Не удалось проверить локальную сеть.'))
            return
        for server in results:
            self.lan_results.addItem(f'{server.name} ({server.address})', server)
        self.lan_results.setEnabled(bool(results))
        self.lan_status.setText(tr('Выбери сервер из списка.' if results else
                                   'Серверы не найдены. Можно ввести адрес сервера или импортировать файл подключения.'))

    def choose_discovered(self, index):
        server = self.lan_results.itemData(index)
        if server is None:
            return
        from .connection import atomic_write

        directory = self.window.config.resolve().parent/'discovered-servers'
        path = directory/f'{server.server_id}.json'
        try:
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write(path, server.profile)
        except (OSError, ValueError) as error:
            self.show_error(error)
            return
        self.by_file.setChecked(True)
        self.fields['connection'].setText(str(path))
        self.error_label.setVisible(False)

    def _update_step1_next(self):
        if self.pages.currentIndex() != 0 or self.job is not None:
            return
        has_game = bool(self.fields['game'].text().strip()) or has_prepared_copy(self.fields['client'].text())
        self.next.setEnabled(has_game and bool(self.fields['client'].text().strip()))

    def show_step(self, index):
        self.pages.setCurrentIndex(index)
        steps = ('Шаг 1 из 3 — файлы игры', 'Шаг 2 из 3 — сервер', 'Шаг 3 из 3 — подготовка')
        if self.first_step:
            steps = (None, 'Шаг 1 из 2 — сервер', 'Шаг 2 из 2 — настройка')
        self.step_label.setText(tr(steps[index]))
        self.back.setVisible(index > self.first_step)
        self.back.setEnabled(index > self.first_step)
        action = 'Подключить' if self.first_step and not self.local else 'Подготовить'
        self.next.setText(tr(action if index == 2 else 'Далее'))
        self.next.setEnabled(True)
        if index == 0:
            self._update_step1_next()
        self.error_label.setVisible(False)
        if index == 1 and not self.local and not self.lan_started:
            self.search_discovery()

    def previous(self):
        self.show_step(max(self.first_step, self.pages.currentIndex()-1))

    def advance(self):
        self.error_label.setVisible(False)
        try:
            index = self.pages.currentIndex()
            if self.complete:
                self.accept()
                self.window.refresh_status()
                self.window.play()
                return
            if index == 0:
                game = Path(self.fields['game'].text()).expanduser()
                if (not has_prepared_copy(self.fields['client'].text())
                        and (not (game/'wotblitz.exe').is_file() or not (game/'Data').is_dir())):
                    raise ValueError(tr('Выбери папку игры, в которой находятся wotblitz.exe и Data.'))
                if not self.fields['client'].text().strip():
                    raise ValueError(tr('Укажи папку для отдельного клиента Solbreaker.'))
                if 'proton' in self.fields and not prepared_client(self.settings()):
                    if not Path(self.fields['proton'].text()).expanduser().is_file():
                        raise ValueError(tr('Выбери файл proton из установленного Steam Proton.'))
            elif index == 1 and not self.local:
                if self.by_url.isChecked() and not self.url.text().strip():
                    raise ValueError(tr('Введи адрес сервера.'))
                if self.by_file.isChecked() and not Path(self.fields['connection'].text()).expanduser().is_file():
                    raise ValueError(tr('Выбери файл подключения от владельца сервера.'))
            if index < 2:
                self.show_step(index+1)
                if index == 1:
                    client_dst = self.fields['client'].text().strip()
                    if self.first_step:
                        plan = tr('Подготовим свой сервер для установленного клиента.' if self.local
                                  else 'Сохраним подключение для установленного клиента.')
                    else:
                        plan = (
                            tr('Подготовим свой сервер и отдельный клиент в {dst}.\n'
                               'Обычно это занимает 1–3 минуты. Дополнительные танки World of Tanks (~22 ГБ) можно установить позже по желанию.').format(dst=client_dst)
                            if self.local
                            else tr('Подготовим клиент в {dst} для выбранного сервера. Локальный сервер для этого не требуется.').format(dst=client_dst)
                        )
                    self.plan.setText(plan)
            else:
                self.prepare()
        except (OSError, ValueError) as error:
            self.show_error(error)

    def settings(self):
        values = asdict(self.window.manager.settings)
        for key, field in self.fields.items():
            values[key] = field.text().strip()
        values['play_mode'] = 'local' if self.local else 'remote'
        if not self.local:
            values['server_url'] = self.url.text().strip() if self.by_url.isChecked() else ''
        return Settings(**values)

    def prepare(self):
        settings = self.settings()
        client = document(Path(settings.client).expanduser()/'manifest.json')
        standalone = has_prepared_copy(settings.client)
        installed = prepared_client(settings)
        if self.first_step and not installed:
            raise ValueError(tr('Сначала подготовь клиент Solbreaker.'))
        self.pending = []
        self.setup_settings = settings
        self.depot_job = None
        if installed or not client:
            self.prepare_depot(settings, client, standalone)
        if (client and not standalone and self.depot_job is None
                and Path(client.get('game', '')).resolve() != Path(settings.game).expanduser().resolve()):
            raise ValueError(tr('Этот клиент создан из другой папки игры. Выбери новую папку для клиента.'))
        if 'verify-depot' not in self.pending:
            if 'stage-depot' not in self.pending:
                self.save_setup_settings()
            if self.local and not prepared_server(settings):
                self.pending.append('prepare-server')
            if not installed:
                self.pending.append('prepare-client')
            elif not connection_matches(settings, self.local):
                self.pending.append('connect')
            if self.depot_job is not None:
                self.pending.append('cleanup-depot')
        self.failed = False
        self.next.setEnabled(False)
        self.back.setEnabled(False)
        self.cancel.setEnabled(False)
        self.progress.setVisible(bool(self.pending))
        self.start_next()

    def prepare_depot(self, settings, client, standalone):
        from .managed_depot import RECEIPT, is_download, location, read_record
        from .resource_source import is_prepared_linked_client

        receipt = self.window.config.parent/RECEIPT
        game = Path(settings.game).expanduser().resolve()
        original = (Path(client.get('source_game') or client.get('game', '')).expanduser().resolve()
                    if client else None)
        reusable = standalone or is_prepared_linked_client(client)
        record = read_record(receipt)
        resources = None
        if record is not None:
            resources = location(record, Path(settings.client))
            if game not in (Path(record['source']), resources):
                record = None
        if record is None:
            if game.is_dir() and is_download(game) and (not client or (reusable and original == game)):
                self.depot_job = receipt, game
                self.pending.append('verify-depot')
            return
        source = Path(record['source'])
        if client and original != resources and not (reusable and original == source):
            return
        lock = QLockFile(str(source.with_suffix('.lock')))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ValueError(tr('Папка со скачанной сборкой сейчас используется.'))
        self.depot_lock = lock
        self.depot_job = receipt, resources
        if game != resources:
            self.pending.append('stage-depot')
            self.setup_settings = replace(settings, game=str(resources))

    def save_setup_settings(self):
        self.window.manager.update_settings(self.setup_settings)
        self.setup_settings.save(self.window.config)
        self.window.sync_fields()

    def unlock_depot(self):
        if self.depot_lock is not None:
            self.depot_lock.unlock()
            self.depot_lock = None

    def start_next(self):
        if not self.pending:
            self.unlock_depot()
            self.complete = True
            self.activity.setText(tr('Всё готово. Можно начинать игру.'))
            self.progress.setVisible(False)
            self.next.setText(tr('Играть'))
            self.next.setEnabled(True)
            self.cancel.setText(tr('Готово'))
            self.cancel.setEnabled(True)
            self.window.refresh_status()
            return
        action = self.pending.pop(0)
        self.progress.setRange(0, 0)
        self.activity.setText({'verify-depot': tr('Проверяем версию и комплектность файлов…'),
                               'stage-depot': tr('Подготавливаем общее хранилище ресурсов…'),
                               'cleanup-depot': tr('Удаляем временную папку загрузки…'),
                               'prepare-server': tr('Подготавливаем свой сервер…'),
                               'prepare-client': tr('Создаём отдельный клиент Solbreaker…'),
                               'connect': tr('Сохраняем подключение к серверу…')}[action])
        try:
            if action in ('verify-depot', 'stage-depot', 'cleanup-depot'):
                self.window.manager.run(action, depot=self.depot_job)
            else:
                self.window.manager.run(action)
            self.job = self.window.manager.job
        except (OSError, ValueError) as error:
            self.show_error(error)

    def update_job(self, lines):
        if lines:
            visible = []
            for line in lines:
                try:
                    event = json.loads(line)
                except ValueError:
                    event = None
                if isinstance(event, dict) and event.get('event') == 'setup_progress':
                    line = tr(str(event.get('message', '')))
                    completed, total = event.get('completed'), event.get('total')
                    if type(completed) is int and type(total) is int and 0 <= completed <= total and total > 0:
                        self.progress.setRange(0, 1000)
                        self.progress.setValue(completed*1000//total)
                        percent = completed*100//total
                        self.activity.setText(f'{line} ({percent}%)' if '%' not in line else line)
                    else:
                        self.activity.setText(line)
                        self.progress.setRange(0, 0)
                visible.append(line)
            self.details.appendPlainText('\n'.join(visible))
        if self.job is not None and self.job.returncode is not None:
            result = self.job.returncode
            action = self.job.action
            cause = self.job.resource_error or self.job.failure_notice
            self.job = None
            if result == 0 or action == 'cleanup-depot':
                try:
                    if action == 'verify-depot':
                        self.prepare()
                        return
                    if action == 'stage-depot':
                        self.fields['game'].setText(self.setup_settings.game)
                        self.save_setup_settings()
                    self.start_next()
                    if result != 0:
                        self.activity.setText(tr('Игра готова. Папку загрузки пока не удалось удалить.'))
                except (OSError, ValueError) as error:
                    self.show_error(error)
            elif cause:
                self.show_error(cause)
            elif self.first_step and not self.local:
                self.show_error(tr('Не удалось настроить подключение. Причина указана в журнале выше.'))
            else:
                self.show_error(tr('Подготовка завершилась с ошибкой. Причина указана в подробностях выше. Можно исправить параметры и повторить.'))

    def toggle_details(self):
        visible = not self.details.isVisible()
        self.details.setVisible(visible)
        self.details_toggle.setText(tr('Скрыть подробности ▴' if visible else 'Показать подробности ▾'))

    def show_error(self, error):
        self.failed = True
        self.unlock_depot()
        self.pending.clear()
        self.job = None
        self.error_label.setText(tr(friendly_error(error) or str(error)))
        self.error_label.setVisible(True)
        if self.details.toPlainText().strip():
            self.details.setVisible(True)
            self.details_toggle.setText(tr('Скрыть подробности ▴'))
        self.progress.setVisible(False)
        self.next.setEnabled(True)
        self.back.setEnabled(self.pages.currentIndex() > self.first_step)
        self.cancel.setEnabled(True)

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


def write_replay_preview(path, roots, target):
    replay = load_replay(path)
    games = [root for root in roots if (root/'Data/maps.yaml.dvpl').is_file()]
    for game in games or (None,):
        context = resolve_map(replay, game_dir=game)
        if context.mode == 'terrain':
            break
    page = build_viewer_html(replay, context)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, page.encode('utf-8'))
    return target


class BotBattleDialog(QDialog):
    """Edit the two launcher choices together, leaving the hangar roster intact."""
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle(tr('Правила боя с ботами'))
        form = QFormLayout(self)
        self.mode = QComboBox()
        self.difficulty = QComboBox()
        for field, names, key in ((self.mode, bot_mode_names(), current.battle_mode),
                                  (self.difficulty, bot_difficulty_names(), current.difficulty)):
            for value, label in names.items():
                field.addItem(label, value)
            field.setCurrentIndex(field.findData(key))
        form.addRow(tr('Режим следующего боя с ботами'), self.mode)
        form.addRow(tr('Сложность ботов'), self.difficulty)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button(tr('Отмена'), self.reject))
        actions.addWidget(button(tr('Сохранить параметры'), self.accept, True))
        form.addRow(actions)


class BenchmarkDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr('Бенчмарк сервера'))
        form = QFormLayout(self)
        self.maps = QLineEdit('rudniki')
        self.maps.setPlaceholderText('rudniki')
        form.addRow(tr('Ключи карт через запятую'), self.maps)
        self.scenarios = self.combo(form, 'Сценарий', (
            ('solo,bots', 'Один игрок и боты'), ('solo', 'Один игрок'),
            ('bots', 'Боты'), ('players', 'Сетевые игроки')))
        self.arenas = self.spin(form, 'Одновременные арены', 1, 16, 1)
        per_team = LARGE_BATTLE_SIZE // 2
        self.tanks = self.combo(form, 'Танков на арену', (
            ('auto', 'Авто'), *((str(n), str(n)) for n in range(2, 2 * TEAM_SIZE + 1, 2)),
            (str(LARGE_BATTLE_SIZE), f'{LARGE_BATTLE_SIZE} ({per_team} × {per_team})')))
        self.seconds = self.spin(form, 'Замер, сек.', 5, 3600, 30)
        self.warmup = self.spin(form, 'Прогрев, сек.', 0, 120, 8)
        self.repeat = self.spin(form, 'Повторы', 1, 10, 1)
        self.engine = self.combo(form, 'Режим симуляции', (
            ('owner', 'Отдельный процесс на арену'), ('in-process', 'В процессе сервера')))
        self.inputs = self.combo(form, 'Подача команд', (
            ('burst', 'Пакетами'), ('spread', 'Равномерно')))
        self.vehicle = QLineEdit('usa/A116_XM551')
        form.addRow(tr('Идентификатор танка'), self.vehicle)
        self.seed = self.spin(form, 'Seed', 0, 2**31 - 1, 42)
        self.cold = QCheckBox(tr('Запуск без прогрева метаданных карт'))
        form.addRow(self.cold)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button(tr('Отмена'), self.reject))
        actions.addWidget(button(tr('Выбрать файл отчёта'), self.accept, True))
        form.addRow(actions)

    def combo(self, form, name, choices):
        field = QComboBox()
        for key, title in choices:
            field.addItem(tr(title), key)
        form.addRow(tr(name), field)
        return field

    def spin(self, form, name, minimum, maximum, default):
        field = QSpinBox()
        field.setRange(minimum, maximum)
        field.setValue(default)
        form.addRow(tr(name), field)
        return field

    def accept(self):
        maps = [key.strip() for key in self.maps.text().split(',')]
        vehicle = self.vehicle.text().strip()
        tanks, scenarios = self.tanks.currentData(), self.scenarios.currentData()
        if any(not re.fullmatch(r'[a-z0-9_]+', key) for key in maps):
            QMessageBox.warning(self, self.windowTitle(), tr('Укажи ключи карт, например rudniki.'))
            return
        if not re.fullmatch(r'[a-z0-9_]+/[A-Za-z0-9_-]+', vehicle):
            QMessageBox.warning(self, self.windowTitle(), tr('Укажи танк в формате нация/имя.'))
            return
        if 'solo' in scenarios.split(',') and tanks not in ('2', 'auto'):
            QMessageBox.warning(self, self.windowTitle(),
                                tr('Для сценария с одним игроком выбери 2 танка или «Авто».'))
            return
        self.options = dict(maps=','.join(maps), scenarios=scenarios, tanks=tanks,
            arenas=self.arenas.value(), seconds=self.seconds.value(), warmup=self.warmup.value(),
            repeat=self.repeat.value(), engine=self.engine.currentData(), vehicle=vehicle,
            seed=self.seed.value(), cold=self.cold.isChecked(), **{'input-pattern': self.inputs.currentData()})
        super().accept()


_SECRET_KEY_PARTS = ('token', 'secret', 'password', 'key', 'auth', 'cookie')


def _is_secret_key(name):
    low = str(name).lower()
    return any(part in low for part in _SECRET_KEY_PARTS)


def _system_hardware_lines():
    lines = [
        f'OS: {platform.platform()}',
        f'Arch: {platform.machine() or "unknown"}',
        f'Python: {sys.version.split()[0]}',
        f'CPU cores: {os.cpu_count() or "unknown"}',
    ]
    cpu_model = platform.processor().strip()
    if not cpu_model and sys.platform.startswith('linux'):
        try:
            for line in Path('/proc/cpuinfo').read_text(encoding='utf-8', errors='replace').splitlines():
                if line.lower().startswith('model name') and ':' in line:
                    cpu_model = line.split(':', 1)[1].strip()
                    break
        except OSError:
            pass
    if cpu_model:
        lines.append(f'CPU: {cpu_model}')
    ram_total = ram_avail = None
    if sys.platform.startswith('linux'):
        try:
            mem = {}
            for line in Path('/proc/meminfo').read_text(encoding='utf-8', errors='replace').splitlines():
                if ':' in line:
                    k, v = line.split(':', 1)
                    parts = v.strip().split()
                    if parts and parts[0].isdigit():
                        mem[k] = int(parts[0]) * 1024
            ram_total = mem.get('MemTotal')
            ram_avail = mem.get('MemAvailable')
        except OSError:
            pass
    elif sys.platform == 'win32':
        try:
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ('dwLength', ctypes.c_ulong),
                    ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong),
                    ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong),
                    ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong),
                    ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
                ]

            st = _MemStatus(dwLength=ctypes.sizeof(_MemStatus))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                ram_total, ram_avail = st.ullTotalPhys, st.ullAvailPhys
        except Exception:
            pass
    if ram_total:
        gib = 1024 ** 3
        avail_s = f' (free {ram_avail / gib:.1f} GiB)' if ram_avail is not None else ''
        lines.append(f'RAM: {ram_total / gib:.1f} GiB{avail_s}')
    return lines


def _disk_usage_line(title, raw_path):
    if not raw_path:
        return f'{title}: (unset)'
    target = Path(raw_path).expanduser()
    probe = target
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
        gib = 1024 ** 3
        return f'{title}: {target} (free {usage.free / gib:.1f} / {usage.total / gib:.1f} GiB)'
    except OSError:
        return f'{title}: {target}'


def _recent_battle_loads(server_log_path, limit=10):
    if not server_log_path.is_file():
        return []
    tail = log_tail(server_log_path, lines=2000)
    results = []
    last_av = None
    last_map = ''
    for line in tail.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        ev = item.get('event')
        if ev in ('shared_requested', 'training_requested'):
            last_map = str(item.get('map_key') or '')
        elif ev == 'battle_load_timing':
            ms = item.get('client_load_ms')
            if isinstance(ms, (int, float)):
                mkey = item.get('map_key') or last_map or '?'
                mode = item.get('battle_mode') or '?'
                results.append(f'{item.get("time", "")}  {ms / 1000.0:.2f}s  map={mkey} mode={mode}')
                last_av = None
        elif ev == 'avatar_creation_sent':
            try:
                last_av = datetime.fromisoformat(item['time'])
            except (KeyError, ValueError, TypeError):
                last_av = None
        elif ev == 'arena_period' and item.get('step') == 0 and last_av is not None:
            try:
                dt = (datetime.fromisoformat(item['time']) - last_av).total_seconds()
                results.append(f'{item.get("time", "")}  {dt:.2f}s  map={last_map or "?"}')
            except (KeyError, ValueError, TypeError):
                pass
            last_av = None
    return results[-limit:]


def _bugreport_entries(settings, snap, log_entries):
    state_dir = Path(settings.state).expanduser()
    client_dir = Path(settings.client).expanduser()
    server_log = state_dir/'server.log'

    diag = [
        '[Solbreaker]',
        f'Solbreaker: {__version__}',
        *(f'{k}: {v[0]}' for k, v in snap.items()),
        '',
        '[System]',
        *_system_hardware_lines(),
        '',
        '[Storage]',
        _disk_usage_line('Client path', settings.client),
        _disk_usage_line('State path', settings.state),
        '',
        '[Launcher Settings]',
        f'play_mode: {settings.play_mode}',
        f'map_lighting: {settings.map_lighting}',
        f'dx11_shaders: {settings.dx11_shaders}',
        f'keyboard_preset: {settings.keyboard_preset}',
        f'sandbox: {settings.sandbox}',
        f'remember_login: {settings.remember_login}',
        f'gui_theme: {settings.gui_theme}',
        f'gui_language: {settings.gui_language}',
        f'ports: http={settings.http_port} login={settings.login_port}',
    ]

    env_lines = []
    for key in sorted(os.environ):
        if key.startswith('SOLBREAKER_') and not _is_secret_key(key):
            env_lines.append(f'os: {key}={os.environ[key]}')
    try:
        custom = parse_custom_env(settings.custom_env)
    except ValueError:
        custom = {}
    for key in sorted(custom):
        val = '<redacted>' if _is_secret_key(key) else custom[key]
        env_lines.append(f'launcher: {key}={val}')
    if env_lines:
        diag.extend(['', '[Environment]', *env_lines])

    loads = _recent_battle_loads(server_log)
    if loads:
        diag.extend(['', '[Recent Battle Loads]', *loads])

    entries = {'diagnostics.txt': '\n'.join(diag) + '\n'}

    try:
        from . import packs as packs_mod
        installed = packs_mod.list_packs(client_dir) if (client_dir/'manifest.json').is_file() else []
    except Exception:
        installed = []
    safe_packs = [
        {
            'id': p.get('id'),
            'name': p.get('name'),
            'version': p.get('version'),
            'files': len(p.get('files', ())) if isinstance(p.get('files'), (list, tuple)) else p.get('files'),
            'sha256': p.get('sha256'),
        }
        for p in installed if isinstance(p, dict)
    ]
    entries['mods.json'] = json.dumps({'count': len(safe_packs), 'packs': safe_packs},
                                      indent=2, ensure_ascii=False) + '\n'

    if log_entries:
        entries['logs/launcher-session.log'] = '\n'.join(log_entries[-1000:]) + '\n'

    client_log = (client_dir/'private'/'launcher-client.log'
                  if (client_dir/'private'/'launcher-client.log').is_file()
                  else PROJECT/'private'/'launcher-client.log')
    for rel, candidate, limit in (
        ('logs/server.log', server_log, 1500),
        ('logs/launcher-gui.log', PROJECT/'runtime'/'launcher-gui.log', 800),
        ('logs/launcher-bootstrap.log', PROJECT/'runtime'/'launcher-bootstrap.log', 400),
        ('logs/launcher-client.log', client_log, 800),
        ('logs/launcher-update.log', PROJECT/'runtime'/'launcher-update.log', 400),
        ('logs/solbreaker-dx11.log', client_dir/'client'/'solbreaker-dx11.log', 800),
    ):
        if candidate.is_file():
            entries[rel] = log_tail(candidate, lines=limit)

    for rel, manifest_path in (
        ('manifests/client-manifest.json', client_dir/'manifest.json'),
        ('manifests/server-manifest.json', state_dir/'manifest.json'),
    ):
        doc = document(manifest_path)
        if doc:
            safe = {k: v for k, v in doc.items() if not _is_secret_key(k)}
            entries[rel] = json.dumps(safe, indent=2, ensure_ascii=False) + '\n'

    return entries


class EnvVarsDialog(QDialog):
    PRESETS = (
        ('SOLBREAKER_NO_DX11_HOOK', '1', 'Отключить DX11-хук и анлок FPS (диагностика)'),
        ('SOLBREAKER_DX11_SHADERS', '1', 'Включить DX11-шейдеры'),
        ('SOLBREAKER_DEVELOPER_MODE', '1', 'Режим разработчика (подробный лог сервера)'),
    )

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle(tr('Переменные окружения'))
        self.setMinimumSize(500, 380)
        self.value = text or ''
        self._syncing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(10)

        hint = label(tr(
            'Переменные передаются при следующем запуске сервера и клиента. '
            'Формат: КЛЮЧ=ЗНАЧЕНИЕ построчно, комментарии начинаются с #.'
        ), 'muted')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.preset_boxes = {}
        for key, val, caption in self.PRESETS:
            box = QCheckBox(f'{key}={val}  —  {tr(caption)}')
            box.toggled.connect(lambda checked, k=key, v=val: self._toggle_preset(k, v, checked))
            self.preset_boxes[key] = (box, val)
            layout.addWidget(box)

        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont('Consolas' if sys.platform == 'win32' else 'Monospace', 10))
        self.editor.setPlaceholderText('DXVK_HUD=fps\nMANGOHUD=1')
        self.editor.setPlainText(self.value)
        self.editor.textChanged.connect(self._sync_boxes_from_text)
        layout.addWidget(self.editor, 1)

        self._sync_boxes_from_text()

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(button(tr('Очистить'), self._clear))
        row.addStretch()
        row.addWidget(button(tr('Отмена'), self.reject))
        save_btn = button(tr('Сохранить'), self._save, True)
        save_btn.setDefault(True)
        row.addWidget(save_btn)
        layout.addLayout(row)

    def _sync_boxes_from_text(self):
        if self._syncing:
            return
        self._syncing = True
        try:
            try:
                parsed = parse_custom_env(self.editor.toPlainText())
            except ValueError:
                parsed = {}
            for key, (box, val) in self.preset_boxes.items():
                box.setChecked(parsed.get(key) == val)
        finally:
            self._syncing = False

    def _toggle_preset(self, key, val, checked):
        if self._syncing:
            return
        self._syncing = True
        try:
            lines = self.editor.toPlainText().splitlines()
            kept = []
            for raw in lines:
                stripped = raw.strip()
                if stripped and not stripped.startswith('#') and '=' in stripped:
                    k = stripped.split('=', 1)[0].strip()
                    if k == key:
                        continue
                kept.append(raw)
            if checked:
                kept.append(f'{key}={val}')
            self.editor.setPlainText('\n'.join(kept).strip('\n'))
        finally:
            self._syncing = False

    def _clear(self):
        self.editor.clear()

    def _save(self):
        text = self.editor.toPlainText().strip()
        try:
            parse_custom_env(text)
        except ValueError as error:
            QMessageBox.warning(self, self.windowTitle(), tr(str(error)))
            return
        self.value = text
        self.accept()


class Window(QMainWindow):
    update_progress = Signal(str, object, object, object)

    def __init__(self, config):
        super().__init__()
        self.config = Path(config)
        self.manager = Manager(Settings.load(config))
        self.workshop = None
        QApplication.instance().aboutToQuit.connect(self.close_workshop)
        self.depot_cleanup_lock = None
        self.update_kind = updates.package_kind(PROJECT)
        self.update_task = None
        self.benchmark_dialog = None
        self.benchmark_submit_task = None
        self.replay_view_task = None
        self.update_detail = ''
        self.update_progress.connect(self.show_update_progress, Qt.QueuedConnection)
        from .runtime_config import pop_update_result
        self.update_result = pop_update_result()
        QApplication.instance().setStyleSheet(theme_style(self.manager.settings.gui_theme))
        self.build_ui()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(250)
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start(1500)
        self.refresh_status()
        self.poll()

    def _make_rail_button(self, text, icon_kind, obj_name, callback, *, checkable=False):
        btn = QToolButton()
        btn.setObjectName(obj_name)
        btn.setText('  ' + text)
        btn.setIcon(rail_icon(icon_kind, '#9d94b8' if self.manager.settings.gui_theme == 'dark' else '#7c708c'))
        btn.setIconSize(QSize(18, 18))
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn.setFixedWidth(160)
        btn.setMinimumHeight(40)
        btn.setCheckable(checkable)
        btn.clicked.connect(callback)
        return btn

    def _version_badge(self):
        wrap = QWidget()
        wrap.setFixedSize(160, 42)
        wrap.setStyleSheet('background: transparent;')
        full_version = re.sub(
            r'(a|b|rc)(\d+)$',
            lambda m: '-' + {'a': 'alpha', 'b': 'beta', 'rc': 'rc'}[m[1]] + '.' + m[2],
            __version__,
        )
        short_version = re.sub(
            r'-(alpha|beta|rc)\.(\d+)$',
            lambda m: {'alpha': 'a', 'beta': 'b', 'rc': 'rc'}[m[1]] + m[2],
            __version__,
        )
        btn = QPushButton(f'v{short_version} · ' + tr('Обновления'), wrap)
        btn.setObjectName('versionBadge')
        btn.setGeometry(0, 4, 160, 34)
        btn.setToolTip(f'Solbreaker {full_version} — ' + tr('Обновить'))
        btn.clicked.connect(self.start_update if self.update_kind else (lambda: self.select(2)))
        self.update_button = btn

        check = QLabel('✓', wrap)
        check.setAlignment(Qt.AlignCenter)
        check.setGeometry(142, 0, 16, 16)
        check.setAttribute(Qt.WA_TransparentForMouseEvents)
        check.setStyleSheet(
            'background: #132c24; color: #6ee7b7; border: 1px solid #34d399;'
            'border-radius: 8px; font-size: 9px; font-weight: 700;')
        check.hide()
        self.version_check_badge = check
        return wrap

    def build_ui(self):
        QApplication.instance().setProperty('solbreaker_language', self.manager.settings.gui_language)
        self.fields = {}
        self.wizard = None
        self.log_source = 'all'
        self.log_level = 'all'
        self.log_query = ''
        self.log_entries = []
        self.setWindowTitle('Solbreaker')
        icon = application_icon()
        QApplication.instance().setWindowIcon(icon)
        self.setWindowIcon(icon)
        self.resize(1080, 680)
        self.setMinimumSize(920, 620)
        root = QWidget()
        self.setCentralWidget(root)
        horizontal = QHBoxLayout(root)
        horizontal.setContentsMargins(0, 0, 0, 0)
        horizontal.setSpacing(0)

        # Clean Navigation Sidebar (184px)
        sidebar = QWidget()
        self.sidebar = sidebar
        sidebar.setObjectName('sidebar')
        sidebar.setFixedWidth(184)
        navigation = QVBoxLayout(sidebar)
        navigation.setContentsMargins(12, 18, 12, 14)
        navigation.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.setContentsMargins(4, 0, 4, 8)
        logo = QLabel()
        logo.setObjectName('mark')
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(QPixmap(str(ASSETS/'solbreaker.png')).scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand_row.addWidget(logo)
        brand_lbl = label('SOLBREAKER', 'brand')
        brand_lbl.setStyleSheet('font-size: 14px; font-weight: 700; letter-spacing: 1.2px;')
        brand_row.addWidget(brand_lbl, 1)
        navigation.addLayout(brand_row)
        navigation.addSpacing(6)

        self.stack = QStackedWidget()
        btn_play = self._make_rail_button(tr('Играть'), 'play', 'nav', lambda checked=False: self.select(0), checkable=True)
        self.packs_button = self._make_rail_button(tr('Моды'), 'packs', 'benchmarkNav', self.manage_packs)
        self.workshop_button = self._make_rail_button(
            tr('3D-мастерская'), 'workshop', 'benchmarkNav', self.open_workshop)
        btn_replays = self._make_rail_button(tr('Реплеи'), 'replays', 'replaysNav', lambda checked=False: self.select(4), checkable=True)
        btn_server = self._make_rail_button(tr('С друзьями'), 'server', 'nav', lambda checked=False: self.select(1), checkable=True)
        btn_settings = self._make_rail_button(tr('Настройки'), 'settings', 'nav', lambda checked=False: self.select(2), checkable=True)
        self.env_button = self._make_rail_button(tr('Переменные'), 'env', 'benchmarkNav', self.manage_env)
        btn_logs = self._make_rail_button(tr('Журнал'), 'logs', 'nav', lambda checked=False: self.select(3), checkable=True)

        self.nav = [btn_play, btn_server, btn_settings, btn_logs]
        self.replays_nav = btn_replays

        for item in (btn_play, self.packs_button, self.workshop_button, btn_replays, btn_server, btn_settings):
            navigation.addWidget(item)

        navigation.addStretch()
        navigation.addWidget(self.env_button)
        navigation.addWidget(btn_logs)
        self._refresh_env_button()
        navigation.addSpacing(4)
        navigation.addWidget(self._version_badge())
        horizontal.addWidget(sidebar)

        # Main Body
        body = QWidget()
        layout = QVBoxLayout(body)
        self.body_layout = layout
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)

        self.heading = label('', 'heading')
        layout.addWidget(self.heading)

        self.theme_picker = QComboBox()
        self.theme_picker.addItems([tr('Светлая'), tr('Тёмная')])
        self.theme_picker.setAccessibleName(tr('Тема интерфейса'))
        self.theme_picker.setCurrentIndex(1 if self.manager.settings.gui_theme == 'dark' else 0)
        self.theme_picker.currentIndexChanged.connect(self.change_theme)

        self.language_picker = QComboBox()
        self.language_picker.addItem('Русский', 'ru')
        self.language_picker.addItem('English', 'en')
        self.language_picker.setAccessibleName(tr('Язык интерфейса'))
        self.language_picker.setCurrentIndex(1 if self.manager.settings.gui_language == 'en' else 0)
        self.language_picker.currentIndexChanged.connect(self.change_language)

        self.update_channel = QComboBox()
        self.update_channel.setObjectName('updateChannel')
        self.update_channel.setAccessibleName(tr('Канал обновлений'))
        self.update_channel.addItem(tr('Стабильный'), 'stable')
        self.update_channel.addItem(tr('Предварительный'), 'preview')
        self.update_channel.setCurrentIndex(self.update_channel.findData(
            updates.load_channel(self.config, __version__)))
        self.update_channel.currentIndexChanged.connect(self.change_update_channel)

        layout.addWidget(self.stack, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        layout.addWidget(self.progress)
        self.notice = label('', 'muted')
        layout.addWidget(self.notice)
        horizontal.addWidget(body, 1)

        self.home()            # index 0
        self.server_page()     # index 1
        self.settings_page()   # index 2
        self.log_page()        # index 3
        self.replays_page()    # index 4
        self.onboarding_page() # index 5
        self.select(0)

    def onboarding_page(self):
        hero = OnboardingHero()
        outer = QVBoxLayout(hero)
        outer.setContentsMargins(48, 32, 48, 36)
        outer.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(36, 36)
        logo.setPixmap(QPixmap(str(ASSETS/'solbreaker.png')).scaled(34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        top.addWidget(logo)
        brand = label('SOLBREAKER', 'brand')
        brand.setStyleSheet('color: #ffffff; font-size: 16px; font-weight: 700; letter-spacing: 1.5px;')
        top.addWidget(brand)
        ver = label(f'v{__version__}', 'muted')
        ver.setStyleSheet('color: #a9a3be; font-size: 12px;')
        top.addWidget(ver)
        top.addStretch()
        skip_btn = button(tr('Открыть лаунчер'), self.exit_onboarding)
        skip_btn.setObjectName('heroLink')
        top.addWidget(skip_btn)
        outer.addLayout(top)

        outer.addStretch(1)

        content = QWidget()
        content.setMaximumWidth(560)
        content.setStyleSheet('background: transparent;')
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        title = label(tr('Скачаем WoT Blitz 11.22'))
        title.setStyleSheet('color: #ffffff; font-size: 34px; font-weight: 700; letter-spacing: -0.5px;')
        col.addWidget(title)

        desc = label(tr(
            'Для игры нужна отдельная сборка Blitz 11.22 (~21 ГБ). '
            'Обычный Blitz останется без изменений. Лаунчер также запросит текстуры T49 П и три карты 7.8 (~92 МиБ).'
        ))
        desc.setStyleSheet('color: #c9c5da; font-size: 14px;')
        col.addWidget(desc)
        col.addSpacing(4)

        folder_caption = label(tr('Папка игровой копии'))
        folder_caption.setStyleSheet('color: #9e97b5; font-size: 12px; font-weight: 600;')
        col.addWidget(folder_caption)

        path_box = QFrame()
        path_box.setStyleSheet(
            'QFrame { background: rgba(20, 18, 30, 220); border: 1px solid rgba(255, 255, 255, 34);'
            ' border-radius: 10px; }')
        path_row = QHBoxLayout(path_box)
        path_row.setContentsMargins(14, 10, 10, 10)
        path_row.setSpacing(10)
        self.onboarding_path_label = label(self.manager.settings.client)
        self.onboarding_path_label.setStyleSheet('color: #f2effa; font-size: 13px; border: 0; background: transparent;')
        path_row.addWidget(self.onboarding_path_label, 1)
        change_btn = button(tr('Изменить'), self.onboarding_choose_folder)
        change_btn.setObjectName('linkBtn')
        change_btn.setStyleSheet('color: #ccb6ff; font-size: 13px; font-weight: 600; padding: 4px 8px;')
        path_row.addWidget(change_btn)
        col.addWidget(path_box)

        self.onboarding_disk_label = label('')
        self.onboarding_disk_label.setStyleSheet('color: #89eaca; font-size: 13px; font-weight: 500;')
        col.addWidget(self.onboarding_disk_label)
        col.addSpacing(8)

        act_row = QHBoxLayout()
        act_row.setSpacing(12)
        self.onboarding_primary = button(tr('Скачать игру через Steam'), self.onboarding_download_steam, True)
        self.onboarding_primary.setMinimumSize(250, 50)
        self.onboarding_primary.setStyleSheet(
            'QPushButton { background: #d2c2ff; color: #1b1524; border: 0; border-radius: 11px;'
            ' font-size: 15px; font-weight: 700; padding: 0 24px; }'
            'QPushButton:hover { background: #e1d5ff; }'
        )
        act_row.addWidget(self.onboarding_primary)
        act_row.addStretch()
        col.addLayout(act_row)

        links_row = QHBoxLayout()
        links_row.setSpacing(18)
        existing_btn = button(tr('У меня уже есть файлы 11.22'), self.onboarding_use_existing)
        existing_btn.setObjectName('linkBtn')
        existing_btn.setStyleSheet('color: #c8b8f4; font-size: 13px;')
        remote_btn = button(tr('Подключиться к серверу друга'), self.onboarding_connect_remote)
        remote_btn.setObjectName('linkBtn')
        remote_btn.setStyleSheet('color: #c8b8f4; font-size: 13px;')
        links_row.addWidget(existing_btn)
        links_row.addWidget(remote_btn)
        links_row.addStretch()
        col.addLayout(links_row)

        outer.addWidget(content)
        outer.addStretch(2)

        foot = label(tr('Дополнительные танки World of Tanks (~22 ГБ) опциональны — их можно установить позже в лаунчере.'))
        foot.setStyleSheet('color: #968eae; font-size: 12px;')
        outer.addWidget(foot)

        self.stack.addWidget(hero)
        self._refresh_onboarding_disk()

    def _refresh_onboarding_disk(self):
        client_path = self.manager.settings.client
        self.onboarding_path_label.setText(client_path)
        probe = Path(client_path).expanduser().absolute()
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            free_gb = shutil.disk_usage(probe).free / (1024 ** 3)
            if free_gb >= 23.0:
                self.onboarding_disk_label.setStyleSheet('color: #89eaca; font-size: 13px; font-weight: 500;')
                self.onboarding_disk_label.setText(
                    tr('✓ Свободно {gb} ГБ · Нужно около 23 ГБ').format(gb=f'{free_gb:.0f}'))
            else:
                self.onboarding_disk_label.setStyleSheet('color: #ffaba3; font-size: 13px; font-weight: 500;')
                self.onboarding_disk_label.setText(
                    tr('! Свободно {gb} ГБ · Рекомендуется не менее 23 ГБ (выбери другой диск)').format(gb=f'{free_gb:.1f}'))
        except OSError:
            self.onboarding_disk_label.setText('')

    def enter_onboarding(self):
        self._refresh_onboarding_disk()
        self.sidebar.hide()
        self.heading.hide()
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.stack.setCurrentIndex(5)

    def exit_onboarding(self):
        self.body_layout.setContentsMargins(22, 18, 22, 16)
        self.sidebar.show()
        self.select(0)

    def onboarding_choose_folder(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Выбрать папку для игровой копии'), self.manager.settings.client)
        if not selected:
            return
        target = Path(selected)
        if not (target/'manifest.json').is_file() and target.name.lower() != 'lab-client':
            target = target/'SolbreakerClient'
        self.fields['client'].setText(str(target))
        self.save(client=str(target))
        self._refresh_onboarding_disk()

    def onboarding_download_steam(self):
        from .managed_depot import RECEIPT, read_record
        rec = read_record(self.config.parent/RECEIPT)
        if rec and Path(rec['source']).is_dir():
            self.fields['game'].setText(rec['source'])
            self.save(game=rec['source'])
            self.start_wizard(reuse_client=False)
            if self.wizard is not None:
                self.wizard.show_step(1)
            return
        from .desktop_depot import DepotDialog
        steam = self.fields['steam'].text() if 'steam' in self.fields else ''
        default_parent = Path(self.manager.settings.client).expanduser().parent
        dialog = DepotDialog(
            self, steam,
            resume_file=self.config.parent/'depot-download.json',
            default_parent=default_parent,
        )
        if dialog.exec() == QDialog.Accepted and dialog.selected_game:
            self.fields['game'].setText(dialog.selected_game)
            self.save(game=dialog.selected_game)
            self.start_wizard(reuse_client=False)
            if self.wizard is not None:
                self.wizard.show_step(1)

    def onboarding_use_existing(self):
        self.start_wizard(reuse_client=False)

    def onboarding_connect_remote(self):
        self._restore_local_on_cancel = self.own.isChecked()
        self.remote.setChecked(True)
        self.start_wizard(reuse_client=False)

    def update_panel(self):
        panel = QFrame()
        panel.setObjectName('panel')
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        layout.addWidget(label(tr('Канал обновлений'), 'muted'))
        layout.addWidget(self.update_channel)
        layout.addStretch()
        check_btn = button(tr('Проверить обновления'), self.start_update)
        check_btn.setObjectName('updateAction')
        layout.addWidget(check_btn)
        layout.addWidget(button(tr('Установить из файла…'), self.start_offline_update))
        return panel

    def change_language(self, index):
        previous = self.manager.settings
        if self.wizard is not None and self.wizard.isVisible():
            self.language_picker.blockSignals(True)
            self.language_picker.setCurrentIndex(1 if previous.gui_language == 'en' else 0)
            self.language_picker.blockSignals(False)
            return
        try:
            settings = replace(self.collect_settings(), gui_language='en' if index else 'ru')
            self.manager.update_settings(settings)
            settings.save(self.config)
        except (OSError, ValueError) as error:
            self.manager.settings = previous
            self.language_picker.blockSignals(True)
            self.language_picker.setCurrentIndex(1 if previous.gui_language == 'en' else 0)
            self.language_picker.blockSignals(False)
            self.error(error)
            return
        geometry = self.saveGeometry()
        size = self.size()
        page = self.stack.currentIndex()
        local = self.own.isChecked()
        log = self.log.toPlainText()
        old_root = self.takeCentralWidget()
        if self.benchmark_dialog is not None:
            self.benchmark_dialog.deleteLater()
            self.benchmark_dialog = None
        self.build_ui()
        self.sync_fields()
        self.restoreGeometry(geometry)
        if not self.isMaximized():
            self.resize(size)
        self.own.setChecked(local)
        self.select(page)
        self.log.setPlainText(log)
        self.refresh_status()
        self.poll()
        old_root.deleteLater()

    def change_theme(self, index):
        try:
            settings = replace(self.manager.settings, gui_theme='dark' if index else 'light')
            self.manager.update_settings(settings)
            settings.save(self.config)
            QApplication.instance().setStyleSheet(theme_style(settings.gui_theme))
            ic = '#9d94b8' if settings.gui_theme == 'dark' else '#7c708c'
            for btn, kind in (
                (self.nav[0], 'play'), (self.nav[1], 'server'), (self.nav[2], 'settings'),
                (self.nav[3], 'logs'), (self.replays_nav, 'replays'), (self.packs_button, 'packs'),
                (self.workshop_button, 'workshop'), (self.env_button, 'env'),
            ):
                btn.setIcon(rail_icon(kind, ic))
        except (OSError, ValueError) as error:
            self.error(error)

    def page(self):
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.stack.addWidget(scroll)
        return column

    def select(self, index):
        self.stack.setCurrentIndex(index)
        if index == 4:
            self.heading.setText(tr('Реплеи'))
        else:
            self.heading.setText(self.nav[index].text().strip())
        self.heading.setVisible(index != 0)
        for number, item in enumerate(self.nav):
            item.setChecked(number == index)
        if hasattr(self, 'replays_nav'):
            self.replays_nav.setChecked(index == 4)
        if index == 4 and hasattr(self, 'refresh_replays'):
            self.refresh_replays()
        elif index == 3 and hasattr(self, 'refresh_diagnostics'):
            self.refresh_diagnostics()

    def home(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)

        self.own = QRadioButton(tr('На своём компьютере'), page)
        self.remote = QRadioButton(tr('На другом сервере'), page)
        self.own.setChecked(self.manager.settings.local_connection)
        self.remote.setChecked(not self.own.isChecked())
        self.own.hide()
        self.remote.hide()
        self.mode_help = label('', 'muted')
        self.mode_help.hide()

        self.banner = LauncherBanner()

        # Compact server picker inside top bar of Hero Banner
        self.server_choice = QComboBox()
        self.server_choice.setObjectName('serverChoice')
        self.server_choice.setAccessibleName(tr('Сервер игры'))
        self.server_choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.server_choice.setMinimumContentsLength(24)
        self.server_choice.setStyleSheet(
            'QComboBox { background: rgba(16, 15, 24, 175); color: #edeaf5; border: 1px solid rgba(255,255,255,30);'
            ' border-radius: 8px; padding: 4px 28px 4px 10px; font-size: 12px; }')
        self.server_choice.addItem(server_choice_label(self.manager.settings, True), 'local')
        self.server_choice.addItem(server_choice_label(self.manager.settings, False), 'remote')
        self.server_choice.setCurrentIndex(self.server_choice.findData(
            'local' if self.own.isChecked() else 'remote'))
        self.banner.top_controls.addWidget(self.server_choice)

        self.server_setup_button = button(tr('Настроить…'), self.configure_server)
        self.server_setup_button.setObjectName('heroLink')
        self.banner.top_controls.addWidget(self.server_setup_button)

        login_row = QHBoxLayout()
        login_row.setSpacing(12)
        self.remember_login = QCheckBox(tr('Автоматический вход'))
        self.remember_login.setStyleSheet('color: #d5d1e5; font-size: 12px;')
        self.remember_login.setToolTip(tr('Использовать сохранённый аккаунт при следующем запуске игры.'))
        self.remember_login.setChecked(self.manager.settings.remember_login)
        self.remember_login.toggled.connect(self.change_login_preference)
        login_row.addWidget(self.remember_login)
        login_row.addStretch()
        self.bot_mode_button = button(tr('Бой с ботами…'), self.choose_bot_mode)
        self.bot_mode_button.setObjectName('heroLink')
        login_row.addWidget(self.bot_mode_button)
        self.banner.bottom_controls.addLayout(login_row)

        # Compact quick tools row on banner
        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        self.controls_button = button(tr('Возможности Solbreaker'), self.show_controls_guide)
        self.controls_button.setObjectName('heroLink')
        self.wot_pc_button = button(tr('Танки WoT (опционально)…'), self.install_wot_pc_assets)
        self.wot_pc_button.setObjectName('heroLink')
        self.wot_pc_button.setToolTip(tr(
            'Установить 6 дополнительных веток из World of Tanks (~22 ГБ). '
            'Без них игра запускается, но возможна несовместимость с серверами, где они включены.'))
        self.open_replay_button = button(tr('Реплеи…'), self.select_replay)
        self.open_replay_button.setObjectName('heroLink')
        self.replay_view_button = button(tr('Траектория…'), self.select_replay_view)
        self.replay_view_button.setObjectName('heroLink')
        if self.replay_view_task is not None:
            self.replay_view_button.setText(tr('Готовим траекторию…'))
            self.replay_view_button.setEnabled(False)
        for w in (self.controls_button, self.wot_pc_button,
                  self.open_replay_button, self.replay_view_button):
            tools_row.addWidget(w)
        tools_row.addStretch(1)
        self.banner.bottom_controls.addLayout(tools_row)

        # Hidden status checks kept in sync for diagnostics/tests
        self.checks = []
        for _ in range(3):
            mark = label('○', 'ready')
            text = label('')
            mark.hide()
            text.hide()
            self.checks.append((mark, text))

        column.addWidget(self.banner, 1)

        # Optional dismissible suggestion for Blitz 7.8 classic maps (~92 MiB)
        self._classic_maps_dismissed = False
        self.classic_maps_banner = QFrame()
        self.classic_maps_banner.setObjectName('panel')
        cm_row = QHBoxLayout(self.classic_maps_banner)
        cm_row.setContentsMargins(16, 8, 12, 8)
        cm_row.setSpacing(10)
        cm_row.addWidget(label(tr(
            'Доступны 3 классические карты Blitz 7.8 (~92 МиБ): Затерянный храм, Испытание, Мираж'), 'muted'), 1)
        cm_row.addWidget(button(tr('Установить'), self.install_classic_maps))
        cm_dismiss = button('✕', self._dismiss_classic_maps_banner)
        cm_dismiss.setToolTip(tr('Скрыть'))
        cm_dismiss.setFixedWidth(30)
        cm_row.addWidget(cm_dismiss)
        self.classic_maps_banner.hide()
        column.addWidget(self.classic_maps_banner)

        # Bottom Wide Launch Strip
        dock = QFrame()
        dock.setObjectName('launchDock')
        actions = QHBoxLayout(dock)
        actions.setContentsMargins(20, 12, 16, 12)
        actions.setSpacing(14)

        self.dock_dot = QLabel()
        self.dock_dot.setFixedSize(10, 10)
        actions.addWidget(self.dock_dot, 0, Qt.AlignVCenter)

        status = QVBoxLayout()
        status.setSpacing(2)
        self.readiness_title = label('', 'subheading')
        self.readiness_title.setStyleSheet('font-size: 14px; font-weight: 700;')
        self.launch_help = label('', 'muted')
        status.addWidget(self.readiness_title)
        status.addWidget(self.launch_help)
        actions.addLayout(status, 1)

        self.quick_server_button = button(tr('○ Сервер'), self.toggle_local_server)
        self.quick_server_button.setMinimumHeight(48)
        self.quick_server_button.setToolTip(tr('Запустить или остановить локальный сервер'))
        actions.addWidget(self.quick_server_button)

        self.play_button = button('', self.primary_action, True)
        self.play_button.setMinimumSize(210, 48)
        self.play_button.setStyleSheet('font-size: 15px; letter-spacing: 0.8px;')
        actions.addWidget(self.play_button)

        column.addWidget(dock)
        self.stack.addWidget(page)
        self.own.toggled.connect(self.connection_radio_changed)
        self.remote.toggled.connect(self.connection_radio_changed)
        self.server_choice.currentIndexChanged.connect(self.change_server_choice)

    def connection_radio_changed(self, checked):
        if not checked:
            return
        self.server_choice.blockSignals(True)
        self.server_choice.setCurrentIndex(self.server_choice.findData(
            'local' if self.own.isChecked() else 'remote'))
        self.server_choice.blockSignals(False)
        self.refresh_status()

    def change_server_choice(self, index):
        local = self.server_choice.itemData(index) == 'local'
        self.own.setChecked(local)
        self.remote.setChecked(not local)
        try:
            settings = replace(self.manager.settings, play_mode='local' if local else 'remote')
            self.manager.update_settings(settings)
            settings.save(self.config)
        except (OSError, ValueError) as error:
            self.server_choice.blockSignals(True)
            self.server_choice.setCurrentIndex(self.server_choice.findData(
                'local' if self.manager.settings.local_connection else 'remote'))
            self.server_choice.blockSignals(False)
            self.error(error)
            return
        self.refresh_status()

    def refresh_server_choices(self):
        selected = 'local' if self.own.isChecked() else 'remote'
        self.server_choice.blockSignals(True)
        self.server_choice.setItemText(self.server_choice.findData('local'),
                                       server_choice_label(self.manager.settings, True))
        self.server_choice.setItemText(self.server_choice.findData('remote'),
                                       server_choice_label(self.manager.settings, False))
        self.server_choice.setCurrentIndex(self.server_choice.findData(selected))
        self.server_choice.blockSignals(False)

    def configure_server(self):
        self.start_wizard(reuse_client=prepared_client(self.manager.settings))

    def choose_bot_mode(self):
        import sqlite3
        from .storage import local_bot_settings, save_local_bot_mode
        if not self.own.isChecked() or self.manager.busy:
            return
        lab = Path(self.manager.settings.state).expanduser()
        title = tr('Правила боя с ботами')
        try:
            accounts = local_bot_settings(lab)
            index = 0
            if len(accounts) > 1:
                nicknames = [name for _, name, _ in accounts]
                selected, ok = QInputDialog.getItem(self, title, tr('Выбери локального игрока'),
                                                    nicknames, 0, False)
                if not ok:
                    return
                index = nicknames.index(selected)
            ident, _, current = accounts[index]
            dialog = BotBattleDialog(self, current)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                save_local_bot_mode(lab, ident, dialog.mode.currentData(),
                                    difficulty=dialog.difficulty.currentData())
            dialog.deleteLater()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.error(error)

    def change_login_preference(self, checked):
        try:
            settings = replace(self.manager.settings, remember_login=checked)
            self.manager.update_settings(settings)
            settings.save(self.config)
        except (OSError, ValueError) as error:
            self.remember_login.blockSignals(True)
            self.remember_login.setChecked(self.manager.settings.remember_login)
            self.remember_login.blockSignals(False)
            self.error(error)

    def server_page(self):
        column = self.page()
        column.setSpacing(12)
        column.addWidget(label(tr('Нужен, когда играешь на своём компьютере или принимаешь других игроков.'), 'muted'))

        # Card 1: Server Control
        ctrl_card = QFrame()
        ctrl_card.setObjectName('panel')
        ctrl = QVBoxLayout(ctrl_card)
        ctrl.setContentsMargins(16, 14, 16, 14)
        ctrl.setSpacing(10)
        ctrl.addWidget(label(tr('УПРАВЛЕНИЕ СЕРВЕРОМ'), 'sectionTag'))

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.server_label = label('', 'subheading')
        status_row.addWidget(self.server_label, 1)
        self.start_button = button(tr('Запустить сервер'), lambda: self.execute('server'), True)
        self.stop_button = button(tr('Остановить сервер'), self.stop_server)
        status_row.addWidget(self.start_button)
        status_row.addWidget(self.stop_button)
        ctrl.addLayout(status_row)

        from .sandbox_bindings import sandbox_tooltip
        self.sandbox = QCheckBox(tr('Песочница (свободный бой и чит-клавиши во всех режимах)'))
        self.sandbox.setToolTip(sandbox_tooltip(
            self.manager.settings.keyboard_preset, lang=self.manager.settings.gui_language))
        self.sandbox.setChecked(self.manager.settings.sandbox)
        ctrl.addWidget(self.sandbox)
        ctrl.addWidget(label(tr(
            'Клавиши песочницы зависят от выбранной раскладки в «Настройках» (Numpad или ноутбук). '
            'Редактор характеристик танков и пресеты открываются в настройках «Боя с ботами».'
        ), 'muted'))
        ctrl.addWidget(label(tr('Кнопка «Играть» сама запускает свой сервер. Сервер, запущенный из этого окна, остановится при его закрытии.'), 'muted'))
        column.addWidget(ctrl_card)

        # Card 2: Identity & Network
        net_card = QFrame()
        net_card.setObjectName('panel')
        net = QVBoxLayout(net_card)
        net.setContentsMargins(16, 14, 16, 14)
        net.setSpacing(10)
        net.addWidget(label(tr('ИМЯ И ДОСТУП ПО СЕТИ'), 'sectionTag'))

        name = self.manager.settings.server_name
        manifest = Path(self.manager.settings.state)/'manifest.json'
        if manifest.is_file():
            from .server_identity import server_name
            name = server_name(json.loads(manifest.read_text(encoding='utf-8')))
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(label(tr('Название сервера'), 'muted'))
        self.fields['server_name'] = QLineEdit(name)
        self.fields['server_name'].setMaxLength(48)
        self.fields['server_name'].setAccessibleName(tr('Название сервера'))
        name_row.addWidget(self.fields['server_name'], 1)
        name_row.addWidget(button(tr('Сохранить название'), lambda: self.execute('server-name')))
        net.addLayout(name_row)
        net.addWidget(label(tr('Для смены названия останови сервер, сохрани имя и запусти снова. Игроки увидят его после переподключения.'), 'muted'))

        lan_row = QHBoxLayout()
        lan_row.setSpacing(8)
        self.share_lan_button = button(tr('Настроить доступ по LAN / VPN'), self.share_lan)
        lan_row.addWidget(self.share_lan_button)
        lan_row.addWidget(button(tr('Подключение для друга'), self.export))
        lan_row.addStretch()
        net.addLayout(lan_row)
        net.addWidget(label(tr('Выбери сеть, затем запусти сервер. Друг увидит его в мастере подключения.'), 'muted'))
        column.addWidget(net_card)

        # Card 3: Maintenance
        maint_card = QFrame()
        maint_card.setObjectName('panel')
        maint = QVBoxLayout(maint_card)
        maint.setContentsMargins(16, 14, 16, 14)
        maint.setSpacing(10)
        maint.addWidget(label(tr('ОБСЛУЖИВАНИЕ'), 'sectionTag'))
        maint.addWidget(label(tr('Резервная копия содержит аккаунты, прогресс и ключ сервера. Перед копированием останови сервер.'), 'muted'))
        tools = QHBoxLayout()
        tools.setSpacing(8)
        tools.addWidget(button(tr('Создать резервную копию'), lambda: self.execute('backup')))
        tools.addWidget(button(tr('Собрать репорт'), self.export_bugreport))
        tools.addStretch()
        maint.addLayout(tools)
        column.addWidget(maint_card)
        column.addStretch()

    def path_field(self, form, key, title, kind='directory'):
        row = QWidget()
        row.setStyleSheet('background: transparent;')
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        field = QLineEdit(str(getattr(self.manager.settings, key)))
        field.setCursorPosition(0)
        field.setAccessibleName(title)
        self.fields[key] = field
        layout.addWidget(field, 1)
        layout.addWidget(button(tr('Выбрать'), lambda: self.browse(key, kind)))
        form.addRow(title, row)

    def settings_page(self):
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(10)

        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 6, 0)
        column.setSpacing(12)

        # Card 1: Interface & Updates
        ui_card = QFrame()
        ui_card.setObjectName('panel')
        ui_layout = QVBoxLayout(ui_card)
        ui_layout.setContentsMargins(16, 14, 16, 14)
        ui_layout.setSpacing(10)
        ui_layout.addWidget(label(tr('ИНТЕРФЕЙС И ОБНОВЛЕНИЯ'), 'sectionTag'))
        ui_row = QHBoxLayout()
        ui_row.setSpacing(10)
        ui_row.addWidget(label(tr('Тема'), 'muted'))
        ui_row.addWidget(self.theme_picker)
        ui_row.addSpacing(12)
        ui_row.addWidget(label(tr('Язык'), 'muted'))
        ui_row.addWidget(self.language_picker)
        ui_row.addStretch()
        ui_layout.addLayout(ui_row)
        if self.update_kind:
            update_row = QHBoxLayout()
            update_row.setSpacing(10)
            update_row.addWidget(label(tr('Канал обновлений'), 'muted'))
            update_row.addWidget(self.update_channel)
            check_btn = button(tr('Проверить обновления'), self.start_update)
            check_btn.setObjectName('updateAction')
            update_row.addWidget(check_btn)
            self.offline_update_button = button(tr('Установить из файла…'), self.start_offline_update)
            update_row.addWidget(self.offline_update_button)
            update_row.addStretch()
            ui_layout.addLayout(update_row)
        column.addWidget(ui_card)

        # Card 2: Gameplay & Graphics
        game_card = QFrame()
        game_card.setObjectName('panel')
        game_layout = QVBoxLayout(game_card)
        game_layout.setContentsMargins(16, 14, 16, 14)
        game_layout.setSpacing(10)
        game_layout.addWidget(label(tr('ИГРА И ГРАФИКА'), 'sectionTag'))

        game_form = QFormLayout()
        game_form.setVerticalSpacing(8)
        game_form.setHorizontalSpacing(14)
        lighting = QComboBox()
        for preset, title in (('original', 'Оригинал'), ('evening', 'Закат'), ('fog', 'Туман')):
            lighting.addItem(tr(title), preset)
        lighting.setCurrentIndex(lighting.findData(self.manager.settings.map_lighting))
        lighting.setToolTip(tr('Освещение при следующем запуске игры. Доступно на Рудниках, на Протоке и на Виноградниках.'))
        self.fields['map_lighting'] = lighting
        game_form.addRow(tr('Освещение карт'), lighting)
        from .desktop_hangars import HangarPicker
        self.hangar_picker = HangarPicker()
        game_form.addRow(tr('Ангар'), self.hangar_picker)

        key_preset = QComboBox()
        for preset, title in (('numpad', 'Обычная (Numpad)'), ('laptop', 'Ноутбук (без Numpad)')):
            key_preset.addItem(tr(title), preset)
        key_preset.setCurrentIndex(key_preset.findData(self.manager.settings.keyboard_preset))
        key_preset.setToolTip(tr('Набор клавиш песочницы по умолчанию при сбросе управления.'))
        self.fields['keyboard_preset'] = key_preset
        game_form.addRow(tr('Клавиши песочницы'), key_preset)
        game_layout.addLayout(game_form)
        column.addWidget(game_card)

        # Card 3: Paths & Utilities
        paths_card = QFrame()
        paths_card.setObjectName('panel')
        paths_layout = QVBoxLayout(paths_card)
        paths_layout.setContentsMargins(16, 14, 16, 14)
        paths_layout.setSpacing(10)
        paths_layout.addWidget(label(tr('ПАПКИ И УТИЛИТЫ'), 'sectionTag'))
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(14)
        for key, title in (('game', tr('Сборка WoT Blitz 11.22')), ('client', tr('Клиент Solbreaker')), ('state', tr('Данные сервера'))):
            self.path_field(form, key, title)
        self.hangar_picker.bind(self.fields['client'])
        if sys.platform != 'win32':
            self.path_field(form, 'proton', tr('Файл Proton'), 'file')
            self.path_field(form, 'steam', tr('Папка Steam (необязательно)'))
        self.path_field(form, 'backups', tr('Резервные копии'))
        paths_layout.addLayout(form)

        utils_row = QHBoxLayout()
        utils_row.setSpacing(8)
        utils_row.addWidget(button(tr('Открыть мастер установки'), self.start_wizard))
        utils_row.addWidget(button(tr('Карты Blitz 7.8…'), self.install_classic_maps))
        utils_row.addWidget(button(tr('Танки WoT (опционально)…'), self.install_wot_pc_assets))
        utils_row.addWidget(button(tr('Очистить кеш WoT'), self.clear_wot_cache))
        if sys.platform == 'win32':
            utils_row.addWidget(button(tr('Создать ярлык на рабочем столе'), self.create_windows_shortcut))
        utils_row.addStretch()
        paths_layout.addLayout(utils_row)
        column.addWidget(paths_card)

        # Card 4: Collapsible Advanced section
        adv_toggle_row = QHBoxLayout()
        self._advanced_expanded = False
        self.advanced_toggle = button(tr('Дополнительно (для опытных) ▾'), self._toggle_advanced)
        adv_toggle_row.addWidget(self.advanced_toggle)
        adv_toggle_row.addStretch()
        column.addLayout(adv_toggle_row)

        self.advanced_card = QFrame()
        self.advanced_card.setObjectName('panel')
        adv_layout = QVBoxLayout(self.advanced_card)
        adv_layout.setContentsMargins(16, 14, 16, 14)
        adv_layout.setSpacing(10)
        adv_layout.addWidget(label(tr('СЕТЬ, ШЕЙДЕРЫ И ДИАГНОСТИКА'), 'sectionTag'))

        self.dx11_shaders = QCheckBox(tr('DX11-шейдеры (ACES, Bloom, SSAO)'))
        self.dx11_shaders.setToolTip(tr('Экспериментальный постпроцессинг в d3d11.dll. По умолчанию выключен.'))
        self.dx11_shaders.setChecked(self.manager.settings.dx11_shaders)
        adv_layout.addWidget(self.dx11_shaders)

        ports_row = QHBoxLayout()
        ports_row.setSpacing(10)
        ports_row.addWidget(label(tr('Локальный IPv4'), 'muted'))
        self.fields['host'] = QLineEdit(self.manager.settings.host)
        self.fields['host'].setFixedWidth(145)
        ports_row.addWidget(self.fields['host'])
        for key, title, maximum in (('http_port', tr('HTTP-порт'), 65535), ('login_port', tr('UDP-порт входа'), 65533)):
            ports_row.addSpacing(6)
            ports_row.addWidget(label(title, 'muted'))
            spin = QSpinBox()
            spin.setRange(1024, maximum)
            spin.setValue(getattr(self.manager.settings, key))
            spin.setAccessibleName(title)
            spin.setFixedWidth(100)
            self.fields[key] = spin
            ports_row.addWidget(spin)
        ports_row.addStretch()
        adv_layout.addLayout(ports_row)

        adv_form = QFormLayout()
        adv_form.setVerticalSpacing(8)
        adv_form.setHorizontalSpacing(14)
        self.path_field(adv_form, 'network', tr('Сетевой TOML'), 'file')
        adv_layout.addLayout(adv_form)

        adv_actions = QHBoxLayout()
        adv_actions.setSpacing(8)
        adv_actions.addWidget(button(tr('Применить сетевой TOML'), lambda: self.execute('network')))
        self.prepare_maps_button = button(tr('Подготовить карты'), lambda: self.execute('prepare-maps'))
        self.prepare_maps_button.setToolTip(tr(
            'Запустить свой сервер и подготовить карты заранее. Можно начать игру в любой момент.'))
        adv_actions.addWidget(self.prepare_maps_button)
        self.benchmark_button = button(tr('Бенчмарк'), self.start_benchmark)
        adv_actions.addWidget(self.benchmark_button)
        adv_actions.addStretch()
        adv_layout.addLayout(adv_actions)
        self.map_preparation_status = label('', 'muted')
        adv_layout.addWidget(self.map_preparation_status)
        self.advanced_card.hide()
        column.addWidget(self.advanced_card)
        column.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        outer_layout.addWidget(scroll, 1)

        # Sticky bottom action bar
        bar = QFrame()
        bar.setObjectName('launchDock')
        actions = QHBoxLayout(bar)
        actions.setContentsMargins(16, 10, 16, 10)
        actions.setSpacing(10)
        actions.addStretch()
        actions.addWidget(button(tr('Сохранить параметры'), self.save, True))
        outer_layout.addWidget(bar)
        self.stack.addWidget(outer)

    def _toggle_advanced(self):
        self._advanced_expanded = not self._advanced_expanded
        self.advanced_card.setVisible(self._advanced_expanded)
        self.advanced_toggle.setText(tr(
            'Дополнительно (для опытных) ▴' if self._advanced_expanded else 'Дополнительно (для опытных) ▾'
        ))

    def log_page(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        top_bar.addWidget(label(tr('Диагностика, фильтры по процессам и выгрузка баг-репорта'), 'muted'), 1)
        self.copy_errors_button = button(tr('Копировать ошибки'), self.copy_log_errors)
        self.bugreport_button = button(tr('Собрать баг-репорт (.zip)'), self.export_bugreport, True)
        self.open_logs_folder_button = button(tr('Папка логов'), self.open_logs_folder)
        top_bar.addWidget(self.copy_errors_button)
        top_bar.addWidget(self.bugreport_button)
        top_bar.addWidget(self.open_logs_folder_button)
        column.addLayout(top_bar)

        passport = QFrame()
        passport.setObjectName('passportCard')
        p_layout = QHBoxLayout(passport)
        p_layout.setContentsMargins(14, 10, 14, 10)
        p_layout.setSpacing(16)
        self.diag_labels = {}
        for key, title in (
            ('launcher', tr('Лаунчер')),
            ('client', tr('Клиент Blitz')),
            ('dll', 'd3d11.dll'),
            ('wot', tr('Ассеты WoT')),
            ('server', tr('Сервер')),
        ):
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(label(title, 'muted'))
            val = label('—')
            val.setWordWrap(False)
            val.setStyleSheet('font-weight: 600; font-size: 12px;')
            box.addWidget(val)
            p_layout.addLayout(box, 1)
            self.diag_labels[key] = val
        column.addWidget(passport)

        filters = QHBoxLayout()
        filters.setSpacing(6)
        self.log_src_buttons = {}
        for key, title in (
            ('all', tr('Лаунчер')),
            ('server', tr('Сервер')),
            ('client', tr('Клиент')),
        ):
            btn = QPushButton(title)
            btn.setObjectName('filterBtn')
            btn.setCheckable(True)
            btn.setChecked(key == 'all')
            btn.clicked.connect(lambda checked=False, src=key: self.set_log_source(src))
            filters.addWidget(btn)
            self.log_src_buttons[key] = btn

        filters.addSpacing(10)
        self.log_lvl_buttons = {}
        for key, title in (
            ('all', tr('Все')),
            ('warn', tr('Warn+')),
            ('err', tr('Ошибки')),
        ):
            btn = QPushButton(title)
            btn.setObjectName('filterBtn')
            btn.setCheckable(True)
            btn.setChecked(key == 'all')
            btn.clicked.connect(lambda checked=False, lvl=key: self.set_log_level(lvl))
            filters.addWidget(btn)
            self.log_lvl_buttons[key] = btn

        filters.addStretch()
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText(tr('Поиск в логе…'))
        self.log_search.setFixedWidth(210)
        self.log_search.textChanged.connect(self.apply_log_filter)
        filters.addWidget(self.log_search)
        column.addLayout(filters)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2500)
        self.log.setFont(QFont('Monospace', 10))
        column.addWidget(self.log, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(button(tr('Обновить журнал сервера'), self.load_log))
        self.benchmark_report_button = button(tr('Открыть отчёт бенчмарка'), self.open_benchmark_report)
        actions.addWidget(self.benchmark_report_button)
        self.benchmark_submit_button = button(tr('Отправить результат'), self.submit_benchmark)
        actions.addWidget(self.benchmark_submit_button)
        self.benchmark_stop_button = button(tr('Остановить'), self.stop_benchmark)
        actions.addWidget(self.benchmark_stop_button)
        self.benchmark_metrics = label('', 'benchmarkMetrics')
        self.benchmark_metrics.setToolTip(tr('ОЗУ и ЦП бенчмарка и процессов арен. ЦП 100% — одно логическое ядро.'))
        actions.addWidget(self.benchmark_metrics)
        actions.addStretch(1)
        column.addLayout(actions)
        self.stack.addWidget(page)

    def replays_page(self):
        column = self.page()
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label(tr('Записанные бои (.wotbreplay) и просмотр траекторий'), 'muted'), 1)
        top.addWidget(button(tr('Открыть файл…'), self.select_replay))
        self.replay_folder_button = button(tr('Папка реплеев'), self.open_replay_folder)
        top.addWidget(self.replay_folder_button)
        column.addLayout(top)

        self.replays_container = QFrame()
        self.replays_container.setObjectName('panel')
        self.replays_list_layout = QVBoxLayout(self.replays_container)
        self.replays_list_layout.setContentsMargins(14, 12, 14, 12)
        self.replays_list_layout.setSpacing(8)
        column.addWidget(self.replays_container)
        column.addStretch()

    def refresh_replays(self):
        layout = getattr(self, 'replays_list_layout', None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        directory = self.replay_directory()
        files = []
        if directory.is_dir():
            try:
                files = sorted(
                    (p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in ('.wotbreplay', '.wotreplay')),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )[:15]
            except OSError:
                files = []
        if not files:
            layout.addWidget(label(tr('Реплеи пока не найдены. После боя они появятся здесь автоматически.'), 'muted'))
            return
        for path in files:
            row_w = QWidget()
            row_w.setStyleSheet('background: transparent;')
            row = QHBoxLayout(row_w)
            row.setContentsMargins(4, 4, 4, 4)
            row.setSpacing(10)
            try:
                st = path.stat()
                meta = f'{st.st_size / (1 << 20):.1f} МиБ · {datetime.fromtimestamp(st.st_mtime).strftime("%d.%m %H:%M")}'
            except OSError:
                meta = ''
            info = QVBoxLayout()
            info.setSpacing(1)
            name_lbl = label(path.stem)
            name_lbl.setStyleSheet('font-weight: 600;')
            info.addWidget(name_lbl)
            if meta:
                info.addWidget(label(meta, 'muted'))
            row.addLayout(info, 1)
            row.addWidget(button(tr('Смотреть'), lambda checked=False, p=str(path): self._play_replay_file(p)))
            row.addWidget(button(tr('Траектория'), lambda checked=False, p=str(path): self._view_replay_file(p)))
            layout.addWidget(row_w)

    def _play_replay_file(self, path):
        if not self.save(play_mode='local' if self.own.isChecked() else 'remote'):
            return
        if not self.require_wot_pc_assets():
            return
        try:
            self.manager.run('play', replay=path)
        except (OSError, ValueError) as error:
            self.error(error)
        self.poll()

    def _view_replay_file(self, path):
        if self.replay_view_task is not None:
            return
        settings = self.manager.settings
        client = Path(settings.client).expanduser()/'client' if settings.client else None
        game = Path(settings.game).expanduser() if settings.game else None
        roots = tuple(root for root in (client, game) if root is not None)
        target = self.config.expanduser().absolute().with_name('replay-preview.html')
        self.replay_view_button.setText(tr('Готовим траекторию…'))
        self.replay_view_button.setEnabled(False)
        executor = ThreadPoolExecutor(max_workers=1)
        self.replay_view_task = executor.submit(write_replay_preview, path, roots, target)
        executor.shutdown(wait=False)

    def _diagnostic_snapshot(self):
        settings = self.manager.settings
        lab = Path(settings.client).expanduser()
        dll = lab/'client'/'d3d11.dll'
        dll_ok = dll.is_file()
        dll_text = f'✓ {dll.stat().st_size // 1024} КиБ' if dll_ok else tr('✗ не найден')
        try:
            from .wot_pc.required import assets_ready
            wot_ok = prepared_client(settings) and assets_ready(lab.resolve())
            wot_text = tr('✓ Установлены') if wot_ok else tr('Опционально')
        except Exception:
            wot_ok = False
            wot_text = '—'
        srv_status = self.manager.server_status()
        proc = getattr(self.manager.server, 'process', None)
        pid = getattr(proc, 'pid', None) if (self.manager.server and self.manager.server.running) else None
        srv_text = f'● PID {pid}' if pid else tr(srv_status)
        build_short = COMPATIBILITY.replace('Compatible with build ', '').split('_')[0]
        return {
            'launcher': (__version__, True),
            'client': (build_short if prepared_client(settings) else tr('Не установлен'), prepared_client(settings)),
            'dll': (dll_text, dll_ok),
            'wot': (wot_text, True),
            'server': (srv_text, bool(pid) or srv_status == 'Сервер работает'),
        }

    def refresh_diagnostics(self):
        if not hasattr(self, 'diag_labels'):
            return
        snap = self._diagnostic_snapshot()
        for key, (text, ok) in snap.items():
            lbl = self.diag_labels.get(key)
            if lbl is None:
                continue
            lbl.setText(text)
            if key in ('dll', 'wot', 'server'):
                color = '#6ee7b7' if ok else ('#fcd34d' if key == 'wot' else '#968eae')
                lbl.setStyleSheet(f'font-weight: 600; font-size: 12px; color: {color};')

    def set_log_source(self, source):
        self.log_source = source
        for key, btn in self.log_src_buttons.items():
            btn.setChecked(key == source)
        self.apply_log_filter()

    def set_log_level(self, level):
        self.log_level = level
        for key, btn in self.log_lvl_buttons.items():
            btn.setChecked(key == level)
        self.apply_log_filter()

    def _raw_log_text(self):
        if self.log_source == 'server':
            try:
                return read_log(self.manager.settings.state)
            except OSError:
                return ''
        if self.log_source == 'client':
            client_dir = Path(self.manager.settings.client).expanduser()
            candidates = (
                client_dir/'private'/'launcher-client.log',
                PROJECT/'private'/'launcher-client.log',
                client_dir/'launcher-client.log',
                Path(self.manager.settings.state).expanduser()/'launcher-client.log',
            )
            for path in candidates:
                if path.is_file():
                    return log_tail(path, lines=600)
            return tr('Лог запуска клиента пока пуст.')
        return '\n'.join(self.log_entries)

    def apply_log_filter(self):
        raw = self._raw_log_text()
        if not raw and self.log_source == 'all':
            return
        query = self.log_search.text().strip().lower() if hasattr(self, 'log_search') else ''
        out = []
        for line in raw.splitlines():
            low = line.lower()
            if self.log_level == 'err' and not any(k in low for k in ('error', 'traceback', 'exception', 'failed', 'ошибка', 'errno', 'fatal')):
                continue
            if self.log_level == 'warn' and not any(k in low for k in ('warn', 'error', 'traceback', 'exception', 'failed', 'ошибка', 'errno', 'timeout', 'fatal')):
                continue
            if query and query not in low:
                continue
            out.append(line)
        self.log.setPlainText('\n'.join(out[-1500:]))

    def copy_log_errors(self):
        snap = self._diagnostic_snapshot()
        header = [
            f'Solbreaker {__version__} | OS: {platform.system()} {platform.release()} ({platform.machine()})',
            ' | '.join(f'{k}={v[0]}' for k, v in snap.items()),
            '---',
        ]
        raw = self._raw_log_text()
        err_lines = [
            line for line in raw.splitlines()
            if any(k in line.lower() for k in ('error', 'traceback', 'exception', 'failed', 'ошибка', 'errno', 'warn', 'timeout', 'fatal'))
        ][-80:]
        if not err_lines:
            err_lines = raw.splitlines()[-40:]
        QApplication.clipboard().setText('\n'.join(header + err_lines))
        self.manager.notice = tr('Сводка и ошибки скопированы в буфер обмена.')
        self.poll()

    def open_logs_folder(self):
        state_dir = Path(self.manager.settings.state).expanduser()
        target = state_dir if state_dir.is_dir() else PROJECT
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def export_bugreport(self):
        entries = _bugreport_entries(self.manager.settings, self._diagnostic_snapshot(), self.log_entries)
        names = ', '.join(sorted(entries))
        confirm = QMessageBox.question(
            self,
            tr('Собрать диагностический репорт'),
            tr('В архив войдут версии Solbreaker и ОС, список модов и последние строки логов ({files}). '
               'Пароли, ключи и база аккаунтов не включаются. Продолжить?').format(files=names),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        name = datetime.now().strftime('solbreaker-bugreport-%Y%m%d-%H%M%S.zip')
        path, _ = QFileDialog.getSaveFileName(
            self, tr('Сохранить баг-репорт'), str(Path(documents)/name), 'ZIP (*.zip)')
        if not path:
            return
        if not path.lower().endswith('.zip'):
            path += '.zip'
        try:
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                for rel, content in entries.items():
                    zf.writestr(rel, content)
        except OSError as error:
            self.error(error)
            return
        saved = Path(path)
        self.manager.notice = tr('Баг-репорт сохранён: {path}').format(path=saved.name)
        self.poll()
        box = QMessageBox(self)
        box.setWindowTitle(tr('Баг-репорт готов'))
        box.setText(tr('Архив сохранён: {path}').format(path=str(saved)))
        open_dir = box.addButton(tr('Открыть папку'), QMessageBox.ButtonRole.ActionRole)
        open_tg = box.addButton(tr('Открыть @solbreaker_dev'), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() == open_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(saved.parent)))
        elif box.clickedButton() == open_tg:
            QDesktopServices.openUrl(QUrl('https://t.me/solbreaker_dev'))

    def browse(self, key, kind):
        current = self.fields[key].text()
        if kind == 'file':
            path, _ = QFileDialog.getOpenFileName(self, tr('Выбрать файл'), current)
        else:
            path = QFileDialog.getExistingDirectory(self, tr('Выбрать папку'), current)
            if path and key in ('client', 'state') and not (Path(path)/'manifest.json').is_file():
                path = str(Path(path)/('SolbreakerClient' if key == 'client' else 'SolbreakerData'))
        if path:
            self.fields[key].setText(path)

    def collect_settings(self):
        values = asdict(self.manager.settings)
        for key, field in self.fields.items():
            if isinstance(field, QComboBox):
                values[key] = field.currentData()
            else:
                values[key] = field.value() if isinstance(field, QSpinBox) else field.text().strip()
        values['reuse_native'] = True
        values['sandbox'] = self.sandbox.isChecked()
        values['dx11_shaders'] = self.dx11_shaders.isChecked()
        return Settings(**values)

    def create_windows_shortcut(self):
        from .windows_shortcut import create_shortcut

        try:
            create_shortcut()
        except OSError:
            self.error('Не удалось создать ярлык Solbreaker.')
        else:
            self.manager.notice = 'Ярлык Solbreaker создан на рабочем столе.'
        self.poll()

    def _dismiss_classic_maps_banner(self):
        self._classic_maps_dismissed = True
        self.classic_maps_banner.hide()

    def install_classic_maps(self):
        if self.manager.busy:
            return
        client = self.fields['client'].text().strip()
        if not client or not (Path(client).expanduser() / 'manifest.json').is_file():
            self.error('Сначала подготовь клиент Solbreaker.')
            return
        from .desktop_classic_maps import ClassicMapsProgress
        dialog = ClassicMapsProgress(self, Path(client).expanduser())
        error = dialog.run()
        cancelled = dialog.worker.isInterruptionRequested()
        dialog.deleteLater()
        if error:
            QMessageBox.warning(self, tr('Классические карты Blitz 7.8'),
                                tr('Не удалось установить классические карты.') + '\n' + tr(error))
        elif not cancelled:
            self.manager.notice = 'Классические карты Blitz 7.8 установлены.'
        self.poll()

    def restore_t49_textures(self):
        from .client_t49_textures import restore

        if self.manager.busy:
            return
        client = self.fields['client'].text().strip()
        if not client or not (Path(client).expanduser()/'manifest.json').is_file():
            self.error('Сначала подготовь клиент Solbreaker.')
            return
        source = QFileDialog.getExistingDirectory(self, tr('Выбрать папку Steam depot от 15 июня 2022'))
        if not source:
            return
        try:
            restore(client, source)
        except (ValueError, OSError) as error:
            self.error(error)
        else:
            self.manager.notice = 'Текстуры T49 П восстановлены.'
        self.poll()

    def show_controls_guide(self):
        from .sandbox_bindings import sandbox_guide_rows
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('Возможности и управление — Solbreaker'))
        dialog.resize(620, 560)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(label(tr('Возможности Solbreaker'), 'heading'))
        title_box.addWidget(label(tr('Особые клавиши песочницы в бою (переназначение также доступно в настройках самой игры).'), 'muted'))
        top.addLayout(title_box, 1)

        preset_frame = QFrame()
        preset_frame.setObjectName('modeSwitch')
        pf_layout = QHBoxLayout(preset_frame)
        pf_layout.setContentsMargins(4, 4, 4, 4)
        pf_layout.setSpacing(4)
        btn_num = QPushButton(tr('Обычная (Numpad)'))
        btn_num.setObjectName('modeTab')
        btn_num.setCheckable(True)
        btn_num.setAutoDefault(False)
        btn_num.setDefault(False)
        btn_lap = QPushButton(tr('Ноутбук'))
        btn_lap.setObjectName('modeTab')
        btn_lap.setCheckable(True)
        btn_lap.setAutoDefault(False)
        btn_lap.setDefault(False)
        pf_layout.addWidget(btn_num)
        pf_layout.addWidget(btn_lap)
        top.addWidget(preset_frame, 0, Qt.AlignTop)
        layout.addLayout(top)

        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rows_host = QWidget()
        rows_layout = QVBoxLayout(rows_host)
        rows_layout.setContentsMargins(0, 4, 0, 4)
        rows_layout.setSpacing(8)
        scroll.setWidget(rows_host)
        layout.addWidget(scroll, 1)

        def rebuild(preset, *, persist=False):
            btn_num.setChecked(preset != 'laptop')
            btn_lap.setChecked(preset == 'laptop')
            while rows_layout.count():
                item = rows_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            lang = self.manager.settings.gui_language
            for key_label, action_title, desc in sandbox_guide_rows(preset, lang=lang):
                card = QFrame()
                card.setObjectName('panel')
                row = QHBoxLayout(card)
                row.setContentsMargins(14, 10, 14, 10)
                row.setSpacing(12)
                text_col = QVBoxLayout()
                text_col.setSpacing(2)
                t_lbl = label(action_title)
                t_lbl.setStyleSheet('font-weight: 600; font-size: 13px;')
                text_col.addWidget(t_lbl)
                text_col.addWidget(label(desc, 'muted'))
                row.addLayout(text_col, 1)
                badge = label(key_label)
                badge.setWordWrap(False)
                badge.setAlignment(Qt.AlignCenter)
                badge.setMinimumWidth(68)
                badge.setStyleSheet(
                    'background: rgba(204, 182, 255, 36); color: #e8e0ff;'
                    'border: 1px solid rgba(204, 182, 255, 95); border-radius: 7px;'
                    'padding: 5px 10px; font-weight: 700; font-size: 12px;')
                row.addWidget(badge, 0, Qt.AlignVCenter)
                rows_layout.addWidget(card)
            rows_layout.addStretch()
            if persist:
                if 'keyboard_preset' in self.fields:
                    cb = self.fields['keyboard_preset']
                    idx = cb.findData(preset)
                    if idx >= 0:
                        cb.setCurrentIndex(idx)
                try:
                    updated = replace(self.manager.settings, keyboard_preset=preset)
                    self.manager.update_settings(updated)
                    updated.save(self.config)
                    from .sandbox_bindings import sandbox_tooltip
                    self.sandbox.setToolTip(sandbox_tooltip(preset, lang=updated.gui_language))
                except (OSError, ValueError):
                    pass

        btn_num.clicked.connect(lambda: rebuild('numpad', persist=True))
        btn_lap.clicked.connect(lambda: rebuild('laptop', persist=True))
        rebuild(self.manager.settings.keyboard_preset, persist=False)

        foot = QHBoxLayout()
        foot.addWidget(label(tr(
            'Num — цифры справа на клавиатуре (включи Num Lock). Если их нет — выбери «Ноутбук».\n'
            'Редактор характеристик танков и пресеты — внутри «Боя с ботами» → Настройки боя.'
        ), 'muted'), 1)
        close_btn = button(tr('Закрыть'), dialog.accept, True)
        close_btn.setDefault(True)
        foot.addWidget(close_btn)
        layout.addLayout(foot)
        dialog.exec()

    def close_workshop(self):
        if self.workshop is not None:
            self.workshop.close()
            self.workshop = None

    def open_workshop(self):
        try:
            from .workshop.server import Workshop, locations
            settings = self.manager.settings
            if not prepared_client(settings) and not settings.game:
                self.error(tr('Сначала подготовь клиент через мастер установки.'))
                return
            paths = locations(settings)
            if self.workshop is not None and self.workshop.paths != paths:
                self.close_workshop()
            if self.workshop is None:
                self.workshop = Workshop(*paths, language=settings.gui_language)
            self.workshop.server.language = settings.gui_language
            if not QDesktopServices.openUrl(QUrl(self.workshop.url)):
                QMessageBox.information(self, tr('3D-мастерская'),
                                        tr('Открой в браузере {url}').format(url=self.workshop.url))
        except (OSError, ValueError, ImportError) as error:
            self.error(error)

    def manage_packs(self):
        settings = self.manager.settings
        if not prepared_client(settings):
            self.error(tr('Сначала подготовь клиент через мастер установки.'))
            return
        from .desktop_packs import PacksDialog
        lab = Path(settings.client).expanduser().resolve()
        dialog = PacksDialog(self, lab)
        dialog.exec()
        if dialog.changed and self.manager.server is not None and self.manager.server.running:
            self.manager.stop_server()
            self.manager.notice = tr('Сервер остановлен для подхвата изменений модов.')
            self.poll()

    def _refresh_env_button(self):
        try:
            count = len(parse_custom_env(self.manager.settings.custom_env))
        except ValueError:
            count = 0
        title = tr('Переменные')
        self.env_button.setText(f'  {title} ({count})' if count else f'  {title}')
        self.env_button.setToolTip(
            tr('Активных переменных окружения: {count}').format(count=count)
            if count else tr('Переменные окружения для запуска сервера и клиента')
        )

    def manage_env(self):
        dialog = EnvVarsDialog(self, self.manager.settings.custom_env)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            settings = replace(self.manager.settings, custom_env=dialog.value)
            self.manager.update_settings(settings)
            settings.save(self.config)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        self._refresh_env_button()
        count = len(parse_custom_env(settings.custom_env))
        self.manager.notice = (
            tr('Переменные окружения сохранены ({count}). Применятся при следующем запуске.').format(count=count)
            if count else tr('Переменные окружения очищены.')
        )
        self.poll()

    def clear_wot_cache(self):
        from .wot_pc.required import clear_package_cache, package_cache_size

        if self.manager.busy:
            return
        client = self.fields['client'].text().strip()
        if not client or not (Path(client).expanduser()/'manifest.json').is_file():
            self.error('Сначала подготовь клиент Solbreaker.')
            return
        try:
            size = package_cache_size(client)
        except (ValueError, OSError) as error:
            self.error(error)
            return
        if size <= 0:
            self.manager.notice = tr('Кеш пакетов WoT уже пуст.')
            self.poll()
            return
        size_text = (f'{size / (1024 ** 3):.2f} {tr("ГБ")}'
                     if size >= 1024 ** 3
                     else f'{size / (1024 ** 2):.1f} {tr("МБ")}')
        reply = QMessageBox.question(
            self,
            tr('Очистить кеш WoT'),
            tr('Удалить кеш пакетов World of Tanks ({size})? '
               'Если позже появятся новые танки из WoT, пакеты придётся скачать заново.').format(size=size_text),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            clear_package_cache(client)
        except (ValueError, OSError) as error:
            self.error(error)
        else:
            self.manager.notice = tr('Кеш пакетов WoT очищен ({size}).').format(size=size_text)
        self.poll()

    def sync_fields(self):
        for key, field in self.fields.items():
            value = getattr(self.manager.settings, key)
            if isinstance(field, QSpinBox):
                field.setValue(value)
            elif isinstance(field, QComboBox):
                field.setCurrentIndex(field.findData(value))
            else:
                field.setText(value)
        self.sandbox.setChecked(self.manager.settings.sandbox)
        from .sandbox_bindings import sandbox_tooltip
        self.sandbox.setToolTip(sandbox_tooltip(
            self.manager.settings.keyboard_preset, lang=self.manager.settings.gui_language))
        self.dx11_shaders.setChecked(self.manager.settings.dx11_shaders)

    def save(self, **changes):
        try:
            settings = replace(self.collect_settings(), **changes)
            self.manager.update_settings(settings)
            settings.save(self.config)
            from .sandbox_bindings import sandbox_tooltip
            self.sandbox.setToolTip(sandbox_tooltip(
                settings.keyboard_preset, lang=settings.gui_language))
            self.manager.notice = tr('Параметры сохранены')
            self.refresh_status()
            return True
        except (OSError, ValueError) as error:
            self.error(error)
            return False

    def execute(self, action, **changes):
        if self.save(**changes):
            try:
                self.manager.run(action)
            except (OSError, ValueError) as error:
                self.error(error)
        self.poll()

    def start_wizard(self, *, reuse_client=False):
        if self.manager.busy:
            self.error(tr('Дождись завершения текущей операции.'))
            return
        if self.save():
            self.wizard = SetupWizard(self, self.own.isChecked(), reuse_client=reuse_client)
            self.wizard.finished.connect(self.wizard_closed)
            self.language_picker.setEnabled(False)
            self.wizard.open()

    def wizard_closed(self, result):
        if self.wizard is not None:
            self.wizard.deleteLater()
            self.wizard = None
        if result != QDialog.Accepted and getattr(self, '_restore_local_on_cancel', False):
            self._restore_local_on_cancel = False
            self.own.setChecked(True)
        else:
            self._restore_local_on_cancel = False
        self.refresh_server_choices()
        self.refresh_status()
        if self.stack.currentIndex() == 5 and (result == QDialog.Accepted or prepared_client(self.manager.settings)):
            self.exit_onboarding()

    def maybe_start_first_run_wizard(self):
        if os.environ.get('SOLBREAKER_NO_AUTO_WIZARD'):
            return
        if self.upgrade_available():
            return
        game, client, server = self.launch_requirements()
        if not (game and client) and self.wizard is None and not self.manager.busy:
            self.enter_onboarding()
        elif game and client and self.wizard is None and not self.manager.busy:
            self.retry_depot_cleanup()

    def retry_depot_cleanup(self):
        from .managed_depot import RECEIPT, pending_retirement
        receipt = self.config.parent/RECEIPT
        client = Path(self.manager.settings.client).expanduser()
        pending = pending_retirement(receipt, client, document(client/'manifest.json'))
        if not pending:
            return
        source, resources = pending
        lock = QLockFile(str(source.with_suffix('.lock')))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            return
        try:
            self.manager.run('cleanup-depot', depot=(receipt, resources))
        except (OSError, ValueError):
            lock.unlock()
        else:
            self.depot_cleanup_lock = lock

    def install_wot_pc_assets(self):
        settings = self.manager.settings
        if not prepared_client(settings):
            self.error(tr('Сначала подготовь клиент через мастер установки.'))
            return False
        return self.require_wot_pc_assets(force_dialog=True)

    def require_wot_pc_assets(self, *, force_dialog=False):
        settings = self.manager.settings
        if not prepared_client(settings):
            return True
        from .wot_pc.required import assets_ready
        lab = Path(settings.client).expanduser().resolve()
        if assets_ready(lab):
            if force_dialog:
                self.manager.notice = tr('Дополнительные танки World of Tanks уже установлены.')
                self.poll()
            return True
        if self.manager.busy:
            self.error(tr('Дождись завершения текущей операции.'))
            return False
        from .desktop_wot_pc import RequiredAssetsDialog
        if RequiredAssetsDialog(self, lab).exec() == QDialog.Accepted:
            if self.manager.server is not None and self.manager.server.running:
                self.manager.stop_server()
            self.manager.notice = tr('Дополнительные танки World of Tanks установлены.')
            self.poll()
            return True
        return False

    def upgrade_available(self):
        from .managed_depot import RECEIPT, previous_installation
        settings = self.manager.settings
        client = Path(settings.client).expanduser()
        return ((client/'private/upgrade-11.22/transaction.json').is_file()
                or (settings.state and (Path(settings.state).expanduser()/
                                        'private/upgrade-11.22/transaction.json').is_file())
                or previous_installation(client, settings.game, self.config.parent/RECEIPT) is not None)

    def upgrade_client(self):
        from .desktop_depot import UpgradeDialog
        from .managed_depot import RECEIPT
        if self.manager.busy or not self.save():
            return
        dialog = UpgradeDialog(self, self.manager.settings, self.config.parent/RECEIPT)
        if dialog.exec() == QDialog.Accepted and dialog.result_data:
            result = dialog.result_data
            self.fields['game'].setText(result['game'])
            if self.save(game=result['game']):
                self.manager.notice = tr('Файлы Blitz обновлены до 11.22.')
                if not result['upgraded']:
                    self.start_wizard(reuse_client=False)
                    if self.wizard is not None:
                        self.wizard.show_step(1)
        dialog.deleteLater()
        self.refresh_status()

    def primary_action(self):
        if self.upgrade_available():
            self.upgrade_client()
            return
        game, client, server = self.launch_requirements()
        if game and client and server:
            self.play()
        else:
            self.start_wizard(reuse_client=game and client)

    def require_stock_exe(self):
        if self.upgrade_available():
            self.upgrade_client()
            return False
        settings = self.manager.settings
        if not prepared_client(settings):
            return True
        from .client_dll import StockExecutableRestoreError, restore_stock_executable
        from .connection import ensure_lab
        lab = Path(settings.client).expanduser().resolve()
        try:
            lab, manifest = ensure_lab(lab)
            restore_stock_executable(lab, manifest)
            return True
        except StockExecutableRestoreError:
            pass
        except (OSError, ValueError, KeyError):
            return True
        if self.manager.busy:
            self.error(tr('Дождись завершения текущей операции.'))
            return False
        from .desktop_wot_pc import RestoreStockExeDialog
        if RestoreStockExeDialog(self, lab).exec() == QDialog.Accepted:
            return True
        return False

    def require_native_dlls(self):
        missing = missing_windows_native_files(self.manager.settings.client)
        if not missing:
            return True
        files = ', '.join(missing)
        QMessageBox.warning(
            self, tr('Отсутствуют системные библиотеки Solbreaker'),
            tr('Не найдены файлы: {files}\nв папке {folder}.\n\n'
               'Проверь журнал Защитника Windows: если файлы попали в карантин, восстанови их '
               'или переустанови Solbreaker из официального релиза.').format(
                files=files, folder=str(PROJECT)))
        return False

    def play(self):
        if self.require_native_dlls() and self.require_stock_exe():
            self.execute('play', play_mode='local' if self.own.isChecked() else 'remote')

    def replay_directory(self):
        lab = Path(self.manager.settings.client).expanduser()
        documents = document(lab/'manifest.json').get('documents') or lab/'documents'
        return Path(documents)/'DAVAProject/replays'

    def select_replay(self):
        directory = self.replay_directory()
        path, _ = QFileDialog.getOpenFileName(self, tr('Открыть реплей…'),
            str(directory if directory.is_dir() else Path.home()), tr('Реплеи Blitz (*.wotbreplay)'))
        if not path or not self.save(play_mode='local' if self.own.isChecked() else 'remote'):
            return
        if not self.require_stock_exe():
            return
        try:
            self.manager.run('play', replay=path)
        except (OSError, ValueError) as error:
            self.error(error)
        self.poll()

    def select_replay_view(self):
        if self.replay_view_task is not None:
            return
        directory = self.replay_directory()
        path, _ = QFileDialog.getOpenFileName(self, tr('Посмотреть траекторию…'),
            str(directory if directory.is_dir() else Path.home()), tr('Реплеи Blitz (*.wotbreplay)'))
        if not path:
            return
        settings = self.manager.settings
        client = Path(settings.client).expanduser()/'client' if settings.client else None
        game = Path(settings.game).expanduser() if settings.game else None
        roots = tuple(root for root in (client, game) if root is not None)
        target = self.config.expanduser().absolute().with_name('replay-preview.html')
        self.replay_view_button.setText(tr('Готовим траекторию…'))
        self.replay_view_button.setEnabled(False)
        executor = ThreadPoolExecutor(max_workers=1)
        self.replay_view_task = executor.submit(write_replay_preview, path, roots, target)
        executor.shutdown(wait=False)

    def finish_replay_view(self):
        task, self.replay_view_task = self.replay_view_task, None
        self.replay_view_button.setText(tr('Посмотреть траекторию…'))
        self.replay_view_button.setEnabled(True)
        try:
            target = task.result()
        except (OSError, ValueError, ReplayError, ViewerError) as error:
            self.error(tr('Не удалось построить траекторию. {detail}').format(detail=error))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.error(tr('Не удалось открыть просмотрщик реплеев.'))

    def open_replay_folder(self):
        directory = self.replay_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self.error(error)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            self.error(tr('Папка реплеев недоступна.'))

    def share_lan(self):
        if not self.save():
            return
        adapters = discovery_interfaces()
        options = [f'{name} ({interface.ip})' for name, interface, _ in adapters]
        options.append(tr('Только на этом компьютере'))
        choice, accepted = QInputDialog.getItem(self, 'Solbreaker', tr('Через какую сеть открыть сервер?'),
                                                 options, 0, False)
        if accepted:
            choices = [(str(interface.ip), scope) for _, interface, scope in adapters]
            choices.append(('127.0.0.1', '127.0.0.0/8'))
            try:
                self.manager.run('lan', interface=choices[options.index(choice)])
            except (OSError, ValueError) as error:
                self.error(error)
            self.poll()

    def toggle_local_server(self):
        owned = self.manager.server is not None and self.manager.server.running
        if owned:
            self.stop_server()
        else:
            self.execute('server')

    def stop_server(self):
        self.manager.stop_server()
        self.poll()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, tr('Сохранить подключение для друга'), 'solbreaker-connection.json',
                                             tr('Файл подключения (*.json)'), options=QFileDialog.DontConfirmOverwrite)
        if path:
            if Path(path).exists():
                self.error(tr('Выбери новое имя файла подключения.'))
                return
            try:
                self.manager.update_settings(self.collect_settings())
                self.manager.run('export', output=path)
            except (OSError, ValueError) as error:
                self.error(error)

    def load_log(self):
        try:
            self.log.setPlainText(tr(read_log(self.manager.settings.state)))
        except OSError as error:
            self.error(error)

    def launch_requirements(self):
        settings = self.manager.settings
        client = document(Path(settings.client).expanduser()/'manifest.json')
        game = Path(client.get('game') or settings.game).expanduser()
        server = (prepared_server(settings) if self.own.isChecked() else
                  bool(settings.server_url.strip() or document(remote_profile(settings)).get('server_id')))
        return (has_prepared_copy(settings.client) or (game/'wotblitz.exe').is_file(),
                prepared_client(settings) and not self.upgrade_available(), server)

    def submit_benchmark(self):
        path = self.manager.benchmark_report
        if path is None or self.benchmark_submit_task is not None:
            return
        try:
            summary = benchmark_submission.public_summary(path.with_suffix('.json'))
        except benchmark_submission.SubmissionError as error:
            self.error(error)
            return
        consent = tr('В таблице сообщества будут видны модель процессора, ОС, число логических ядер, объём ОЗУ, версии Solbreaker и игры, параметры и результаты прогонов. Отправить результат?')
        if QMessageBox.question(self, tr('Отправить результат'), consent, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        executor = ThreadPoolExecutor(max_workers=1)
        self.benchmark_submit_task = executor.submit(benchmark_submission.submit, summary)
        executor.shutdown(wait=False)
        self.manager.notice = 'Отправляем результат…'
        self.poll()

    def finish_benchmark_submission(self):
        task, self.benchmark_submit_task = self.benchmark_submit_task, None
        try:
            duplicate = task.result()
        except benchmark_submission.SubmissionError as error:
            self.manager.notice = str(error)
        else:
            self.manager.notice = ('Этот результат уже в таблице.' if duplicate
                                   else 'Результат опубликован в таблице сообщества.')

    def stop_benchmark(self):
        self.manager.stop_benchmark()
        self.poll()

    def show_benchmark_progress(self):
        job = self.manager.job
        active = job is not None and job.action == 'benchmark'
        self.benchmark_stop_button.setVisible(active)
        self.benchmark_metrics.setVisible(active)
        if not active:
            return
        self.benchmark_stop_button.setEnabled(not job.stopping)
        progress = job.progress
        remaining = progress.get('remaining_seconds')
        cpu = progress.get('cpu_percent')
        rss = progress.get('rss_bytes')
        eta = '—'
        if remaining is not None and not job.stopping:
            hours, seconds = divmod(remaining, 3600)
            minutes, seconds = divmod(seconds, 60)
            eta = f'≈ {hours:02d}:{minutes:02d}:{seconds:02d}'
        memory = '—' if rss is None else f'{rss / (1 << 30):.2f} {tr("ГиБ")}'
        processor = '—' if cpu is None else f'{cpu:.0f}%'
        self.benchmark_metrics.setText(tr('Осталось {eta} · ОЗУ {memory} · ЦП {cpu}').format(
            eta=eta, memory=memory, cpu=processor))

    def open_benchmark_report(self, *, automatic=False):
        path = self.manager.benchmark_report
        if path is None or not path.is_file() or QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            return
        message = 'Не удалось открыть HTML-отчёт.'
        if automatic:
            self.log.appendPlainText(tr(message))
        else:
            self.error(message)

    def change_update_channel(self):
        try:
            updates.save_channel(self.config, self.update_channel.currentData())
        except (OSError, ValueError) as error:
            channel = updates.load_channel(self.config, __version__)
            self.update_channel.blockSignals(True)
            self.update_channel.setCurrentIndex(self.update_channel.findData(channel))
            self.update_channel.blockSignals(False)
            self.error(error)

    def start_benchmark(self):
        if self.manager.busy or not self.save():
            return
        if self.benchmark_dialog is None:
            self.benchmark_dialog = BenchmarkDialog(self)
        dialog = self.benchmark_dialog
        if not dialog.exec():
            return
        name = datetime.now().strftime('solbreaker-benchmark-%Y%m%d-%H%M%S.json')
        documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        path, _ = QFileDialog.getSaveFileName(self, tr('Выбрать файл отчёта'),
                                            str(Path(documents)/name), 'JSON (*.json)',
                                            options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() != '.json':
            path = path.with_suffix('.json')
        try:
            self.manager.run('benchmark', benchmark=(path, dialog.options))
        except (OSError, ValueError) as error:
            self.error(error)
        else:
            self.select(3)
        self.poll()

    def start_update(self):
        if not self.update_kind or self.update_task is not None:
            return
        if self.manager.busy or self.wizard is not None:
            self.error(tr('Дождись завершения текущей операции.'))
            return
        if not self.save():
            return
        self.update_phase = 'check'
        self.update_button.setEnabled(False)
        if hasattr(self, 'offline_update_button'):
            self.offline_update_button.setEnabled(False)
        self.update_channel.setEnabled(False)
        executor = ThreadPoolExecutor(max_workers=1)
        self.update_task = executor.submit(
            updates.check_release, __version__, self.update_kind,
            channel=self.update_channel.currentData())
        executor.shutdown(wait=False)
        self.show_update_progress('Ищем обновление…', None, None, None)
        self.poll()

    def start_offline_update(self):
        if not self.update_kind or self.update_task is not None:
            return
        if self.manager.busy or self.wizard is not None:
            self.error(tr('Дождись завершения текущей операции.'))
            return
        downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, tr('Выбрать архив обновления Solbreaker'), downloads, tr('Архив обновления (*.zip)'))
        if not path:
            return
        client = self.manager.client
        if ((client is not None and client.poll() is None)
                or self.manager.server_status() in ('Сервер работает', 'Сервер запускается',
                                                    'Сервер запущен отдельно',
                                                    'Не удалось проверить состояние сервера')):
            self.error(tr('Закрой игру и останови локальный сервер перед обновлением.'))
            return
        prompt = tr('Установить обновление из файла «{name}»? Личные данные и настройки сохранятся.').format(
            name=Path(path).name)
        if QMessageBox.question(self, tr('Офлайн-обновление'), prompt,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if not self.save():
            return
        self.update_phase = 'install'
        self.stack.setEnabled(False)
        self.update_button.setEnabled(False)
        if hasattr(self, 'offline_update_button'):
            self.offline_update_button.setEnabled(False)
        self.update_channel.setEnabled(False)
        self.theme_picker.setEnabled(False)
        self.language_picker.setEnabled(False)
        executor = ThreadPoolExecutor(max_workers=1)
        self.update_task = executor.submit(
            updates.prepare_from_archive, PROJECT, __version__, self.update_kind, path,
            progress=self.report_update_progress)
        executor.shutdown(wait=False)
        self.show_update_progress('Распаковываем и проверяем файлы…', None, None, None)
        self.poll()

    def _begin_update_install(self):
        client = self.manager.client
        if ((client is not None and client.poll() is None)
                or self.manager.server_status() in ('Сервер работает', 'Сервер запускается',
                                                    'Сервер запущен отдельно',
                                                    'Не удалось проверить состояние сервера')):
            self.error(tr('Закрой игру и останови локальный сервер перед обновлением.'))
            return
        self.update_phase = 'install'
        self.stack.setEnabled(False)
        self.update_button.setEnabled(False)
        if hasattr(self, 'offline_update_button'):
            self.offline_update_button.setEnabled(False)
        self.update_channel.setEnabled(False)
        self.theme_picker.setEnabled(False)
        self.language_picker.setEnabled(False)
        executor = ThreadPoolExecutor(max_workers=1)
        self.update_task = executor.submit(updates.prepare, PROJECT, __version__, self.update_kind,
                                            channel=self.update_channel.currentData(),
                                            progress=self.report_update_progress)
        executor.shutdown(wait=False)
        self.show_update_progress('Скачиваем обновление…', None, None, None)
        self.poll()

    def report_update_progress(self, message, completed=None, total=None, speed=None):
        self.update_progress.emit(message, completed, total, speed)

    @Slot(str, object, object, object)
    def show_update_progress(self, message, completed, total, speed):
        if self.update_task is None:
            return
        self.update_detail = tr(message)
        self.progress.setAccessibleName(tr(message))
        self.progress.setRange(0, 1000 if total else 0)
        if total:
            percent = completed * 100 // total
            self.progress.setValue(completed * 1000 // total)
            self.update_detail = self.update_detail.removesuffix('…') + tr(' — {percent}% · {done:.1f} / {total:.1f} МБ').format(
                percent=percent, done=completed/(1 << 20), total=total/(1 << 20))
            if speed is not None:
                self.update_detail += tr(' · {speed:.1f} МБ/с').format(speed=speed/(1 << 20))
        self.notice.setText(self.update_detail)
        self.notice.show()

    def finish_update(self):
        task = self.update_task
        phase = getattr(self, 'update_phase', 'install')
        self.update_task = None
        self.update_detail = ''
        self.progress.setRange(0, 0)
        self.stack.setEnabled(True)
        self.update_button.setEnabled(True)
        if hasattr(self, 'offline_update_button'):
            self.offline_update_button.setEnabled(True)
        self.update_channel.setEnabled(True)
        self.theme_picker.setEnabled(True)
        self.language_picker.setEnabled(True)
        try:
            release = task.result()
        except Exception as error:
            self.log.appendPlainText(str(error))
            self.error(friendly_error(error) or 'Не удалось подготовить обновление. Подробности в журнале.')
            return
        if release is None:
            if hasattr(self, 'version_check_badge'):
                self.version_check_badge.setText('✓')
                self.version_check_badge.show()
            self.manager.notice = 'Установлена последняя доступная версия.'
            return
        if phase == 'check':
            if hasattr(self, 'version_check_badge'):
                self.version_check_badge.setText('↑')
                self.version_check_badge.setStyleSheet(
                    'background: #2d2346; color: #e2d8ff; border: 1px solid #c4b5fd;'
                    'border-radius: 8px; font-size: 9px; font-weight: 700;')
                self.version_check_badge.show()
            size_mb = release.size / (1 << 20)
            prompt = tr('Доступна версия {new} (установлена {cur}, {size:.1f} МБ). Скачать и установить обновление?').format(
                new=release.version, cur=__version__, size=size_mb)
            if QMessageBox.question(self, tr('Доступно обновление'), prompt,
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self._begin_update_install()
            else:
                self.manager.notice = tr('Обновление отложено.')
            return
        if self.close():
            QApplication.instance().exit(updates.RESTART)

    def poll(self):
        job = self.manager.job
        lines = self.manager.drain()
        if self.depot_cleanup_lock is not None and not self.manager.busy:
            self.depot_cleanup_lock.unlock()
            self.depot_cleanup_lock = None
        if lines:
            self.log_entries.extend(lines)
            if len(self.log_entries) > 2500:
                self.log_entries = self.log_entries[-2500:]
            if self.log_source == 'all' and self.log_level == 'all' and not (hasattr(self, 'log_search') and self.log_search.text().strip()):
                self.log.appendPlainText('\n'.join(lines))
            elif self.log_source == 'all':
                self.apply_log_filter()
        if (job is not None and job.action == 'benchmark' and job is not self.manager.job
                and job.returncode != 130):
            self.open_benchmark_report(automatic=True)
        self.show_benchmark_progress()
        if self.wizard is not None and self.wizard.isVisible():
            self.wizard.update_job(lines)
        starting = self.manager.server is not None and self.manager.server.running and not self.manager.server.started
        if self.update_task is not None and self.update_task.done():
            self.finish_update()
        if self.replay_view_task is not None and self.replay_view_task.done():
            self.finish_replay_view()
        if self.update_result:
            if self.update_result == 'success':
                self.manager.notice = 'Solbreaker обновлён.'
            else:
                detail = log_tail(PROJECT/'runtime/launcher-update.log')
                self.log.appendPlainText(detail)
                self.manager.notice = (friendly_error(detail) or
                                       'Установка обновления не удалась. См. runtime/launcher-update.log.')
            self.update_result = ''
        if self.benchmark_submit_task is not None and self.benchmark_submit_task.done():
            self.finish_benchmark_submission()
        path = self.manager.benchmark_report
        report_ready = not self.manager.busy and path is not None and path.is_file()
        self.benchmark_report_button.setVisible(report_ready)
        self.benchmark_submit_button.setVisible(report_ready and path.with_suffix('.json').is_file())
        self.benchmark_submit_button.setEnabled(self.benchmark_submit_task is None)
        self.progress.setVisible(self.manager.busy or starting or self.update_task is not None)
        self.notice.setText(self.update_detail or tr(self.manager.notice))
        self.notice.setVisible(bool(self.update_detail) or self.manager.notice not in ('Выбери действие', 'Готово'))

    def refresh_status(self):
        local = self.own.isChecked()
        states = self.launch_requirements()
        ready = all(states)
        descriptions = (tr('Файлы игры найдены') if states[0] else tr('Нужно выбрать папку совместимой сборки'),
                        tr('Клиент Solbreaker установлен') if states[1] else tr('Нужно установить отдельный клиент Solbreaker'),
                        (tr('Свой сервер подготовлен') if local else tr('Подключение к серверу сохранено'))
                        if states[2] else (tr('Нужно подготовить свой сервер') if local else tr('Нужно указать адрес или файл подключения')))
        for (mark, text), complete, description in zip(self.checks, states, descriptions):
            mark.setText('✓' if complete else '○')
            text.setText(description)
        self.mode_help.setText(tr('Для боёв с ботами свой сервер запускается автоматически вместе с игрой.') if local
                               else tr('Для боёв с ботами используется выбранный сервер. Здесь запускается клиент.'))
        if self.upgrade_available():
            title, action = 'Установлена версия Blitz 11.21', 'Обновить до 11.22'
            help_text = 'Загрузим только изменения. Профиль и установленные моды сохранятся.'
            self.checks[1][1].setText(tr('Для игры нужно обновить клиент до 11.22'))
        elif ready:
            title, action = 'Можно начинать', 'Играть'
            help_text = ('Сервер запустится автоматически, затем откроется игра.' if local
                         else 'Откроется клиент с выбранным подключением.')
        elif all(states[:2]):
            title, action = (('Настройка своего сервера', 'Настроить сервер') if local
                             else ('Подключение к серверу', 'Выбрать сервер'))
            help_text = ('Подготовим свой сервер для установленного клиента.' if local
                         else 'Укажи адрес, выбери файл подключения или найди сервер в сети.')
        else:
            title, action = 'Подготовим всё для первого запуска', 'Настроить игру'
            help_text = ('Мастер подготовит сервер для боёв с ботами и отдельный клиент.' if local
                         else 'Мастер подготовит клиент и подключение к выбранному серверу.')
        self.readiness_title.setText(tr(title))
        self.play_button.setText(tr(action))
        self.launch_help.setText(tr(help_text))
        if hasattr(self, 'banner'):
            self.banner.set_ready(ready)
        if hasattr(self, 'dock_dot'):
            dot_color = '#34d399' if ready else '#fbbf24'
            self.dock_dot.setStyleSheet(f'background: {dot_color}; border-radius: 5px;')
        if self.stack.currentIndex() == 3:
            self.refresh_diagnostics()
        wizard_open = self.wizard is not None and self.wizard.isVisible()
        self.language_picker.setEnabled(not self.manager.busy and not wizard_open and self.update_task is None)
        self.play_button.setEnabled(not self.manager.busy)
        if hasattr(self, 'classic_maps_banner'):
            from .desktop_classic_maps import missing_classic_maps
            show_classic = (states[1] and not self.upgrade_available()
                            and not self._classic_maps_dismissed
                            and missing_classic_maps(self.fields['client'].text()))
            self.classic_maps_banner.setVisible(show_classic)
        self.replay_view_button.setVisible(states[1])
        self.open_replay_button.setVisible(states[1])
        self.open_replay_button.setEnabled(not self.manager.busy)
        self.replay_folder_button.setVisible(states[1])
        self.remember_login.setEnabled(not self.manager.busy)
        self.server_choice.setEnabled(not self.manager.busy)
        self.server_setup_button.setEnabled(not self.manager.busy)
        status = self.manager.server_status()
        offline = status in ('Сервер остановлен', 'Ошибка запуска сервера')
        self.bot_mode_button.setVisible(local and states[2])
        self.bot_mode_button.setEnabled(offline and not self.manager.busy)
        self.bot_mode_button.setToolTip(
            tr('Режим и сложность ботов')
            if offline else tr('Когда сервер запущен, режим можно изменить в ангаре.'))
        can_prepare = local and self.manager.can_prepare_maps
        self.prepare_maps_button.setVisible(can_prepare)
        self.prepare_maps_button.setEnabled(not self.manager.busy and
            status in ('Сервер остановлен', 'Ошибка запуска сервера'))
        map_status = self.manager.map_preparation_status(tr) if local else ''
        self.map_preparation_status.setText(map_status)
        self.map_preparation_status.setVisible(bool(map_status))
        self.server_label.setText(tr(status))
        owned = self.manager.server is not None and self.manager.server.running
        self.sandbox.setEnabled(not owned and not self.manager.busy)
        self.benchmark_button.setEnabled(not self.manager.busy and states[0])
        self.start_button.setEnabled(not owned and not self.manager.busy and status in ('Сервер остановлен', 'Ошибка запуска сервера'))
        self.stop_button.setEnabled(owned)
        if hasattr(self, 'quick_server_button'):
            self.quick_server_button.setVisible(local and states[2])
            if owned:
                self.quick_server_button.setText(tr('● Сервер: Вкл'))
                self.quick_server_button.setEnabled(not self.manager.busy)
                self.quick_server_button.setStyleSheet(
                    'border-color: #34d399; color: #6ee7b7; font-weight: 600; padding: 0 14px;')
            elif status == 'Сервер запущен отдельно':
                self.quick_server_button.setText(tr('● Сервер (внеш.)'))
                self.quick_server_button.setEnabled(False)
                self.quick_server_button.setStyleSheet('padding: 0 14px;')
            else:
                self.quick_server_button.setText(tr('○ Сервер: Выкл'))
                self.quick_server_button.setEnabled(
                    not self.manager.busy and status in ('Сервер остановлен', 'Ошибка запуска сервера'))
                self.quick_server_button.setStyleSheet('padding: 0 14px;')
        self.share_lan_button.setEnabled(not self.manager.busy and
                                        status in ('Сервер остановлен', 'Ошибка запуска сервера'))

    def error(self, error):
        hint = friendly_error(error)
        if hint:
            self.log.appendPlainText(str(error))
        self.manager.notice = hint or str(error)
        QMessageBox.warning(self, 'Solbreaker', tr(self.manager.notice))

    def closeEvent(self, event):
        if self.update_task is not None:
            event.ignore()
            return
        try:
            self.manager.close()
        except ValueError as error:
            event.ignore()
            self.error(error)
        else:
            self.close_workshop()
            event.accept()


def run(config):
    if sys.platform == 'win32' and (PROJECT/updates.STAGING).exists():
        updates.retire_applied_update(PROJECT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName('Solbreaker')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    font = QFont('Segoe UI' if sys.platform == 'win32' else 'Inter', 10)
    font.setStyleStrategy(QFont.PreferAntialias)
    app.setFont(font)
    window = Window(config)
    window.show()
    QTimer.singleShot(0, window.maybe_start_first_run_wizard)
    return app.exec()
