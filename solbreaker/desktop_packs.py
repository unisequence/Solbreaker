"""GUI dialog for installing and removing .sbpack mod/content packs."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from .desktop_i18n import tr
from .packs import PackError, install_pack, list_packs, uninstall_pack


class PacksDialog(QDialog):
    """Minimal manager dialog for .sbpack archives on a prepared client/lab."""

    def __init__(self, parent, lab: Path):
        super().__init__(parent)
        self.lab = Path(lab)
        self.changed = False
        self.setWindowTitle(tr('Паки расширений (.sbpack)'))
        self.setMinimumSize(520, 360)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        hint = QLabel(tr(
            'Встроенные танки, режимы и камуфляжи уже работают без паков. '
            'Здесь можно устанавливать дополнительные пользовательские паки (.sbpack) со скинами, озвучкой или новой техникой '
            'с автоматическим бэкапом и откатом. Если сервер запущен — перезапусти его после установки пака с танками.'
        ))
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        buttons = QHBoxLayout()
        self.install_btn = QPushButton(tr('Установить .sbpack…'))
        self.remove_btn = QPushButton(tr('Удалить выбранный'))
        close_btn = QPushButton(tr('Закрыть'))

        self.install_btn.clicked.connect(self._on_install)
        self.remove_btn.clicked.connect(self._on_remove)
        close_btn.clicked.connect(self.accept)

        buttons.addWidget(self.install_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self._refresh()

    def _refresh(self):
        self.list_widget.clear()
        try:
            packs = list_packs(self.lab)
        except PackError as exc:
            QMessageBox.warning(self, tr('Ошибка'), str(exc))
            packs = []
        if not packs:
            item = QListWidgetItem(tr('Дополнительные паки пока не установлены (встроенный контент уже активен).'))
            item.setFlags(Qt.NoItemFlags)
            self.list_widget.addItem(item)
            self.remove_btn.setEnabled(False)
            return
        for rec in packs:
            scope_label = tr('клиент + сервер') if rec.get('scope') == 'shared' else tr('только клиент')
            text = f"{rec['name']}  v{rec['version']}  [{scope_label}]  ({rec['id']})"
            if rec.get('description'):
                text += f"\n{rec['description']}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, rec['id'])
            self.list_widget.addItem(item)
        self.list_widget.setCurrentRow(0)
        self.remove_btn.setEnabled(True)

    def _on_install(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr('Выбери файл .sbpack'),
            str(Path.home()),
            tr('Solbreaker Packs (*.sbpack *.zip)'),
        )
        if not path:
            return
        try:
            rec = install_pack(self.lab, Path(path))
        except (PackError, OSError, ValueError) as exc:
            detail = str(exc)
            if 'missing manifest.json' in detail:
                detail = tr('Выбранный файл не является паком Solbreaker (.sbpack): внутри нет manifest.json.')
            QMessageBox.critical(self, tr('Не удалось установить пак'), detail)
            return
        self.changed = True
        self._refresh()
        QMessageBox.information(
            self,
            tr('Пак установлен'),
            tr('Установлен пак: {name} v{version}').format(name=rec['name'], version=rec['version']),
        )

    def _on_remove(self):
        item = self.list_widget.currentItem()
        if item is None:
            return
        pack_id = item.data(Qt.UserRole)
        if not pack_id:
            return
        reply = QMessageBox.question(
            self,
            tr('Удалить пак?'),
            tr('Удалить пак «{pack_id}» и восстановить оригинальные файлы?').format(pack_id=pack_id),
        )
        if reply != QMessageBox.Yes:
            return
        try:
            uninstall_pack(self.lab, pack_id)
        except (PackError, OSError, ValueError) as exc:
            QMessageBox.critical(self, tr('Не удалось удалить пак'), str(exc))
            return
        self.changed = True
        self._refresh()
