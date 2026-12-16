"""Mandatory World of Tanks asset preparation in the desktop launcher."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QVBoxLayout,
)

from .desktop import button, label
from .desktop_depot import (
    DEPOT_ERROR_TOKENS, DEPOT_PROGRESS, QR_ROW, DepotLogPanel, friendly_depot_error, qr_image,
)
from .desktop_i18n import tr
from .wot_pc.required import (
    clear_package_cache, current_cache_dir, disk_free_bytes, install_required, package_cache_size,
)


class AssetInstall(QThread):
    status = Signal(str)
    steam_line = Signal(bytes)

    def __init__(self, lab, packages, parent, *, cache_dir=None):
        super().__init__(parent)
        self.lab = lab
        self.packages = packages
        self.cache_dir = cache_dir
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
        log_path = Path(self.lab) / 'runtime' / 'wot-pc-depot.log'
        log_file = None
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_file = log_path.open('wb')
        except OSError:
            log_file = None
        with TemporaryDirectory(prefix='solbreaker-wot-steam-') as session:
            with self.process_lock:
                if self.isInterruptionRequested():
                    if log_file is not None:
                        log_file.close()
                    return 1
                self.process = process = subprocess.Popen(
                    argv, cwd=session, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
            try:
                with process.stdout:
                    for line in process.stdout:
                        if log_file is not None:
                            try:
                                log_file.write(line)
                                log_file.flush()
                            except OSError:
                                pass
                        # The white border of the QR code includes space-only lines.
                        self.steam_line.emit(line)
                return process.wait()
            finally:
                if log_file is not None:
                    log_file.close()
                with self.process_lock:
                    self.process = None

    def run(self):
        try:
            install_required(self.lab, packages=self.packages, cache_dir=self.cache_dir,
                             run_download=self.steam, report=self.status.emit,
                             cancelled=self.isInterruptionRequested)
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
        self.prealloc_count = 0
        self.cache_dir = current_cache_dir(self.lab)
        self.setWindowTitle(tr('Танки World of Tanks — Solbreaker'))
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        layout.addWidget(label(tr('Установи танки World of Tanks'), 'heading'))
        layout.addWidget(label(tr('Они нужны для запуска игры. Первая загрузка занимает около 22 ГБ. '
                                  'Если у тебя уже установлен World of Tanks, выбери его папку res/packages.'), 'muted'))
        cache_row = QHBoxLayout()
        self.cache_label = label('', 'muted')
        self.cache_label.setTextFormat(Qt.PlainText)
        self.change_cache = button(tr('Папка загрузки…'), self.choose_cache_dir)
        self.clear_cache_btn = button(tr('Очистить кеш'), self.clear_cache)
        cache_row.addWidget(self.cache_label, 1)
        cache_row.addWidget(self.change_cache)
        cache_row.addWidget(self.clear_cache_btn)
        layout.addLayout(cache_row)
        self._update_cache_label()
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
        self.log_panel = DepotLogPanel(self)
        layout.addWidget(self.log_panel)
        row = QHBoxLayout()
        self.close_button = button(tr('Закрыть'), self.reject)
        self.use_folder = button(tr('Выбрать пакеты WoT'), self.choose_packages)
        self.download = button(tr('Скачать и установить'), lambda: self.start(), True)
        self._update_cache_label()
        row.addWidget(self.close_button)
        row.addStretch()
        row.addWidget(self.use_folder)
        row.addWidget(self.download)
        layout.addLayout(row)

    def _update_cache_label(self):
        free = disk_free_bytes(self.cache_dir)
        if free is not None:
            free_gib = free / (1024 ** 3)
            self.cache_label.setText(
                tr('Папка загрузки: {path} (свободно {free:.1f} ГиБ)').format(
                    path=self.cache_dir, free=free_gib
                )
            )
        else:
            self.cache_label.setText(tr('Папка загрузки: {path}').format(path=self.cache_dir))
        try:
            cached = package_cache_size(self.lab)
        except (ValueError, OSError):
            cached = 0
        self.clear_cache_btn.setVisible(cached > 0)
        if cached > 0:
            size_text = (f'{cached / (1024 ** 3):.1f} {tr("ГиБ")}'
                         if cached >= 1024 ** 3
                         else f'{cached / (1024 ** 2):.0f} {tr("МиБ")}')
            self.clear_cache_btn.setText(tr('Очистить кеш ({size})').format(size=size_text))
        if hasattr(self, 'download'):
            from .wot_pc.depot import find_cached_packages
            try:
                ready = find_cached_packages(self.cache_dir) is not None
            except (ValueError, OSError):
                ready = False
            self.download.setText(tr('Установить из кеша') if ready else tr('Скачать и установить'))

    def clear_cache(self):
        if self.worker is not None:
            return
        try:
            size = package_cache_size(self.lab)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        if size <= 0:
            self._update_cache_label()
            return
        size_text = (f'{size / (1024 ** 3):.2f} {tr("ГиБ")}'
                     if size >= 1024 ** 3
                     else f'{size / (1024 ** 2):.1f} {tr("МиБ")}')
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
            clear_package_cache(self.lab)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
        else:
            self.status.setText(tr('Кеш пакетов WoT очищен ({size}).').format(size=size_text))
        self._update_cache_label()

    def choose_cache_dir(self):
        selected = QFileDialog.getExistingDirectory(
            self, tr('Выбрать папку для загрузки кеша WoT'), str(self.cache_dir)
        )
        if selected:
            self.cache_dir = Path(selected)
            self._update_cache_label()

    def choose_packages(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Выбрать пакеты WoT'))
        if selected:
            self.start(Path(selected))

    def start(self, packages=None):
        self.steam_error = ''
        self.prealloc_count = 0
        self.qr_rows = None
        self.qr.clear()
        self.qr.hide()
        self.log_panel.clear()
        self.status.setToolTip('')
        self.download.setEnabled(False)
        self.use_folder.setEnabled(False)
        self.change_cache.setEnabled(False)
        self.clear_cache_btn.setEnabled(False)
        self.close_button.setText(tr('Остановить'))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker = AssetInstall(self.lab, packages, self, cache_dir=self.cache_dir)
        self.worker.status.connect(self.report)
        self.worker.steam_line.connect(self.show_steam_line)
        self.worker.finished.connect(self.finished_install)
        self.worker.start()

    def report(self, text):
        self.qr.hide()
        self.progress.setRange(0, 0)
        self.status.setText(tr(text))
        self.log_panel.append(tr(text))

    def show_steam_line(self, raw):
        line = raw.decode('cp437' if b'\xdb' in raw else 'utf-8', errors='replace').rstrip('\r\n')
        if line.startswith('Use the Steam Mobile App to sign in with this QR code:'):
            self.qr_rows = []
            self.qr.hide()
            self.status.setText(tr('Отсканируй QR-код в мобильном приложении Steam.'))
            self.log_panel.append(line)
            return
        if QR_ROW.fullmatch(line) and (self.qr_rows is not None or self.qr.isVisible()):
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
                self.log_panel.append(tr('[QR-код показан]'))
            return
        if QR_ROW.fullmatch(line):
            return
        self.log_panel.append(line)
        if line.startswith('Pre-allocating '):
            self.qr.hide()
            self.prealloc_count += 1
            self.status.setText(tr('Выделяем место на диске ({count})…').format(count=self.prealloc_count))
        elif line.startswith(('Downloading depot ', 'Processing depot ')):
            self.qr.hide()
            self.status.setText(tr('Загружаем манифест сборки…'))
        elif any(tok in line.lower() for tok in ('got session token', 'logged in')):
            self.qr.hide()
            self.status.setText(tr('Вход в Steam выполнен, получаем список файлов…'))
        elif found := DEPOT_PROGRESS.match(line):
            percent = float(found[1].replace(',', '.'))
            if percent <= 100:
                self.qr.hide()
                self.progress.setRange(0, 1000)
                self.progress.setValue(round(percent*10))
                self.status.setText(tr('Скачиваем пакеты WoT — {percent:.1f}%').format(percent=percent))
        elif any(token in line.lower() for token in DEPOT_ERROR_TOKENS):
            self.steam_error = line.strip()[:260]

    def finished_install(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if worker.result:
            self.accept()
            return
        self.qr.hide()
        self.progress.hide()
        hint = friendly_depot_error(self.steam_error)
        message = tr(hint) if hint else tr(worker.error)
        if self.steam_error and self.steam_error not in message:
            message = f'{message}\n{self.steam_error}'
        self.status.setText(message)
        self.status.setToolTip(self.steam_error)
        if self.log_panel.text():
            self.log_panel.expand()
        self.download.setEnabled(True)
        self.use_folder.setEnabled(True)
        self.change_cache.setEnabled(True)
        self.clear_cache_btn.setEnabled(True)
        self.close_button.setEnabled(True)
        self.close_button.setText(tr('Закрыть'))
        self._update_cache_label()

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
