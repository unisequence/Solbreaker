"""Mandatory World of Tanks asset preparation in the desktop launcher."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout

from .desktop import button, label
from .desktop_depot import DEPOT_PROGRESS, QR_ROW, qr_image
from .desktop_i18n import tr
from .wot_pc.required import install_required


class AssetInstall(QThread):
    status = Signal(str)
    steam_line = Signal(bytes)

    def __init__(self, lab, packages, parent):
        super().__init__(parent)
        self.lab = lab
        self.packages = packages
        self.result = False
        self.error = ''
        self.process = None
        self.process_lock = threading.Lock()

    def cancel(self):
        self.requestInterruption()
        with self.process_lock:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()

    def steam(self, argv):
        with TemporaryDirectory(prefix='solbreaker-wot-steam-') as session:
            with self.process_lock:
                if self.isInterruptionRequested():
                    return 1
                self.process = process = subprocess.Popen(
                    argv, cwd=session, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            try:
                with process.stdout:
                    for line in process.stdout:
                        # The white border of the QR code includes space-only lines.
                        self.steam_line.emit(line)
                return process.wait()
            finally:
                with self.process_lock:
                    self.process = None

    def run(self):
        try:
            install_required(self.lab, packages=self.packages, run_download=self.steam,
                             report=self.status.emit, cancelled=self.isInterruptionRequested)
        except Exception as error:
            self.error = ('Установка остановлена.' if self.isInterruptionRequested() else str(error))
        else:
            self.result = True


class RequiredAssetsDialog(QDialog):
    def __init__(self, parent, lab):
        super().__init__(parent)
        self.lab = Path(lab)
        self.worker = None
        self.qr_rows = None
        self.steam_error = ''
        self.setWindowTitle(tr('Танки World of Tanks — Solbreaker'))
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        layout.addWidget(label(tr('Установи танки World of Tanks'), 'heading'))
        layout.addWidget(label(tr('Они нужны для запуска игры. Первая загрузка занимает около 22 ГБ. '
                                  'Если у тебя уже установлен World of Tanks, выбери его папку res/packages.'), 'muted'))
        self.status = label('', 'muted')
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.qr = QLabel()
        self.qr.setAccessibleName(tr('QR-код входа в Steam'))
        self.qr.hide()
        layout.addWidget(self.qr, 0, Qt.AlignHCenter)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.close_button = button(tr('Закрыть'), self.reject)
        self.use_folder = button(tr('Выбрать пакеты WoT'), self.choose_packages)
        self.download = button(tr('Скачать и установить'), lambda: self.start(), True)
        row.addWidget(self.close_button)
        row.addStretch()
        row.addWidget(self.use_folder)
        row.addWidget(self.download)
        layout.addLayout(row)

    def choose_packages(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Выбрать пакеты WoT'))
        if selected:
            self.start(Path(selected))

    def start(self, packages=None):
        self.steam_error = ''
        self.qr_rows = None
        self.qr.clear()
        self.qr.hide()
        self.status.setToolTip('')
        self.download.setEnabled(False)
        self.use_folder.setEnabled(False)
        self.close_button.setText(tr('Остановить'))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker = AssetInstall(self.lab, packages, self)
        self.worker.status.connect(self.report)
        self.worker.steam_line.connect(self.show_steam_line)
        self.worker.finished.connect(self.finished_install)
        self.worker.start()

    def report(self, text):
        self.qr.hide()
        self.progress.setRange(0, 0)
        self.status.setText(tr(text))

    def show_steam_line(self, raw):
        line = raw.decode('cp437' if b'\xdb' in raw else 'utf-8', errors='replace').rstrip('\r\n')
        if line.startswith('Use the Steam Mobile App to sign in with this QR code:'):
            self.qr_rows = []
            self.qr.hide()
            self.status.setText(tr('Отсканируй QR-код в мобильном приложении Steam.'))
        elif QR_ROW.fullmatch(line) and (self.qr_rows is not None or self.qr.isVisible()):
            if self.qr_rows is None:
                self.qr_rows = []
            rows = self.qr_rows
            if rows and len(line) != len(rows[0]):
                rows.clear()
            rows.append(line)
            if len(rows)*2 == len(line):
                code = QPixmap.fromImage(qr_image(rows))
                self.qr.setFixedSize(code.size())
                self.qr.setPixmap(code)
                self.qr.show()
                self.qr_rows = None
        elif line.startswith('Downloading depot '):
            self.qr.hide()
            self.status.setText(tr('Загружаем манифест сборки…'))
        elif found := DEPOT_PROGRESS.match(line):
            percent = float(found[1].replace(',', '.'))
            if percent <= 100:
                self.qr.hide()
                self.progress.setRange(0, 1000)
                self.progress.setValue(round(percent*10))
                self.status.setText(tr('Скачиваем пакеты WoT — {percent:.1f}%').format(percent=percent))
        elif line.startswith(('Error', 'Failed')):
            self.steam_error = line[:260]

    def finished_install(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if worker.result:
            self.accept()
            return
        self.qr.hide()
        self.progress.hide()
        self.status.setText(tr(worker.error))
        self.status.setToolTip(self.steam_error)
        self.download.setEnabled(True)
        self.use_folder.setEnabled(True)
        self.close_button.setEnabled(True)
        self.close_button.setText(tr('Закрыть'))

    def reject(self):
        if self.worker is None:
            super().reject()
        else:
            self.worker.cancel()
            self.close_button.setEnabled(False)
            self.status.setText(tr('Останавливаем установку…'))

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
