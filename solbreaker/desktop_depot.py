"""Download the pinned Steam depot and verify it for the first-run wizard."""
from pathlib import Path
import re
import shutil
import sys
from threading import Event
import time

from PySide6.QtCore import QLockFile, QProcess, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QProgressBar, QScrollArea, QVBoxLayout, QWidget,
)

from .build_info import STEAM_APP, STEAM_DEPOT, STEAM_MANIFEST
from .desktop import button, document, label
from .desktop_i18n import tr
from .management import friendly_error
from .staging import ProcessDirectory
from .steam_depot import DEPOT_FOLDER, DOWNLOAD_COMMAND, bundled_downloader, find_depots, verify_depot

DEPOT_PROGRESS = re.compile(r'^\s*(\d{1,3}[.,]\d{2})%\s')
QR_ROW = re.compile(r'(?:██|  ){21,100}')
DEPOT_ERROR_TOKENS = (
    'error', 'failed', 'exception', 'not enough', 'disk full', 'no space',
    'unable', 'access denied', 'unauthorized', 'timed out', 'timeout', 'no license',
    'not available', 'missing license', 'no subscription',
)


def friendly_depot_error(detail, *, app_name='WoT Blitz'):
    """Map common DepotDownloader error lines to an actionable hint."""
    low = (detail or '').lower()
    if not low:
        return None
    if any(tok in low for tok in ('not enough space', 'disk full', 'no space', 'not enough disk')):
        return 'Недостаточно места на диске. Выбери другую папку загрузки.'
    if any(tok in low for tok in (
        'access denied', 'accessdenied', 'unauthorized', 'no license', 'not have a license',
        'not available from this account', 'missing license', 'no subscription',
    )):
        return tr('Нет доступа к {app} на этом Steam-аккаунте. Добавь {app} в библиотеку Steam (для РФ/РБ игра скрыта в Steam — нужен аккаунт другого региона или старый аккаунт с игрой в библиотеке) и повтори.').format(app=app_name)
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


def qr_prompt(line):
    if line.startswith('Use the Steam Mobile App to sign in with this QR code:'):
        return 'Отсканируй QR-код в мобильном приложении Steam.'
    if line.startswith('The QR code has changed:'):
        return 'QR-код обновился — отсканируй новый QR-код в мобильном приложении Steam.'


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
    def __init__(self, parent, steam='', *, resume_file=None, default_parent=None):
        super().__init__(parent)
        self.steam = steam
        self.resume_file = resume_file
        saved = document(resume_file).get('folder') if resume_file else None
        if isinstance(saved, str) and saved:
            self.resume_parent = Path(saved)
        elif default_parent is not None:
            self.resume_parent = Path(default_parent).expanduser()
        else:
            self.resume_parent = None
        self.worker = None
        self.downloader = None
        self.downloader_session = None
        self.download_lock = None
        self.download_target = None
        self.download_executable = None
        self.download_stage = 'blitz'
        self.download_username = ''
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
        self.setWindowTitle(tr('Скачать WoT Blitz 11.22 — Solbreaker'))
        self.resize(720, 520)
        self.setMinimumSize(680, 480)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 24, 28, 16)
        layout.setSpacing(14)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        layout.addWidget(label(tr('Скачать WoT Blitz 11.22 из Steam'), 'heading'))
        self.intro_box = QWidget()
        intro = QVBoxLayout(self.intro_box)
        intro.setContentsMargins(0, 0, 0, 0)
        intro.setSpacing(12)
        intro.addWidget(label(tr('Сборка WoT Blitz 11.22 занимает около 21 ГБ (~23 ГБ на одном диске вместе с клиентом). '
                                 'Лаунчер также запросит текстуры T49 П и три карты 7.8 (~92 МиБ).'), 'muted'))
        intro.addWidget(label(tr(
            'Файлы скачиваются напрямую с серверов Valve через открытую утилиту SteamRE/DepotDownloader. '
            'Пароль не запрашивается, а временная сессия удаляется сразу после загрузки. '
            'Подойдёт любой аккаунт Steam (в том числе новый) — WoT Blitz бесплатный.'), 'muted'))
        self.disk_info = label('', 'muted')
        intro.addWidget(self.disk_info)
        depot_actions = QHBoxLayout()
        self.download = button(tr('Скачать автоматически (Steam QR)'), self.start_download, True)
        depot_actions.addWidget(self.download)
        self.change_folder = button(tr('Выбрать папку загрузки…'), self.choose_download_folder)
        depot_actions.addWidget(self.change_folder)
        depot_actions.addStretch()
        intro.addLayout(depot_actions)
        if bundled_downloader() is None:
            dl_row = QHBoxLayout()
            dl_btn = button(tr('Получить DepotDownloader'), lambda: QDesktopServices.openUrl(
                QUrl('https://github.com/SteamRE/DepotDownloader/releases/latest')))
            dl_btn.setObjectName('linkBtn')
            dl_row.addWidget(dl_btn)
            dl_row.addStretch()
            intro.addLayout(dl_row)
        manual_row = QHBoxLayout()
        self.manual_toggle = button(tr('Нет телефона? Скачать через Steam на ПК или выбрать папку ▾'), self.toggle_manual)
        manual_row.addWidget(self.manual_toggle)
        manual_row.addStretch()
        intro.addLayout(manual_row)
        layout.addWidget(self.intro_box)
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
        manual.addWidget(label(tr('Папка с уже скачанными файлами игры'), 'subheading'))
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setAccessibleName(tr('Папка с уже скачанными файлами игры'))
        self.folder.textChanged.connect(self.invalidate)
        row.addWidget(self.folder, 1)
        self.browse = button(tr('Выбрать'), self.choose)
        row.addWidget(self.browse)
        manual.addLayout(row)
        self.manual.hide()
        self.status = label(tr('Выбери папку и нажми «Скачать автоматически (Steam QR)» или открой способы без телефона ниже.'), 'muted')
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.qr_box = QWidget()
        qr_row = QHBoxLayout(self.qr_box)
        qr_row.setContentsMargins(0, 6, 0, 6)
        qr_row.setSpacing(20)
        self.qr = QLabel()
        self.qr.setAccessibleName(tr('QR-код входа в Steam'))
        self.qr.setStyleSheet('background: #ffffff; border-radius: 12px; padding: 8px;')
        qr_row.addWidget(self.qr, 0, Qt.AlignTop)
        qr_steps = label(tr(
            '1. Открой приложение Steam на телефоне.\n\n'
            '2. Внизу нажми на значок щита Steam Guard.\n\n'
            '3. Наведи камеру на QR-код и подтверди вход.'
        ))
        qr_steps.setStyleSheet('font-size: 13px; line-height: 1.5;')
        qr_row.addWidget(qr_steps, 1, Qt.AlignVCenter)
        self.qr_box.hide()
        layout.addWidget(self.qr_box)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.log_panel = DepotLogPanel(self)
        self.log_panel.hide()
        layout.addWidget(self.log_panel)
        layout.addStretch()
        footer = QWidget(self)
        row = QHBoxLayout(footer)
        row.setContentsMargins(28, 12, 28, 20)
        row.addWidget(button(tr('Закрыть'), self.reject))
        row.addStretch()
        self.stop = button(tr('Остановить загрузку'), self.cancel_download)
        self.stop.hide()
        row.addWidget(self.stop)
        self.check = button(tr('Проверить файлы'), self.verify)
        self.check.setEnabled(False)
        row.addWidget(self.check)
        self.use = button(tr('Использовать сборку'), self.accept, True)
        self.use.setEnabled(False)
        row.addWidget(self.use)
        outer.addWidget(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.detect)
        self.timer.start(3000)
        self.refresh_resume()
        self.detect()

    def toggle_manual(self):
        self._manual_expanded = not self._manual_expanded
        self.manual.setVisible(self._manual_expanded)
        self.manual_toggle.setText(tr(
            'Нет телефона? Скачать через Steam на ПК или выбрать папку ▴'
            if self._manual_expanded
            else 'Нет телефона? Скачать через Steam на ПК или выбрать папку ▾'
        ))

    def _has_existing_complete_depot(self):
        if self.resume_parent is None:
            return False
        target = self.resume_parent / DEPOT_FOLDER
        if not (target / 'wotblitz.exe').is_file():
            return False
        if self.resume_file and self.resume_file.is_file():
            return False
        return True

    def start_download(self):
        if self._has_existing_complete_depot():
            self.folder.setText(str(self.resume_parent / DEPOT_FOLDER))
            self.verify()
            return
        if self.resume_parent is not None:
            self.download_to(self.resume_parent)
        else:
            selected = QFileDialog.getExistingDirectory(self, tr('Куда скачать сборку?'), '')
            if selected:
                self.resume_parent = Path(selected)
                self._update_disk_info(self.resume_parent)
                self.download_to(self.resume_parent)

    def choose_download_folder(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Куда скачать сборку?'),
                                                     str(self.resume_parent or ''))
        if selected:
            self.resume_parent = Path(selected)
            self.refresh_resume()
            self.status.setText(tr('Папка загрузки выбрана. Нажми «Скачать автоматически (Steam QR)».'))

    def _update_disk_info(self, folder=None):
        target = folder or self.resume_parent or Path.cwd()
        probe = Path(target).expanduser().absolute()
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            free_gb = shutil.disk_usage(probe).free / (1024 ** 3)
            drive = probe.anchor or str(probe)
            self.disk_info.setText(tr('Папка загрузки: {folder} — свободно на {drive}: {gb} ГБ (на одном диске с клиентом нужно ~23 ГБ).').format(
                folder=str(target), drive=drive, gb=f'{free_gb:.1f}'))
        except OSError:
            self.disk_info.setText('')

    def refresh_resume(self):
        if self._has_existing_complete_depot():
            self.download.setText(tr('Проверить скачанную сборку'))
            self.download.setToolTip(str(self.resume_parent / DEPOT_FOLDER))
            self.change_folder.setVisible(True)
            self._update_disk_info(self.resume_parent)
            return True
        available = self.resume_parent is not None and (self.resume_parent/DEPOT_FOLDER).is_dir()
        self.download.setText(tr('Продолжить загрузку' if available else 'Скачать автоматически (Steam QR)'))
        self.download.setToolTip(str(self.resume_parent/DEPOT_FOLDER) if available else '')
        self.change_folder.setVisible(True)
        self._update_disk_info(self.resume_parent)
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
            self.downloader_session = ProcessDirectory(prefix='solbreaker-depot-')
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
        self.download_executable = str(Path(executable).resolve())
        self.download_stage = 'blitz'
        self.download_username = ''
        self.download_cancelled = False
        self.download_percent = -1.
        self.download_output = b''
        self.download_error = ''
        self.prealloc_count = 0
        self.log_panel.clear()
        self.log_panel.show()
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
        arguments = ['-app', str(STEAM_APP), '-depot', str(STEAM_DEPOT),
                     '-manifest', str(STEAM_MANIFEST), '-qr', '-remember-password',
                     '-max-downloads', '4', '-dir', str(target)]
        if resuming:
            arguments.append('-validate')
        self._start_downloader(arguments)

    def _start_downloader(self, arguments):
        process = self.downloader = QProcess(self)
        process.setWorkingDirectory(self.downloader_session.name)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self.read_download)
        process.finished.connect(self.download_finished)
        process.errorOccurred.connect(self.download_process_error)
        process.start(self.download_executable, arguments)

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
            if prompt := qr_prompt(line):
                self.qr_rows = []
                self.status.setText(tr(prompt))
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
                        self.qr.setFixedSize(code.width() + 16, code.height() + 16)
                        self.qr.setPixmap(code)
                        self.intro_box.hide()
                        self.qr_box.show()
                        self.qr_rows = None
                        self.log_panel.append(tr('[QR-код показан]'))
                    continue
                self.qr_rows = None
            if QR_ROW.fullmatch(line):
                continue
            self.log_panel.append(line)
            if user_match := re.search(r'Logging\s+[\'"]?([^\'"\s]+)[\'"]?\s+into\s+Steam', line, re.IGNORECASE):
                self.download_username = user_match.group(1)
            if found := DEPOT_PROGRESS.match(line):
                percent = float(found[1].replace(',', '.'))
                if self.download_percent <= percent <= 100:
                    self.download_percent = percent
            elif line.startswith('Pre-allocating '):
                self.qr_box.hide()
                self.intro_box.show()
                self.prealloc_count += 1
                self.status.setText(tr('Подготавливаем место на диске ({count} файлов)…').format(count=self.prealloc_count))
            elif line.startswith(('Downloading depot ', 'Processing depot ')):
                self.qr_box.hide()
                self.intro_box.show()
                self.status.setText(tr('Получаем список файлов сборки…'))
            elif any(tok in line.lower() for tok in ('got session token', 'logged in')):
                self.qr_box.hide()
                self.intro_box.show()
                self.status.setText(tr('Вход в Steam выполнен, получаем список файлов…'))
            elif (line.startswith(('Error', 'Failed', 'Depot', 'App'))
                  or any(tok in line.lower() for tok in DEPOT_ERROR_TOKENS)):
                self.download_error = line.strip()[:260]
        if self.download_percent >= 0:
            self.qr_box.hide()
            self.intro_box.show()
            self.progress.setRange(0, 1000)
            self.progress.setValue(round(self.download_percent*10))
            if self.download_stage == 'classic':
                self.status.setText(tr('Докачиваем классические карты — {percent:.1f}%').format(percent=self.download_percent))
            elif self.download_stage == 't49':
                self.status.setText(tr('Докачиваем текстуры T49 П — {percent:.1f}%').format(percent=self.download_percent))
            else:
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

    def _start_extra(self, stage):
        """Use only the session created for this 11.22 download."""
        if not self.download_username or not self.download_executable or self.downloader_session is None:
            return False
        if stage == 't49':
            from .client_t49_textures import DEPOT_MANIFEST, TEXTURES, USA
            target = self.download_target.parent/'t49-textures'
            names = [(USA/name).as_posix() for name in TEXTURES]
            message = tr('Докачиваем классические текстуры T49 П (~4 МБ)…')
        else:
            from .classic_maps import DEPOT_MANIFEST, DEPOT_DIRECTORY, inventory
            target = self.download_target.parent/DEPOT_DIRECTORY
            names = sorted(inventory())
            message = tr('Докачиваем три карты Blitz 7.8 (~88 МиБ)…')
        if target.is_symlink() or (target.exists() and not target.is_dir()):
            raise ValueError(f'Invalid optional depot directory: {target}')
        filelist = Path(self.downloader_session.name)/f'{stage}-filelist.txt'
        filelist.write_text('\n'.join(names) + '\n', encoding='ascii')
        self.download_stage = stage
        self.download_percent = -1.
        self.download_output = b''
        self.download_error = ''
        self.prealloc_count = 0
        self.progress.setRange(0, 0)
        self.status.setText(message)
        self._start_downloader([
            '-app', str(STEAM_APP), '-depot', str(STEAM_DEPOT),
            '-manifest', str(DEPOT_MANIFEST),
            '-username', self.download_username, '-remember-password',
            '-filelist', str(filelist), '-dir', str(target),
        ])
        return True

    def download_finished(self, code, exit_status):
        self.read_download(final=True)
        stage = self.download_stage
        self.downloader.deleteLater()
        self.downloader = None
        failed = code or exit_status != QProcess.NormalExit
        if not self.closing and not self.download_cancelled and not (stage == 'blitz' and failed):
            if failed:
                self.log_panel.append(tr('Не удалось скачать дополнительные ресурсы. Основная сборка доступна.'))
            pending = {'blitz': ('t49', 'classic'), 't49': ('classic',), 'classic': ()}
            for extra in pending[stage]:
                try:
                    if self._start_extra(extra):
                        return
                except (OSError, ValueError) as error:
                    self.log_panel.append(str(error))
        if self.log_file is not None:
            try:
                self.log_file.close()
            except OSError:
                pass
            self.log_file = None
        self.download_lock.unlock()
        self.download_lock = None
        cleanup_error = None
        try:
            self.downloader_session.cleanup()
        except OSError as error:
            cleanup_error = str(error)
        self.downloader_session = None
        self.stop.hide()
        self.qr.clear()
        self.qr_box.hide()
        self.intro_box.show()
        self.manual.setVisible(self._manual_expanded)
        self.manual_toggle.setEnabled(True)
        self.set_working(False)
        if self.closing:
            super().reject()
        elif cleanup_error is not None:
            self.progress.hide()
            self.status.setText(tr('Не удалось очистить временную папку Steam. Закрой DepotDownloader и повтори попытку.'))
            self.status.setToolTip(cleanup_error)
        elif self.download_cancelled:
            self.progress.hide()
            self.status.setText(tr('Загрузка остановлена.'))
        elif stage == 'blitz' and failed:
            self.progress.hide()
            detail = self.download_error
            if not detail and self.log_panel._lines:
                detail = self.log_panel._lines[-1][:260]
            hint = friendly_depot_error(detail) or friendly_error(detail)
            if hint:
                message = tr(hint)
            elif detail:
                message = tr('Steam не завершил загрузку: {detail}').format(detail=detail)
            else:
                message = tr('Steam не завершил загрузку (код выхода {code}). Проверь соединение и повтори попытку.').format(code=code)
            self.status.setText(message)
            self.status.setToolTip(detail)
            self.log_panel.expand()
        else:
            self.folder.setText(str(self.download_target))
            self.verify()

    def set_working(self, active):
        for widget in (self.folder, self.browse, self.download, self.change_folder, self.manual_toggle):
            widget.setEnabled(not active)
        self.check.setEnabled((not active) and bool(self.folder.text().strip()))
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
            if self.resume_parent is not None and (self.resume_parent/DEPOT_FOLDER/'wotblitz.exe').is_file():
                self.folder.setText(str(self.resume_parent/DEPOT_FOLDER))
                return
            candidates = find_depots(self.steam)
            if candidates:
                self.folder.setText(str(candidates[0]))

    def choose(self):
        selected = QFileDialog.getExistingDirectory(self, tr('Выбрать папку со скачанной сборкой'), self.folder.text())
        if selected:
            self.folder.setText(selected)

    def invalidate(self):
        self.selected_game = ''
        if hasattr(self, 'check'):
            self.check.setEnabled(bool(self.folder.text().strip()) and self.downloader is None)
        if hasattr(self, 'use'):
            self.use.setEnabled(False)
            self.progress.hide()
            self.download.setObjectName('primary')
            self.download.style().unpolish(self.download)
            self.download.style().polish(self.download)
            self.status.setText(tr('Выбери папку и нажми «Скачать автоматически (Steam QR)» или «Проверить файлы».'))

    def verify(self):
        if self.downloader is not None or (self.worker and self.worker.isRunning()):
            return
        if not self.folder.text().strip():
            self.status.setText(tr('Сначала скачай сборку или укажи папку со скачанными файлами в блоке ниже.'))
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
        self.status.setText(tr('Проверяем скачанные файлы — {percent}%').format(
            percent=value//10))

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
            self.download.setDefault(False)
            self.use.setDefault(True)
            self.use.setFocus()
            self.download.setObjectName('')
            self.download.style().unpolish(self.download)
            self.download.style().polish(self.download)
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


class DepotWorker(QThread):
    """Run a QR download. Only images, progress and known errors reach the GUI."""
    progress = Signal(str, object, object)
    qr_ready = Signal(object)
    log_line = Signal(str)

    def run_depot(self, arguments, cwd, message, env=None):
        self.progress.emit('Подключаемся к Steam…', 0, 0)
        process = QProcess()
        process.setWorkingDirectory(str(cwd))
        if env is not None:
            process.setEnvironment([f'{k}={v}' for k, v in env.items()])
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        process.start(arguments[0], arguments[1:])
        if not process.waitForStarted():
            raise ValueError('Не удалось запустить DepotDownloader.')
        rows, tail, hint, raw_error, percent = None, b'', '', '', -1
        try:
            while True:
                if self.isInterruptionRequested():
                    raise InterruptedError('Загрузка остановлена.')
                process.waitForReadyRead(200)
                finished = process.state() == QProcess.NotRunning
                lines = (tail + bytes(process.readAllStandardOutput())).split(b'\n')
                tail = b'' if finished else lines.pop()[-8192:]
                for raw in lines:
                    line = raw.decode('utf-8', errors='replace').rstrip('\r')
                    if prompt := qr_prompt(line):
                        rows = []
                        self.qr_ready.emit(None)
                        self.progress.emit(prompt, 0, 0)
                        continue
                    if rows is not None:
                        if not line and not rows:
                            continue
                        if b'\xdb' in raw:
                            line = raw.decode('cp437').rstrip('\r')
                        if QR_ROW.fullmatch(line) and (not rows or len(line) == len(rows[0])):
                            rows.append(line)
                            if len(rows)*2 == len(line):
                                self.qr_ready.emit(qr_image(rows))
                                rows = None
                            continue
                        rows = None
                    if match := DEPOT_PROGRESS.match(line):
                        value = int(float(match[1].replace(',', '.'))*10)
                        if percent < value <= 1000:
                            percent = value
                            self.progress.emit(message, percent, 1000)
                    elif line.startswith('Logging in with QR code'):
                        self.progress.emit('Запрашиваем QR-код у Steam…', 0, 0)
                    elif line.startswith(('Got session token', 'Pre-allocating ')):
                        self.progress.emit('Вход в Steam выполнен, готовим загрузку…', 0, 0)
                    elif line.startswith(('Downloading depot ', 'Processing depot ')):
                        self.progress.emit('Получаем список файлов сборки…', 0, 0)
                    elif any(token in line.lower() for token in DEPOT_ERROR_TOKENS):
                        raw_error = line.strip()[:260]
                        hint = friendly_depot_error(line) or hint
                    if line.strip() and rows is None and not QR_ROW.fullmatch(line):
                        self.log_line.emit(line.strip())
                if finished:
                    break
            if process.exitCode() or process.exitStatus() != QProcess.NormalExit:
                raise ValueError(hint or raw_error or 'Steam не завершил загрузку. Проверь соединение и повтори попытку.')
        finally:
            if process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(-1)
            self.qr_ready.emit(None)


class UpgradeWorker(DepotWorker):
    """Run verification, QR sign-in and the final transaction off the GUI thread."""
    local_incomplete = Signal(int, str)

    def __init__(self, parent, settings, receipt, local=None):
        super().__init__(parent)
        self.settings, self.receipt, self.local = settings, receipt, local
        self.result = None
        self.error = ''
        self.cancelled = False
        self.allow_steam = Event()

    def run(self):
        from .client_upgrade import upgrade
        try:
            self.result = upgrade(self.settings, self.receipt, self.fetch,
                                  progress=self.progress.emit, cancelled=self.isInterruptionRequested)
        except InterruptedError:
            self.cancelled = True
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__

    def fetch(self, target, filelist):
        from .steam_depot import local_delta
        if self.local:
            missing = local_delta(self.local, target, filelist, progress=self.progress.emit,
                                  cancelled=self.isInterruptionRequested)
            if not missing:
                return
            # Keep the verified local files in this transaction. Never contact
            # Steam during a local upgrade unless the user opts in.
            self.local_incomplete.emit(len(missing), missing[0])
            while not self.allow_steam.wait(.2):
                if self.isInterruptionRequested():
                    raise InterruptedError('Обновление остановлено.')
            filelist.write_text('\n'.join(missing)+'\n', encoding='utf-8')
        if self.isInterruptionRequested():
            raise InterruptedError('Обновление остановлено.')
        self.fetch_steam(target, filelist)

    def fetch_steam(self, target, filelist):
        from .steam_depot import delta_command
        executable = bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
        if not executable:
            raise ValueError('DepotDownloader не найден. Укажи локальную сборку 11.22.')
        self.run_depot(delta_command(executable, target, filelist), target.parent, 'Загружаем изменения 11.22…')


class UpgradeDialog(QDialog):
    def __init__(self, parent, settings, receipt):
        super().__init__(parent)
        self.settings, self.receipt = settings, receipt
        self.worker = self.result_data = None
        self.setWindowTitle(tr('Обновление Blitz до 11.22'))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        layout.addWidget(label(tr('Blitz 11.21 → 11.22'), 'title'))
        layout.addWidget(label(tr('Повторно используем файлы 11.21 и загрузим только изменения. '
                                  'Закрой игру и останови локальный сервер. Профиль и установленные моды сохранятся.')))
        self.status = label('')
        layout.addWidget(self.status)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignCenter)
        self.qr.hide()
        layout.addWidget(self.qr)
        self.bar = QProgressBar()
        self.bar.hide()
        layout.addWidget(self.bar)
        self.steam = button(tr('Обновить через Steam QR'), self.start_steam, True)
        self.existing = button(tr('Использовать локальную сборку 11.22'), self.choose_local)
        self.stop = button(tr('Отмена'), self.reject)
        layout.addWidget(self.steam)
        layout.addWidget(self.existing)
        layout.addWidget(self.stop)

    def start_steam(self):
        if self.worker:
            self.steam.hide()
            self.worker.allow_steam.set()
            return
        self.start(None)

    def offer_missing(self, count, name):
        if self.worker and not self.worker.isInterruptionRequested():
            self.bar.hide()
            self.status.setText(tr('В локальной сборке отсутствуют или изменены файлы ({count}). '
                                   'Первый файл — {name}. Можно докачать только недостающее или отменить обновление.')
                                .format(count=count, name=name))
            self.steam.setText(tr('Докачать недостающее через Steam QR'))
            self.steam.show()

    def choose_local(self):
        path = QFileDialog.getExistingDirectory(self, tr('Выбери папку Blitz 11.22'), self.settings.game)
        if path:
            self.start(Path(path))

    def start(self, local):
        if self.worker:
            return
        self.steam.hide()
        self.existing.hide()
        self.update_status('Сверяем файлы 11.21 и 11.22…', 0, 0)
        self.worker = UpgradeWorker(self, self.settings, self.receipt, local)
        self.worker.progress.connect(self.update_status)
        self.worker.qr_ready.connect(self.show_qr)
        self.worker.local_incomplete.connect(self.offer_missing)
        self.worker.finished.connect(self.finished_upgrade)
        self.worker.start()

    def update_status(self, message, done, total):
        self.qr.hide()
        self.status.setText(tr(message))
        self.bar.setRange(0, 1000 if total else 0)
        if total:
            self.bar.setValue(done*1000//total)
        self.bar.show()
        if message == 'Сохраняем обновлённый клиент…':
            self.stop.setEnabled(False)

    def show_qr(self, image):
        if image is None:
            self.qr.hide()
            self.qr.clear()
        else:
            self.qr.setPixmap(QPixmap.fromImage(image))
            self.qr.show()

    def finished_upgrade(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.show_qr(None)
        if worker.result:
            self.result_data = worker.result
            super().accept()
        elif worker.cancelled:
            super().reject()
        else:
            self.status.setText(tr(friendly_error(worker.error) or worker.error))
            self.steam.setText(tr('Обновить через Steam QR'))
            self.steam.show()
            self.existing.show()
            self.stop.setEnabled(True)
            self.bar.hide()

    def reject(self):
        if self.worker:
            if self.stop.isEnabled():
                self.worker.requestInterruption()
                self.stop.setEnabled(False)
                self.status.setText(tr('Останавливаем обновление…'))
            return
        super().reject()

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)
