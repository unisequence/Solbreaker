"""Mandatory World of Tanks asset preparation in the desktop launcher."""
import os
from pathlib import Path
import subprocess
import sys
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QVBoxLayout,
)

from .desktop import button, label
from .desktop_depot import (
    DEPOT_ERROR_TOKENS, DEPOT_PROGRESS, QR_ROW, DepotLogPanel, friendly_depot_error, qr_image,
)
from .desktop_i18n import tr
from .staging import ProcessDirectory
from .wot_pc.required import (
    clear_package_cache, current_cache_dir, disk_free_bytes, install_required, package_cache_size,
)


class AssetInstall(QThread):
    status = Signal(str)
    steam_line = Signal(bytes)

    def __init__(self, lab, packages, parent, *, cache_dir=None, keep_cache=False):
        super().__init__(parent)
        self.lab = lab
        self.packages = packages
        self.cache_dir = cache_dir
        self.keep_cache = keep_cache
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
        with ProcessDirectory(prefix='solbreaker-wot-steam-') as session:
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
                             cancelled=self.isInterruptionRequested, keep_cache=self.keep_cache)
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
        layout.addWidget(label(tr('Дополнительные танки World of Tanks'), 'heading'))
        layout.addWidget(label(tr('Опциональное дополнение (7 веток из World of Tanks, первая загрузка ~22 ГБ). '
                                  'Без него игра запустится на базовых танках Blitz 11.22, но при подключении к серверам '
                                  'с танками WoT или открытии таких реплеев возможна несовместимость.\n'
                                  'Если у тебя уже установлен World of Tanks, можно выбрать его папку res/packages.'), 'muted'))
        cache_row = QHBoxLayout()
        self.cache_label = label('', 'muted')
        self.cache_label.setTextFormat(Qt.PlainText)
        self.change_cache = button(tr('Папка загрузки…'), self.choose_cache_dir)
        self.clear_cache_btn = button(tr('Очистить кеш'), self.clear_cache)
        cache_row.addWidget(self.cache_label, 1)
        cache_row.addWidget(self.change_cache)
        cache_row.addWidget(self.clear_cache_btn)
        layout.addLayout(cache_row)
        self.keep_cache = QCheckBox(tr('Не удалять кеш после установки'))
        self.keep_cache.setChecked(
            os.environ.get('SOLBREAKER_KEEP_WOT_CACHE', '').strip().lower() in ('1', 'true', 'yes', 'on')
        )
        layout.addWidget(self.keep_cache)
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
                tr('Папка загрузки: {path} (свободно {free:.1f} ГБ)').format(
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
            size_text = (f'{cached / (1024 ** 3):.1f} {tr("ГБ")}'
                         if cached >= 1024 ** 3
                         else f'{cached / (1024 ** 2):.0f} {tr("МБ")}')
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
        self.keep_cache.setEnabled(False)
        self.close_button.setText(tr('Остановить'))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker = AssetInstall(
            self.lab, packages, self, cache_dir=self.cache_dir, keep_cache=self.keep_cache.isChecked()
        )
        self.worker.status.connect(self.report)
        self.worker.steam_line.connect(self.show_steam_line)
        self.worker.finished.connect(self.finished_install)
        self.worker.start()

    def report(self, text):
        self.steam_error = ''
        self.qr.hide()
        self.progress.setRange(0, 0)
        self.status.setText(tr(text))
        self.log_panel.append(tr(text))

    def show_steam_line(self, raw):
        line = raw.decode('cp437' if b'\xdb' in raw else 'utf-8', errors='replace').rstrip('\r\n')
        if line.startswith(('Use the Steam Mobile App to sign in with this QR code:', 'The QR code has changed:')):
            self.qr_rows = []
            self.qr.hide()
            if line.startswith('The QR code has changed:'):
                self.status.setText(tr('QR-код обновился — отсканируй новый QR-код в мобильном приложении Steam.'))
            else:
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
            self.status.setText(tr('Подготавливаем место на диске ({count} файлов)…').format(count=self.prealloc_count))
        elif line.startswith(('Downloading depot ', 'Processing depot ')):
            self.qr.hide()
            self.status.setText(tr('Получаем список файлов сборки…'))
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
        hint = friendly_depot_error(self.steam_error, app_name='World of Tanks')
        message = tr(hint) if hint else tr(worker.error)
        self.log_panel.expand()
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
        self.keep_cache.setEnabled(True)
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


class StockExeRestoreWorker(QThread):
    status = Signal(str)
    steam_line = Signal(bytes)

    def __init__(self, lab, source_exe=None, parent=None):
        super().__init__(parent)
        self.lab = Path(lab)
        self.source_exe = Path(source_exe) if source_exe else None
        self.result = False
        self.error = ''
        self.process_lock = threading.Lock()
        self.process = None

    def cancel(self):
        self.requestInterruption()
        with self.process_lock:
            process = self.process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def steam(self, argv):
        if self.isInterruptionRequested():
            return 1
        with self.process_lock:
            if self.isInterruptionRequested():
                return 1
            process = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
            )
            self.process = process
        try:
            with process.stdout:
                for line in process.stdout:
                    self.steam_line.emit(line)
            return process.wait()
        finally:
            with self.process_lock:
                self.process = None

    def run(self):
        try:
            import hashlib
            from . import client_patch
            from .client_lock import client_configuration_access
            from .connection import ensure_lab
            from .platform_runtime import require_executable_idle
            from .steam_depot import restore_stock_exe_from_depot

            with client_configuration_access(self.lab):
                lab, manifest = ensure_lab(self.lab)
                target = lab / 'client' / 'wotblitz.exe'
                require_executable_idle(target)
                if self.source_exe is not None:
                    self.status.emit(tr('Проверяем выбранный wotblitz.exe…'))
                    raw = self.source_exe.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != client_patch.BUILD_SHA256:
                        raise ValueError(
                            'Выбранный wotblitz.exe не совпадает со стоковой сборкой 11.22.'
                        )
                    client_patch._write_client(target, raw)
                    updated = dict(manifest, client_exe_sha256=client_patch.BUILD_SHA256)
                    client_patch._write_manifest(lab / 'manifest.json', updated)
                else:
                    self.status.emit(tr('Запускаем DepotDownloader для wotblitz.exe (~74 МБ)…'))
                    restore_stock_exe_from_depot(lab, manifest, run_command=self.steam)
        except Exception as error:
            self.error = ('Восстановление остановлено.' if self.isInterruptionRequested() else str(error))
        else:
            self.result = True


class RestoreStockExeDialog(QDialog):
    def __init__(self, parent, lab):
        super().__init__(parent)
        self.lab = Path(lab)
        self.worker = None
        self.qr_rows = None
        self.steam_error = ''
        self.setWindowTitle(tr('Восстановить wotblitz.exe — Solbreaker'))
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        layout.addWidget(label(tr('Восстановить стоковый wotblitz.exe (11.22)'), 'heading'))
        layout.addWidget(label(tr(
            'Текущий wotblitz.exe не совпадает со стоковой сборкой 11.22. '
            'Докачай один файл (~74 МБ) через QR в приложении Steam или выбери готовый стоковый wotblitz.exe.'
        ), 'muted'))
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
        self.pick_button = button(tr('Выбрать wotblitz.exe…'), self.choose_exe)
        self.download_button = button(tr('Докачать (~74 МБ)'), lambda: self.start(), True)
        row.addWidget(self.close_button)
        row.addStretch()
        row.addWidget(self.pick_button)
        row.addWidget(self.download_button)
        layout.addLayout(row)

    def choose_exe(self):
        selected, _ = QFileDialog.getOpenFileName(
            self, tr('Выбрать стоковый wotblitz.exe'), '', 'wotblitz.exe (wotblitz.exe);;Executable (*.exe)'
        )
        if selected:
            self.start(Path(selected))

    def start(self, source_exe=None):
        self.steam_error = ''
        self.qr_rows = None
        self.qr.clear()
        self.qr.hide()
        self.log_panel.clear()
        self.download_button.setEnabled(False)
        self.pick_button.setEnabled(False)
        self.close_button.setText(tr('Остановить'))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker = StockExeRestoreWorker(self.lab, source_exe, self)
        self.worker.status.connect(self.report)
        self.worker.steam_line.connect(self.show_steam_line)
        self.worker.finished.connect(self.finished_restore)
        self.worker.start()

    def report(self, text):
        self.status.setText(tr(text))
        self.log_panel.append(tr(text))

    def show_steam_line(self, raw):
        line = raw.decode('cp437' if b'\xdb' in raw else 'utf-8', errors='replace').rstrip('\r\n')
        if line.startswith(('Use the Steam Mobile App to sign in with this QR code:', 'The QR code has changed:')):
            self.qr_rows = []
            self.qr.hide()
            if line.startswith('The QR code has changed:'):
                self.status.setText(tr('QR-код обновился — отсканируй новый QR-код в мобильном приложении Steam.'))
            else:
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
            if len(rows) * 2 == len(line):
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
        if any(tok in line.lower() for tok in ('got session token', 'logged in')):
            self.qr.hide()
            self.status.setText(tr('Вход в Steam выполнен, скачиваем wotblitz.exe…'))
        elif found := DEPOT_PROGRESS.match(line):
            percent = float(found[1].replace(',', '.'))
            if percent <= 100:
                self.qr.hide()
                self.progress.setRange(0, 1000)
                self.progress.setValue(round(percent * 10))
                self.status.setText(tr('Скачиваем wotblitz.exe — {percent:.1f}%').format(percent=percent))
        elif any(token in line.lower() for token in DEPOT_ERROR_TOKENS):
            self.steam_error = line.strip()[:260]

    def finished_restore(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if worker.result:
            self.accept()
            return
        self.qr.hide()
        self.progress.hide()
        hint = friendly_depot_error(self.steam_error, app_name='World of Tanks')
        message = tr(hint) if hint else tr(worker.error)
        self.log_panel.expand()
        if self.steam_error and self.steam_error not in message:
            message = f'{message}\n{self.steam_error}'
        self.status.setText(message)
        if self.log_panel.text():
            self.log_panel.expand()
        self.download_button.setEnabled(True)
        self.pick_button.setEnabled(True)
        self.close_button.setEnabled(True)
        self.close_button.setText(tr('Закрыть'))

    def reject(self):
        if self.worker is None:
            super().reject()
        else:
            self.worker.cancel()
            self.close_button.setEnabled(False)
            self.status.setText(tr('Останавливаем восстановление…'))

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
