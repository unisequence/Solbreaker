"""Standalone on-demand downloader and installer for optional Blitz 7.8 maps."""
import os
from pathlib import Path
import shutil
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout

from . import classic_maps, client_classic_maps, steam_depot
from .connection import ensure_lab
from .desktop import button, label
from .desktop_depot import DepotLogPanel, DepotWorker
from .desktop_i18n import tr
from .platform_runtime import require_executable_idle
from .staging import ProcessDirectory


def missing_classic_maps(client_path):
    """Cheap launcher check: True when a prepared 11.22 lab lacks any 7.8 map."""
    try:
        text = str(client_path).strip()
        if not text:
            return False
        lab, manifest = ensure_lab(Path(text).expanduser())
    except (OSError, KeyError, TypeError, ValueError):
        return False
    installed = set((manifest.get('classic_maps') or {}).get('maps') or ())
    if installed >= set(classic_maps.MAPS):
        data = lab / 'client/Data/3d/Maps'
        if all((data / stem).is_dir() for _, stem in classic_maps.MAPS.values()):
            return False
    return True


def _terminal(args, cwd, env):
    if subprocess.run(args, cwd=cwd, env=env).returncode:
        raise ValueError('Steam download failed')


def download_and_install(lab, *, run=_terminal, on_stage=None):
    """Download only the Blitz 7.8 map depot (~92 MiB) and install it into lab."""
    lab, _ = ensure_lab(lab)
    require_executable_idle(lab / 'client/wotblitz.exe')
    exe = steam_depot.bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
    if not exe:
        raise ValueError('DepotDownloader not found')
    target = lab.parent / classic_maps.DEPOT_DIRECTORY
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError(f'Invalid optional depot directory: {target}')
    target.mkdir(parents=True, exist_ok=True)
    with ProcessDirectory(prefix='.classic-maps-', dir=lab / 'private') as temp:
        temp = Path(temp)
        filelist = temp / 'classic-7.8-filelist.txt'
        filelist.write_text('\n'.join(sorted(classic_maps.inventory())) + '\n', encoding='ascii')
        args = steam_depot.qr_depot_command(
            exe, target, manifest=classic_maps.DEPOT_MANIFEST, filelist_path=filelist)
        env = os.environ.copy()
        if os.name != 'nt':
            for name in ('HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'DOTNET_CLI_HOME'):
                env[name] = str(temp)
        run([*args, '-loginid', str(os.getpid())], temp, env)
    if on_stage:
        on_stage('Устанавливаем классические карты 7.8…')
    return client_classic_maps.restore(lab, target)


class ClassicMapsWorker(DepotWorker):
    def __init__(self, parent, lab):
        super().__init__(parent)
        self.lab = lab
        self.error = ''
        self.result = None

    def fetch(self, args, cwd, env):
        self.run_depot(args, cwd, 'Докачиваем три карты Blitz 7.8 (~92 МиБ)…', env)
        if self.isInterruptionRequested():
            raise InterruptedError

    def stage(self, text):
        self.progress.emit(text, 0, 0)

    def run(self):
        try:
            self.result = download_and_install(self.lab, run=self.fetch, on_stage=self.stage)
        except InterruptedError:
            pass
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class ClassicMapsProgress(QDialog):
    def __init__(self, parent, lab):
        super().__init__(parent)
        self.setWindowTitle(tr('Классические карты Blitz 7.8'))
        self.setMinimumWidth(410)
        layout = QVBoxLayout(self)
        self.status = label(tr('Подключаемся к Steam…'))
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignCenter)
        self.qr.hide()
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.log_panel = DepotLogPanel(self)
        self.stop = button(tr('Отмена'), self.reject)
        for widget in (self.status, self.qr, self.bar, self.log_panel, self.stop):
            layout.addWidget(widget)
        self.worker = ClassicMapsWorker(self, lab)
        self.worker.progress.connect(self.progress)
        self.worker.qr_ready.connect(self.show_qr)
        self.worker.log_line.connect(self.log_panel.append_line)
        self.worker.finished.connect(self.accept)

    def progress(self, text, done, total):
        self.status.setText(tr(text))
        self.bar.setRange(0, total)
        if total:
            self.bar.setValue(done)
            self.show_qr(None)
        if text == 'Устанавливаем классические карты 7.8…':
            self.stop.setEnabled(False)

    def show_qr(self, image):
        if image is None:
            self.qr.clear()
            self.qr.hide()
        else:
            self.qr.setPixmap(QPixmap.fromImage(image))
            self.qr.show()

    def reject(self):
        if self.worker.isRunning():
            if self.stop.isEnabled():
                self.worker.requestInterruption()
                self.stop.setEnabled(False)
            return
        super().reject()

    def run(self):
        self.worker.start()
        self.exec()
        self.worker.wait()
        return self.worker.error
