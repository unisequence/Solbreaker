"""Private per-installation hangars, with explicit opt-in Steam downloads."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QVBoxLayout, QWidget)

from . import client_hangar, hangar_depot, hangars
from .connection import ensure_lab
from .desktop import button, label
from .desktop_depot import DepotLogPanel, DepotWorker
from .desktop_i18n import tr


TITLES = {
    'default': 'Стандартный 2022+',
    'classic': 'Старый ангар',
    'dune_2026': 'Дюна',
    'halloween_2026': 'Хэллоуин 2026',
    'premium_2018': 'Премиумный 2018',
    'new_year_2021': 'Новый год 2021',
    'may_2020': '9 Мая 2020 · Лес',
    'may_2017': '9 Мая 2017 · Площадь',
    'halloween_2016': 'Хэллоуин 2016',
    'halloween_2017': 'Хэллоуин 2017 · 40K',
    'halloween_2018': 'Хэллоуин 2018 · Mad Games',
    'halloween_2019': 'Хэллоуин 2019',
    'halloween_2020': 'Хэллоуин 2020',
    'halloween_2021': 'Хэллоуин 2021',
    'halloween_2022': 'Хэллоуин 2022',
    'custom': 'Свой ангар',
}


class HangarWorker(DepotWorker):
    def __init__(self, parent, lab, key, download, source):
        super().__init__(parent)
        self.lab, self.key, self.download, self.source = lab, key, download, source
        self.error = ''

    def fetch(self, args, cwd, env):
        self.run_depot(args, cwd, 'Загружаем ангар…', env)
        if self.isInterruptionRequested():
            raise InterruptedError
        self.progress.emit('Проверяем файлы ангара…', 0, 0)

    def run(self):
        try:
            if self.download:
                hangar_depot.download(self.lab, self.key, run=self.fetch)
            else:
                client_hangar.apply(self.lab, self.key, source=self.source)
        except InterruptedError:
            pass
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class HangarProgress(QDialog):
    def __init__(self, parent, lab, key, download, source):
        super().__init__(parent)
        self.setWindowTitle(tr(TITLES[key]))
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        self.status = label(tr('Подключаемся к Steam…') if download else tr('Применяем ангар…'))
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignCenter)
        self.qr.hide()
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.log = DepotLogPanel(self) if download else None
        self.stop = button(tr('Отмена'), self.reject)
        self.stop.setVisible(download)
        for widget in (self.status, self.qr, self.bar, *( (self.log,) if self.log else () ), self.stop):
            layout.addWidget(widget)
        self.worker = HangarWorker(self, lab, key, download, source)
        self.worker.progress.connect(self.progress)
        self.worker.qr_ready.connect(self.show_qr)
        if self.log is not None:
            self.worker.log_line.connect(self.log.append)
        self.worker.finished.connect(self.accept)

    def progress(self, text, done, total):
        self.status.setText(tr(text))
        self.bar.setRange(0, total)
        if total:
            self.bar.setValue(done)
            self.show_qr(None)
        if text == 'Проверяем файлы ангара…':
            self.stop.setEnabled(False)

    def show_qr(self, image):
        if image is None:
            self.qr.clear()
            self.qr.hide()
        else:
            self.qr.setPixmap(QPixmap.fromImage(image))
            self.qr.show()
        self.adjustSize()

    def reject(self):
        if self.worker.isRunning():
            if self.worker.download and self.stop.isEnabled():
                self.worker.requestInterruption()
                self.stop.setEnabled(False)
            return
        super().reject()

    def run(self):
        self.worker.start()
        self.exec()
        self.worker.wait()
        return self.worker.error


class HangarPicker(QWidget):
    def __init__(self):
        super().__init__()
        self.lab = None
        self.active = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setAccessibleName(tr('Ангар'))
        for key in TITLES:
            if key in ('premium_2018', 'custom'):
                self.combo.insertSeparator(self.combo.count())
            self.combo.addItem(tr(TITLES[key]), key)
        self.combo.activated.connect(self.select)
        layout.addWidget(self.combo)
        self.hint = label('', 'muted')
        layout.addWidget(self.hint)
        controls = QHBoxLayout()
        self.download = button(tr('Скачать'), lambda: self.run(download=True))
        self.apply = button(tr('Применить'), self.run)
        self.folder = button(tr('Из папки…'), self.choose_folder)
        self.pack = button('.sbpack…', self.choose_pack)
        self.reset = button(tr('Сбросить на стандартный'), lambda: self.run(key='default'))
        for widget in (self.download, self.apply, self.folder, self.pack, self.reset):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)

    def bind(self, field):
        self.field = field
        field.textChanged.connect(self.refresh)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, *, selection=None):
        try:
            text = self.field.text().strip()
            if not text:
                raise ValueError
            self.lab, manifest = ensure_lab(Path(text).expanduser())
            self.active = manifest.get('hangar', 'default')
            if self.active not in TITLES:
                raise ValueError
        except (OSError, KeyError, TypeError, ValueError):
            self.lab = self.active = None
        self.combo.setEnabled(self.lab is not None)
        self.combo.setCurrentIndex(self.combo.findData(selection or self.active or 'default'))
        self.update_actions()

    def update_actions(self):
        key = self.combo.currentData()
        history = key in hangars.HISTORY and self.lab is not None
        ready = history and hangar_depot.cached(self.lab, key)
        self.download.setVisible(history)
        self.download.setText(tr('Скачать заново') if ready else tr('Скачать'))
        self.apply.setVisible(history)
        self.apply.setEnabled(bool(ready and key != self.active))
        self.folder.setVisible(key == 'custom')
        self.pack.setVisible(key == 'custom')
        self.reset.setVisible(self.active not in ('default', None))
        if not self.lab:
            text = tr('Сначала подготовь клиент Solbreaker.')
        elif history:
            size = sum(size for _, size, _ in hangar_depot.inventory()[key]['files']) / (1 << 20)
            state = tr('Скачан') if ready else 'Steam'
            text = f'{state} · {size:.1f} {tr("МиБ")}  ·  ' + tr('Выбран ангар «{}»').format(tr(TITLES[self.active]))
        elif key == 'custom':
            text = tr('Выбери папку со сценой или пакет .sbpack из надёжного источника.')
        else:
            text = tr('Встроенный ангар. Изменения будут видны при следующем запуске игры.')
        self.hint.setText(text)

    def select(self):
        if self.combo.currentData() in hangars.BUILTINS and self.combo.currentData() != self.active:
            self.run()
        else:
            self.update_actions()

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr('Выбрать папку с ангаром'))
        if path:
            self.run(source=Path(path))

    def choose_pack(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('Выбрать пакет ангара'), '', 'Solbreaker (*.sbpack)')
        if path:
            self.run(source=Path(path))

    def run(self, *, key=None, download=False, source=None):
        key = key or self.combo.currentData()
        dialog = HangarProgress(self, self.lab, key, download, source)
        error = dialog.run()
        dialog.deleteLater()
        self.refresh(selection=key if download else None)
        if error:
            summary = tr('Не удалось скачать ангар.') if download else tr('Не удалось применить ангар.')
            QMessageBox.warning(self, tr('Ангар'), summary + '\n' + tr(error))
