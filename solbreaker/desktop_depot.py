"""Download the pinned Steam depot and verify it for the first-run wizard."""
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import time

from PySide6.QtCore import QLockFile, QProcess, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QProgressBar, QVBoxLayout, QWidget,
)

from .build_info import STEAM_APP, STEAM_DEPOT, STEAM_MANIFEST
from .desktop import button, document, label
from .desktop_i18n import tr
from .management import friendly_error
from .steam_depot import DEPOT_FOLDER, DOWNLOAD_COMMAND, bundled_downloader, find_depots, verify_depot

DEPOT_PROGRESS = re.compile(r'^\s*(\d{1,3}[.,]\d{2})%\s')
QR_ROW = re.compile(r'(?:██|  ){21,100}')
DEPOT_ERROR_TOKENS = (
    'error', 'failed', 'exception', 'not enough', 'disk full', 'no space',
    'unable', 'access denied', 'unauthorized', 'timed out', 'timeout', 'no license',
)


def friendly_depot_error(detail):
    """Map common DepotDownloader error lines to an actionable hint."""
    low = (detail or '').lower()
    if not low:
        return None
    if any(tok in low for tok in ('not enough space', 'disk full', 'no space', 'not enough disk')):
        return 'Недостаточно места на диске. Выбери другую папку загрузки.'
    if any(tok in low for tok in ('access denied', 'accessdenied', 'unauthorized', 'no license', 'not have a license')):
        return 'Нет доступа к сборке в Steam. Добавь игру в библиотеку на этом аккаунте и повтори.'
    if any(tok in low for tok in ('timed out', 'timeout', 'expired')):
        return 'Истёк таймаут подключения или QR-кода. Повтори попытку.'
    if any(tok in low for tok in ('unable to connect', 'connection', 'network', 'ssl', 'tls')):
        return 'Ошибка соединения со Steam. Проверь интернет и повтори попытку.'
    return None


class DepotLogPanel(QWidget):
    """Collapsible live log viewer with one-click copy for DepotDownloader output."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._expanded = False
        self._lines = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        controls = QHBoxLayout()
        self.toggle_btn = button(tr('Показать лог ▾'), self.toggle)
        self.copy_btn = button(tr('Копировать лог'), self.copy_log)
        self.copy_btn.setEnabled(False)
        controls.addWidget(self.toggle_btn)
        controls.addWidget(self.copy_btn)
        controls.addStretch()
        layout.addLayout(controls)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(400)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.view.setMinimumHeight(130)
        self.view.setMaximumHeight(180)
        self.view.hide()
        layout.addWidget(self.view)

    def clear(self):
        self._lines.clear()
        self.view.clear()
        self.copy_btn.setEnabled(False)

    def append(self, line):
        text = line.strip()
        if not text:
            return
        self._lines.append(text)
        if len(self._lines) > 400:
            self._lines = self._lines[-400:]
        self.view.appendPlainText(text)
        self.copy_btn.setEnabled(True)
        bar = self.view.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def toggle(self):
        self.set_expanded(not self._expanded)

    def expand(self):
        self.set_expanded(True)

    def set_expanded(self, expanded):
        self._expanded = bool(expanded)
        self.view.setVisible(self._expanded)
        self.toggle_btn.setText(tr('Скрыть лог ▴' if self._expanded else 'Показать лог ▾'))

    def copy_log(self):
        QApplication.clipboard().setText('\n'.join(self._lines))

    def text(self):
        return '\n'.join(self._lines)


def qr_image(rows):
    size = len(rows)
    image = QImage(size, size, QImage.Format_RGB32)
    image.fill(Qt.white)
    for y, row in enumerate(rows):
        for x in range(size):
            if row[2*x] == '█':
                image.setPixel(x, y, 0xff000000)
    return image.scaled(size*max(1, 280//size), size*max(1, 280//size), Qt.KeepAspectRatio, Qt.FastTransformation)


class Verification(QThread):
    progress = Signal(int, int)

    def __init__(self, game, parent):
        super().__init__(parent)
        self.game = game
        self.result = None
        self.error = ''
        self.last_report = 0.

    def report(self, done, total):
        now = time.monotonic()
        if now-self.last_report >= .2 or done == total:
            self.progress.emit(round(done/total*1000) if total else 1000, round(done/(1 << 20)))
            self.last_report = now

    def run(self):
        try:
            self.result = verify_depot(self.game, progress=self.report, cancelled=self.isInterruptionRequested)
        except Exception as error:
            self.error = str(error)


class DepotDialog(QDialog):
    def __init__(self, parent, steam='', *, resume_file=None):
        super().__init__(parent)
        self.steam = steam
        self.resume_file = resume_file
        saved = document(resume_file).get('folder') if resume_file else None
        self.resume_parent = Path(saved) if isinstance(saved, str) and saved else None
        self.worker = None
        self.downloader = None
        self.downloader_session = None
        self.download_lock = None
        self.download_target = None
        self.download_cancelled = False
        self.download_percent = -1.
        self.download_output = b''
        self.download_error = ''
        self.prealloc_count = 0
        self.log_file = None
        self.qr_rows = None
        self.closing = False
        self.selected_game = ''
        self._manual_expanded = False
        self.setWindowTitle(tr('Скачать сборку — Solbreaker'))
        self.resize(700, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label(tr('Скачать совместимую сборку'), 'heading'))
        layout.addWidget(label(tr('Windows-сборка 11.21 занимает около 21 ГиБ. '
                                  'Нажми кнопку ниже, выбери папку на диске и отсканируй QR-код в приложении Steam.'), 'muted'))
        if sys.platform == 'win32':
            layout.addWidget(label(tr('При установке из папки Steam понадобится ещё около 22 ГиБ на диске назначения.'), 'muted'))
        depot_actions = QHBoxLayout()
        self.download = button(tr('Скачать автоматически (Steam QR)'), self.start_download, True)
        depot_actions.addWidget(self.download)
        self.change_folder = button(tr('Выбрать другую папку'), self.choose_download_folder)
        depot_actions.addWidget(self.change_folder)
        if bundled_downloader() is None:
            depot_actions.addWidget(button(tr('Получить DepotDownloader'), lambda: QDesktopServices.openUrl(
                QUrl('https://github.com/SteamRE/DepotDownloader/releases/latest'))))
        depot_actions.addStretch()
        layout.addLayout(depot_actions)
        manual_row = QHBoxLayout()
        self.manual_toggle = button(tr('Другие способы (консоль Steam / готовая папка) ▾'), self.toggle_manual)
        manual_row.addWidget(self.manual_toggle)
        manual_row.addStretch()
        layout.addLayout(manual_row)
        self.manual = QWidget()
        manual = QVBoxLayout(self.manual)
        manual.setContentsMargins(0, 4, 0, 4)
        manual.setSpacing(12)
        layout.addWidget(self.manual)
        manual.addWidget(label(tr('Через консоль Steam'), 'subheading'))
        manual.addWidget(label(tr('Вставь команду в консоль, дождись «Depot download complete» и проверь файлы.'), 'muted'))
        actions = QHBoxLayout()
        actions.addWidget(button(tr('Открыть консоль Steam'), self.open_steam))
        actions.addWidget(button(tr('Установить Steam'), lambda: QDesktopServices.openUrl(QUrl('https://store.steampowered.com/about/'))))
        manual.addLayout(actions)
        row = QHBoxLayout()
        command = QLineEdit(DOWNLOAD_COMMAND)
        command.setReadOnly(True)
        command.setAccessibleName(tr('Команда скачивания сборки'))
        row.addWidget(command, 1)
        row.addWidget(button(tr('Скопировать'), lambda: QApplication.clipboard().setText(DOWNLOAD_COMMAND)))
        manual.addLayout(row)
        manual.addWidget(label(tr('Папка скачанного depot'), 'subheading'))
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setAccessibleName(tr('Папка скачанного depot'))
        self.folder.textChanged.connect(self.invalidate)
        row.addWidget(self.folder, 1)
        self.browse = button(tr('Выбрать'), self.choose)
        row.addWidget(self.browse)
        manual.addLayout(row)
        self.manual.hide()
        self.status = label(tr('Нажми «Скачать автоматически» или открой «Другие способы», если сборка уже скачана.'), 'muted')
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.qr = QLabel()
        self.qr.setAccessibleName(tr('QR-код входа в Steam'))
        self.qr.hide()
        layout.addWidget(self.qr, 0, Qt.AlignHCenter)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.log_panel = DepotLogPanel(self)
        layout.addWidget(self.log_panel)
        layout.addStretch()
        row = QHBoxLayout()
        row.addWidget(button(tr('Закрыть'), self.reject))
        row.addStretch()
        self.stop = button(tr('Остановить загрузку'), self.cancel_download)
        self.stop.hide()
        row.addWidget(self.stop)
        self.check = button(tr('Проверить файлы'), self.verify)
        row.addWidget(self.check)
        self.use = button(tr('Использовать сборку'), self.accept, True)
        self.use.setEnabled(False)
        row.addWidget(self.use)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.detect)
        self.timer.start(3000)
        self.refresh_resume()
        self.detect()

    def toggle_manual(self):
        self._manual_expanded = not self._manual_expanded
        self.manual.setVisible(self._manual_expanded)
        self.manual_toggle.setText(tr(
            'Другие способы (консоль Steam / готовая папка) ▴'
            if self._manual_expanded
            else 'Другие способы (консоль Steam / готовая папка) ▾'
        ))

    def start_download(self):
        if self.refresh_resume():
            self.download_to(self.resume_parent)
        else:
            self.choose_download_folder()

    def choose_download_folder(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Куда скачать сборку?'),
                                                     str(self.resume_parent or ''))
        if selected:
            self.download_to(Path(selected))

    def refresh_resume(self):
        available = self.resume_parent is not None and (self.resume_parent/DEPOT_FOLDER).is_dir()
        self.download.setText(tr('Продолжить загрузку' if available else 'Скачать автоматически (Steam QR)'))
        self.download.setToolTip(str(self.resume_parent/DEPOT_FOLDER) if available else '')
        self.change_folder.setVisible(available)
        return available

    def download_to(self, parent):
        from .managed_depot import directory_identity, download_directory

        if self.downloader is not None or (self.worker and self.worker.isRunning()):
            return
        executable = bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
        if executable is None:
            executable, _ = QFileDialog.getOpenFileName(self, tr('Выбери исполняемый файл DepotDownloader'))
        if not executable:
            return
        parent = parent.expanduser().absolute()
        if parent.name == DEPOT_FOLDER:
            parent = parent.parent
        target = parent/DEPOT_FOLDER
        try:
            directory_identity(parent)
        except (OSError, ValueError) as error:
            self.status.setText(tr(str(error)))
            return
        lock = QLockFile(str(target.with_suffix('.lock')))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            self.status.setText(tr('Папка недоступна для записи или в неё уже скачивается сборка.'))
            return
        try:
            self.downloader_session = TemporaryDirectory(prefix='solbreaker-depot-')
            resuming = download_directory(parent, self.resume_file)
            self.resume_parent = parent
        except (OSError, ValueError) as error:
            lock.unlock()
            if self.downloader_session is not None:
                self.downloader_session.cleanup()
                self.downloader_session = None
            self.status.setText(tr(str(error)))
            return
        self.download_lock = lock
        self.invalidate()
        self.download_target = target
        self.download_cancelled = False
        self.download_percent = -1.
        self.download_output = b''
        self.download_error = ''
        self.prealloc_count = 0
        self.log_panel.clear()
        self.log_file = None
        try:
            log_path = Path(target).parent / 'blitz-depot.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_file = log_path.open('wb')
        except OSError:
            self.log_file = None
        self.status.setToolTip('')
        self.qr_rows = None
        self.set_working(True)
        self.manual.hide()
        self.stop.setEnabled(True)
        self.stop.show()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText(tr('Подключаемся к Steam…'))
        process = self.downloader = QProcess(self)
        process.setWorkingDirectory(self.downloader_session.name)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self.read_download)
        process.finished.connect(self.download_finished)
        process.errorOccurred.connect(self.download_process_error)
        arguments = ['-app', str(STEAM_APP), '-depot', str(STEAM_DEPOT),
                     '-manifest', str(STEAM_MANIFEST), '-qr', '-dir', str(target)]
        if resuming:
            arguments.append('-validate')
        process.start(str(Path(executable).resolve()), arguments)

    def read_download(self, final=False):
        chunk = bytes(self.downloader.readAllStandardOutput())
        if chunk and self.log_file is not None:
            try:
                self.log_file.write(chunk)
                self.log_file.flush()
            except OSError:
                pass
        self.download_output += chunk
        lines = self.download_output.split(b'\n')
        remaining = lines.pop()
        if final and remaining:
            lines.append(remaining)
        self.download_output = remaining[-8192:] if not final else b''
        for raw in lines:
            line = raw.decode('utf-8', errors='replace').rstrip('\r')
            if line.startswith('Use the Steam Mobile App to sign in with this QR code:'):
                self.qr_rows = []
                self.status.setText(tr('Отсканируй QR-код в мобильном приложении Steam.'))
                self.log_panel.append(line)
                continue
            if self.qr_rows is not None:
                # The Windows console can emit full blocks as OEM byte 0xDB.
                if b'\xdb' in raw:
                    line = raw.decode('cp437').rstrip('\r')
                rows = self.qr_rows
                if QR_ROW.fullmatch(line) and (not rows or len(line) == len(rows[0])):
                    rows.append(line)
                    if len(rows)*2 == len(line):
                        code = QPixmap.fromImage(qr_image(rows))
                        self.qr.setFixedSize(code.size())
                        self.qr.setPixmap(code)
                        self.qr.show()
                        self.qr_rows = None
                        self.log_panel.append(tr('[QR-код показан]'))
                    continue
                self.qr_rows = None
            if QR_ROW.fullmatch(line):
                continue
            self.log_panel.append(line)
            if found := DEPOT_PROGRESS.match(line):
                percent = float(found[1].replace(',', '.'))
                if self.download_percent <= percent <= 100:
                    self.download_percent = percent
            elif line.startswith('Pre-allocating '):
                self.qr.hide()
                self.prealloc_count += 1
                self.status.setText(tr('Выделяем место на диске ({count})…').format(count=self.prealloc_count))
            elif line.startswith(('Downloading depot ', 'Processing depot ')):
                self.qr.hide()
                self.status.setText(tr('Загружаем манифест сборки…'))
            elif any(tok in line.lower() for tok in ('got session token', 'logged in')):
                self.qr.hide()
                self.status.setText(tr('Вход в Steam выполнен, получаем список файлов…'))
            elif (line.startswith(('Error', 'Failed', 'Depot', 'App'))
                  or any(tok in line.lower() for tok in DEPOT_ERROR_TOKENS)):
                self.download_error = line.strip()[:260]
        if self.download_percent >= 0:
            self.qr.hide()
            self.progress.setRange(0, 1000)
            self.progress.setValue(round(self.download_percent*10))
            self.status.setText(tr('Скачиваем сборку — {percent:.1f}%').format(percent=self.download_percent))

    def download_process_error(self, error):
        if error == QProcess.FailedToStart:
            self.download_error = self.downloader.errorString()
            self.download_finished(-1, QProcess.CrashExit)

    def cancel_download(self):
        if self.downloader is not None:
            self.download_cancelled = True
            self.stop.setEnabled(False)
            self.downloader.kill()

    def download_finished(self, code, exit_status):
        self.read_download(final=True)
        if self.log_file is not None:
            try:
                self.log_file.close()
            except OSError:
                pass
            self.log_file = None
        self.downloader.deleteLater()
        self.downloader = None
        self.download_lock.unlock()
        self.download_lock = None
        self.downloader_session.cleanup()
        self.downloader_session = None
        self.stop.hide()
        self.qr.clear()
        self.qr.hide()
        self.manual.setVisible(self._manual_expanded)
        self.manual_toggle.setEnabled(True)
        self.set_working(False)
        if self.closing:
            super().reject()
        elif self.download_cancelled:
            self.progress.hide()
            self.status.setText(tr('Загрузка остановлена.'))
        elif code or exit_status != QProcess.NormalExit:
            self.progress.hide()
            detail = self.download_error
            hint = friendly_depot_error(detail) or friendly_error(detail)
            message = tr(hint or 'Steam не завершил загрузку. Проверь соединение и повтори попытку. Можно продолжить через консоль Steam.')
            if detail and detail not in message:
                message = f'{message}\n{detail}'
            self.status.setText(message)
            self.status.setToolTip(detail)
            self.log_panel.expand()
        else:
            self.folder.setText(str(self.download_target))
            self.verify()

    def set_working(self, active):
        for widget in (self.folder, self.browse, self.check, self.download, self.change_folder, self.manual_toggle):
            widget.setEnabled(not active)
        if not active:
            self.refresh_resume()

    def open_steam(self):
        QApplication.clipboard().setText(DOWNLOAD_COMMAND)
        if QDesktopServices.openUrl(QUrl('steam://open/console')):
            self.status.setText(tr('Команда скопирована. Вставь её в консоль Steam и нажми Enter.'))
        else:
            self.status.setText(tr('Установи Steam и войди в свой аккаунт, затем открой консоль повторно.'))

    def detect(self):
        if self.downloader is None and not self.folder.text():
            candidates = find_depots(self.steam)
            if candidates:
                self.folder.setText(str(candidates[0]))

    def choose(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Выбрать скачанный depot'), self.folder.text())
        if selected:
            self.folder.setText(selected)

    def invalidate(self):
        self.selected_game = ''
        if hasattr(self, 'use'):
            self.use.setEnabled(False)
            self.progress.hide()
            self.status.setText(tr('Ожидаем скачанный depot…'))

    def verify(self):
        if self.downloader is not None or (self.worker and self.worker.isRunning()):
            return
        if not self.folder.text().strip():
            self.status.setText(tr('Дождись появления папки depot или выбери её вручную.'))
            return
        self.invalidate()
        self.set_working(True)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.status.setText(tr('Проверяем версию и комплектность файлов…'))
        self.worker = Verification(self.folder.text(), self)
        self.worker.progress.connect(self.update_progress)
        self.worker.finished.connect(self.verified)
        self.worker.start()

    def update_progress(self, value, mib):
        self.progress.setRange(0, 1000)
        self.progress.setValue(value)
        self.status.setText(tr('Проверяем SHA-256 файлов — {percent}% · прочитано {mib} МиБ').format(
            percent=value//10, mib=mib))

    def verified(self):
        self.set_working(False)
        if self.closing:
            super().reject()
        elif self.worker.result:
            self.selected_game = self.worker.result['game']
            self.progress.setRange(0, 1000)
            self.progress.setValue(1000)
            self.status.setText(tr('Сборка проверена. Все {files} файлов совпали.').format(files=self.worker.result['files']))
            self.use.setEnabled(True)
        else:
            self.progress.setVisible(False)
            self.status.setText(tr(self.worker.error))

    def accept(self):
        if self.selected_game:
            if self.resume_file:
                from .managed_depot import RECEIPT, record_download
                try:
                    record_download(self.worker.result, self.resume_file.with_name(RECEIPT))
                    if self.resume_parent is not None and Path(self.selected_game) == self.resume_parent/DEPOT_FOLDER:
                        self.resume_file.unlink(missing_ok=True)
                        self.resume_parent = None
                except (OSError, ValueError) as error:
                    self.status.setText(tr(str(error)))
                    return
            super().accept()

    def reject(self):
        if self.downloader is not None:
            self.closing = True
            self.cancel_download()
        elif self.worker and self.worker.isRunning():
            self.closing = True
            self.worker.requestInterruption()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.downloader is not None or (self.worker and self.worker.isRunning()):
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
