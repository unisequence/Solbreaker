"""Keyboard-first server and client management over a local terminal or SSH."""
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import platform
import sys
import zipfile

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, RichLog, Static, TabbedContent, TabPane

from . import __version__
from .build_info import COMPATIBILITY
from .management import Manager, Settings, parse_custom_env, read_log
from .packs import install_pack, list_packs, uninstall_pack
from .resource_source import CLIENT_DEPOT_REQUIRED, lacks_client_resources
from .steam_depot import SERVER_DEPOT_FOLDER, download_depot_qr

_LOW_RAM_ENV = {
    'SOLBREAKER_OWNER_IPC': 'inline',
    'SOLBREAKER_MAP_CACHE_MIB': '128',
    'SOLBREAKER_MAP_PREWARM': '0',
}


def _env_to_line(raw: str) -> str:
    parts = [line.strip() for line in (raw or '').splitlines() if line.strip() and not line.strip().startswith('#')]
    return '; '.join(parts)


def _line_to_env(line: str) -> str:
    parts = [chunk.strip() for chunk in (line or '').replace(';', '\n').splitlines() if chunk.strip()]
    return '\n'.join(parts)


def _has_low_ram_preset(raw: str) -> bool:
    try:
        parsed = parse_custom_env(raw)
    except ValueError:
        return False
    return all(parsed.get(k) == v for k, v in _LOW_RAM_ENV.items())


def _apply_low_ram_preset(raw: str, enabled: bool) -> str:
    lines = [line.strip() for line in (raw or '').replace(';', '\n').splitlines() if line.strip()]
    kept = []
    for line in lines:
        key = line.split('=', 1)[0].strip() if '=' in line else ''
        if key in _LOW_RAM_ENV:
            continue
        kept.append(line)
    if enabled:
        for k, v in _LOW_RAM_ENV.items():
            kept.append(f'{k}={v}')
    return '\n'.join(kept)


def _process_rss_mb(pid: int | None) -> float | None:
    if not pid or sys.platform != 'linux':
        return None
    try:
        for line in Path(f'/proc/{pid}/status').read_text(encoding='ascii', errors='ignore').splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    return None


def _packs_target(settings: Settings) -> Path | None:
    for raw in (settings.client, settings.state):
        if not raw:
            continue
        candidate = Path(raw).expanduser()
        if (candidate / 'manifest.json').is_file() or (candidate / 'client').is_dir():
            return candidate
    return Path(settings.client).expanduser() if settings.client else None


class PathPrompt(ModalScreen):
    CSS = '''
    PathPrompt { align: center middle; background: $background 80%; }
    #modal-dialog { width: 72; height: auto; padding: 2 3; background: #14141f; border: solid #5b5280; }
    #modal-dialog Input { margin: 1 0; background: #09090d; border: tall #2c2c3e; }
    #modal-dialog Input:focus { border: tall #d4c4ff; }
    #modal-dialog Horizontal { height: auto; margin-top: 1; }
    '''

    def __init__(self, title: str, initial: str = '', placeholder: str = '', confirm_label: str = 'OK',
                 *, must_not_exist: bool = False):
        super().__init__()
        self._title = title
        self._initial = initial
        self._placeholder = placeholder
        self._confirm_label = confirm_label
        self._must_not_exist = must_not_exist

    def compose(self):
        with VerticalScroll(id='modal-dialog'):
            yield Label(self._title)
            yield Input(self._initial, placeholder=self._placeholder, id='modal-input')
            with Horizontal():
                yield Button(self._confirm_label, id='confirm', variant='primary')
                yield Button('Отмена', id='cancel')

    def on_button_pressed(self, event):
        event.stop()
        value = self.query_one('#modal-input', Input).value.strip()
        if event.button.id == 'cancel':
            self.dismiss(None)
        elif not value:
            self.notify('Заполни поле', severity='warning')
        elif self._must_not_exist and Path(value).expanduser().exists():
            self.notify('Выбери новое имя файла', severity='warning')
        else:
            self.dismiss(value)


class ExportPath(PathPrompt):
    def __init__(self):
        super().__init__('Новый файл подключения', str(Path.home() / 'solbreaker-connection.json'),
                         confirm_label='Экспортировать', must_not_exist=True)


class RequiredAssetsPrompt(ModalScreen):
    CSS = PathPrompt.CSS.replace('PathPrompt', 'RequiredAssetsPrompt')

    def compose(self):
        from .wot_pc.required import REQUIRED_MESSAGE

        with VerticalScroll(id='modal-dialog'):
            yield Label(REQUIRED_MESSAGE)
            yield Label('Первая загрузка занимает около 22 ГБ. Если у тебя уже установлен World of Tanks, укажи его папку res/packages.')
            yield Input(placeholder='Папка пакетов WoT', id='wot-pc-packages')
            with Horizontal():
                yield Button('Установить', id='install', variant='primary')
                yield Button('Закрыть', id='cancel')

    def on_button_pressed(self, event):
        event.stop()
        packages = self.query_one('#wot-pc-packages', Input).value.strip()
        self.dismiss(packages if event.button.id == 'install' else None)


class Terminal(App):
    TITLE = f'Solbreaker {__version__}'
    SUB_TITLE = COMPATIBILITY
    BINDINGS = [
        ('ctrl+q', 'quit', 'Выход'),
        ('f5', 'refresh_log', 'Обновить server.log'),
        ('ctrl+l', 'clear_log', 'Очистить журнал'),
    ]
    CSS = '''
    Screen { background: #09090d; color: #eceaf5; }
    Header { background: #0f0f16; color: #d4c4ff; }
    Footer { background: #0f0f16; color: #a7a3ba; }
    #status { height: 3; padding: 1 2; background: #13131d; color: #d4c4ff; border-bottom: solid #242436; }
    #status.running { color: #34d399; }
    #status.error { color: #f87171; }
    TabbedContent { height: 1fr; }
    TabPane { padding: 1 2; }
    .help { color: #9490a8; margin-bottom: 1; height: auto; }
    .section { margin-top: 1; text-style: bold; color: #d4c4ff; height: auto; }
    .card { padding: 1 2; margin-bottom: 1; background: #0f0f16; border: solid #232334; height: auto; }
    .buttons { height: auto; margin: 1 0; }
    Button { margin-right: 1; background: #1b1b29; color: #eceaf5; border: tall #2f2f45; }
    Button.-primary { background: #d4c4ff; color: #09090d; border: tall #d4c4ff; }
    Button:focus { border: tall #e9dfff; }
    Input { margin: 0 0 1 0; background: #0c0c12; border: tall #28283b; color: #eceaf5; }
    Input:focus { border: tall #d4c4ff; }
    Checkbox { margin: 0 0 1 0; background: transparent; color: #d6d3e6; }
    RichLog { background: #07070b; border: solid #232334; height: 1fr; }
    #packs-list { padding: 1 2; background: #0f0f16; border: solid #232334; height: auto; margin-bottom: 1; color: #d6d3e6; }
    #notice { height: 2; padding: 0 2; color: #a7a3ba; background: #0f0f16; border-top: solid #232334; }
    '''

    def __init__(self, config):
        super().__init__()
        self.config = Path(config)
        self.manager = Manager(Settings.load(config))

    def input_field(self, key, title, *, value=None, placeholder=''):
        yield Label(title)
        text = str(getattr(self.manager.settings, key)) if value is None else value
        yield Input(text, placeholder=placeholder, id='field-'+key)

    def compose(self) -> ComposeResult:
        settings = self.manager.settings
        yield Header()
        yield Static('', id='status', markup=False)
        with TabbedContent():
            with TabPane('Сервер', id='server-tab'):
                with VerticalScroll():
                    yield Label('Локальный сервер', classes='section')
                    yield Static('', id='server-telemetry', classes='card', markup=False)
                    yield Label('При выходе из TUI локальный сервер будет остановлен.\nОтдельно запущенные серверы управляются из их терминала.', classes='help')
                    with Horizontal(classes='buttons'):
                        yield Button('Запустить', id='server', variant='primary')
                        yield Button('Остановить', id='stop')
                        yield Button('Подготовить', id='prepare-server')
                        yield Button('Скачать сборку (QR)', id='download-server-depot')
                    yield Label('Параметры сервера', classes='section')
                    yield from self.input_field('server_name', 'Название сервера')
                    yield Checkbox('Песочница в боях (полёты, пресеты, стоп-время)', settings.sandbox, id='sandbox')
                    yield Checkbox('Режим 1 ГБ VPS (inline-арена, кэш карт 128 МБ, без препрогрева)',
                                   _has_low_ram_preset(settings.custom_env), id='low_ram')
                    yield Label('Обслуживание', classes='section')
                    yield Label('Резервное копирование выполняется с остановленным сервером.', classes='help')
                    with Horizontal(classes='buttons'):
                        yield Button('Сохранить', id='save')
                        yield Button('Резервная копия', id='backup')
                        yield Button('Экспорт подключения', id='export')
                        yield Button('Баг-репорт (.zip)', id='bugreport')
            with TabPane('Моды', id='packs-tab'):
                with VerticalScroll():
                    yield Label('Установленные .sbpack паки', classes='section')
                    yield Label('Паки ставятся с автоматическим откатом в папку клиента или сервера.', classes='help')
                    yield Static('', id='packs-list', markup=False)
                    with Horizontal(classes='buttons'):
                        yield Button('Установить .sbpack', id='pack-install', variant='primary')
                        yield Button('Удалить пак', id='pack-uninstall')
                        yield Button('Обновить список', id='pack-refresh')
            with TabPane('Клиент', id='client-tab'):
                yield Label('Отдельный клиент Solbreaker', classes='section')
                yield Label('Для Linux нужны установленный Steam и Proton.\nРегистрация и настройки боя доступны в игре.', classes='help')
                with Horizontal(classes='buttons'):
                    yield Button('Играть', id='play', variant='primary')
                    yield Button('Подготовить карты', id='prepare-maps')
                    yield Button('Подготовить клиент', id='prepare-client')
                yield Label(CLIENT_DEPOT_REQUIRED, id='client-depot-help', classes='help')
                yield Static('', id='map-preparation', markup=False)
            with TabPane('Пути', id='paths-tab'):
                with VerticalScroll():
                    for key, title in (('game', 'Папка совместимой сборки'), ('state', 'Данные сервера'),
                                       ('client', 'Отдельный клиент'), ('backups', 'Резервные копии')):
                        yield from self.input_field(key, title)
                    if sys.platform != 'win32':
                        yield from self.input_field('proton', 'Исполняемый файл Proton')
                        yield from self.input_field('steam', 'Папка Steam')
                    yield Checkbox('Использовать готовые Rust-библиотеки', settings.reuse_native, id='reuse_native')
                    yield Button('Сохранить', id='save-paths')
            with TabPane('Сеть', id='network-tab'):
                with VerticalScroll():
                    yield Label('Адрес имеет приоритет над файлом подключения.', classes='help')
                    for key, title in (('server_url', 'Адрес сервера для игры'), ('connection', 'JSON-профиль подключения'),
                                       ('host', 'Локальный IPv4'), ('http_port', 'HTTP-порт'),
                                       ('login_port', 'Login UDP-порт'), ('network', 'Сетевой TOML')):
                        yield from self.input_field(key, title)
                    yield from self.input_field(
                        'custom_env', 'Переменные окружения сервера (КЛЮЧ=ЗНАЧЕНИЕ через ;)',
                        value=_env_to_line(settings.custom_env),
                        placeholder='SOLBREAKER_OWNER_IPC=inline; SOLBREAKER_MAP_CACHE_MIB=128',
                    )
                    with Horizontal(classes='buttons'):
                        yield Button('Подключить клиент', id='connect', variant='primary')
                        yield Button('Применить TOML', id='network')
                        yield Button('Сохранить', id='save-network')
            with TabPane('Журнал', id='log-tab'):
                with Horizontal(classes='buttons'):
                    yield Button('Обновить server.log (F5)', id='reload-log')
                    yield Button('Очистить (Ctrl+L)', id='clear-log')
                yield RichLog(id='log', max_lines=2000, markup=False, wrap=True)
        yield Static('Выбери действие', id='notice', markup=False)
        yield Footer()

    def on_mount(self):
        self.set_interval(.25, self.poll)
        self.set_interval(1.5, self.refresh_status)
        self.refresh_status()
        self.refresh_packs()
        self.call_after_refresh(self.require_wot_pc_assets)

    def save_settings(self):
        values = asdict(self.manager.settings)
        for field in self.query(Input):
            if not field.id or not field.id.startswith('field-'):
                continue
            key = field.id.removeprefix('field-')
            raw = field.value.strip()
            values[key] = _line_to_env(raw) if key == 'custom_env' else raw
        values['reuse_native'] = self.query_one('#reuse_native', Checkbox).value
        values['sandbox'] = self.query_one('#sandbox', Checkbox).value
        low_ram = self.query_one('#low_ram', Checkbox).value
        values['custom_env'] = _apply_low_ram_preset(values.get('custom_env', ''), low_ram)
        # Validate custom_env syntax early before persisting.
        parse_custom_env(values['custom_env'])
        env_input = self.query_one('#field-custom_env', Input)
        normalized = _env_to_line(values['custom_env'])
        if env_input.value != normalized:
            env_input.value = normalized
        if any(values[key] != getattr(self.manager.settings, key) for key in ('connection', 'server_url')):
            values['play_mode'] = 'auto'
        settings = Settings(**values)
        self.manager.update_settings(settings)
        settings.save(self.config)

    def on_input_changed(self, event: Input.Changed):
        if event.input.id == 'field-game':
            self.refresh_client_preparation(event.value.strip())

    def refresh_client_preparation(self, game):
        missing_ui = lacks_client_resources(game)
        self.query_one('#prepare-client', Button).disabled = missing_ui
        self.query_one('#client-depot-help', Label).display = missing_ui

    def refresh_packs(self):
        try:
            view = self.query_one('#packs-list', Static)
        except NoMatches:
            return
        target = _packs_target(self.manager.settings)
        if target is None or not target.exists():
            view.update('Папка клиента или сервера ещё не подготовлена.')
            return
        try:
            packs = list_packs(target)
        except (OSError, ValueError) as error:
            view.update(f'Не удалось прочитать список паков: {error}')
            return
        if not packs:
            view.update(f'Папка: {target}\nУстановленных .sbpack паков нет.')
            return
        lines = [f'Папка: {target}  ({len(packs)} шт.)', '']
        for item in packs:
            pid = item.get('id', '?')
            ver = item.get('version', '?')
            name = item.get('name') or pid
            lines.append(f'• {pid}  v{ver}  —  {name}')
        view.update('\n'.join(lines))

    def _install_pack(self, raw_path):
        if not raw_path:
            return
        target = _packs_target(self.manager.settings)
        if target is None:
            self.notify('Сначала укажи папку клиента или сервера', severity='error')
            return
        try:
            info = install_pack(target, Path(raw_path).expanduser())
            self.manager.notice = f"Пак установлен: {info.get('id')} v{info.get('version')}"
            self.notify(self.manager.notice, timeout=5)
            self.refresh_packs()
        except (OSError, ValueError) as error:
            self.notify(str(error), severity='error', timeout=8)
        self.poll()

    def _uninstall_pack(self, pack_id):
        if not pack_id:
            return
        target = _packs_target(self.manager.settings)
        if target is None:
            self.notify('Сначала укажи папку клиента или сервера', severity='error')
            return
        try:
            info = uninstall_pack(target, pack_id.strip())
            self.manager.notice = f"Пак удалён: {info.get('id', pack_id)}"
            self.notify(self.manager.notice, timeout=5)
            self.refresh_packs()
        except (OSError, ValueError) as error:
            self.notify(str(error), severity='error', timeout=8)
        self.poll()

    def export_bugreport(self):
        settings = self.manager.settings
        out_dir = Path(settings.backups).expanduser() if settings.backups else Path.home()
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        archive = out_dir / f'solbreaker-bugreport-{stamp}.zip'
        meta = '\n'.join([
            f'Solbreaker: {__version__} ({COMPATIBILITY})',
            f'Python: {sys.version.split()[0]}',
            f'Platform: {platform.platform()}',
            f'Server status: {self.manager.server_status()}',
            f'Host/Ports: {settings.host}:{settings.http_port} / UDP {settings.login_port}',
            f'Low-RAM preset: {_has_low_ram_preset(settings.custom_env)}',
        ]) + '\n'
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('summary.txt', meta)
            try:
                zf.writestr('logs/server.log', read_log(settings.state))
            except OSError:
                pass
            target = _packs_target(settings)
            if target is not None and target.exists():
                try:
                    packs = list_packs(target)
                    lines = [f"{p.get('id')} {p.get('version')} {p.get('name', '')}" for p in packs]
                    zf.writestr('packs.txt', '\n'.join(lines) + '\n')
                except (OSError, ValueError):
                    pass
        self.manager.notice = f'Баг-репорт сохранён: {archive}'
        self.notify(self.manager.notice, timeout=6)

    def on_button_pressed(self, event):
        action = event.button.id
        try:
            if action == 'stop':
                self.manager.stop_server()
            elif action == 'export':
                self.push_screen(ExportPath(), self.export_profile)
            elif action == 'download-server-depot':
                self.download_server_depot()
            elif action == 'bugreport':
                self.save_settings()
                self.export_bugreport()
            elif action == 'pack-refresh':
                self.refresh_packs()
            elif action == 'pack-install':
                self.push_screen(
                    PathPrompt('Путь к файлу .sbpack', placeholder='/path/to/mod.sbpack',
                               confirm_label='Установить'),
                    self._install_pack,
                )
            elif action == 'pack-uninstall':
                self.push_screen(
                    PathPrompt('ID пака для удаления', placeholder='например: my-mod-pack',
                               confirm_label='Удалить'),
                    self._uninstall_pack,
                )
            elif action == 'reload-log':
                self.action_refresh_log()
            elif action == 'clear-log':
                self.action_clear_log()
            else:
                self.save_settings()
                if action in ('save', 'save-paths', 'save-network'):
                    self.manager.notice = 'Настройки сохранены'
                    self.refresh_status()
                else:
                    if action != 'play' or not self.require_wot_pc_assets(resume=True):
                        self.manager.run(action)
                    if action not in ('play', 'prepare-maps'):
                        self.query_one(TabbedContent).active = 'log-tab'
        except (OSError, ValueError) as error:
            self.notify(str(error), severity='error', timeout=8)
        self.poll()

    def require_wot_pc_assets(self, *, resume=False):
        if not self.manager.settings.client:
            return False
        lab = Path(self.manager.settings.client).expanduser().resolve()
        if not (lab/'manifest.json').is_file() or not (lab/'client/wotblitz.exe').is_file():
            return False
        from .wot_pc.required import assets_ready
        if assets_ready(lab):
            return False
        self.push_screen(RequiredAssetsPrompt(), lambda packages: self.install_wot_pc_assets(lab, packages, resume))
        return True

    def install_wot_pc_assets(self, lab, packages, resume):
        from .wot_pc.required import REQUIRED_MESSAGE, install_required
        if packages is None:
            self.manager.notice = REQUIRED_MESSAGE
            self.poll()
            return
        try:
            with self.suspend():
                try:
                    install_required(lab, packages=Path(packages) if packages else None,
                                     report=lambda message: print(message, flush=True))
                except (OSError, ValueError, KeyboardInterrupt) as error:
                    print(str(error) or 'Установка остановлена.', flush=True)
                    try:
                        input('Нажми Enter, чтобы вернуться в TUI…')
                    except EOFError:
                        pass
                    raise
            self.manager.notice = 'Танки World of Tanks установлены'
            if resume:
                self.manager.run('play')
        except (OSError, ValueError, KeyboardInterrupt) as error:
            self.manager.notice = str(error) or REQUIRED_MESSAGE
            self.notify(self.manager.notice, severity='error')
        self.poll()

    def export_profile(self, path):
        if path:
            try:
                self.save_settings()
                self.manager.run('export', output=path)
                self.query_one(TabbedContent).active = 'log-tab'
            except (OSError, ValueError) as error:
                self.notify(str(error), severity='error')

    def download_server_depot(self):
        if self.manager.busy:
            self.notify('Дождись завершения текущей операции', severity='warning')
            return
        self.save_settings()
        current_game = self.manager.settings.game.strip()
        target_dir = Path(current_game) if current_game else (Path.home() / SERVER_DEPOT_FOLDER)
        result = None
        error_text = None
        with self.suspend():
            print(f'Скачивание серверной сборки 11.22 (~1 ГБ) в {target_dir}')
            print('Отсканируй QR-код в мобильном приложении Steam.\n', flush=True)
            try:
                result = download_depot_qr(target_dir, server_only=True)
            except (OSError, ValueError, KeyboardInterrupt) as error:
                error_text = str(error) or 'Скачивание прервано'
                print(f'\nОшибка: {error_text}', flush=True)
                try:
                    input('Нажми Enter, чтобы вернуться в TUI...')
                except EOFError:
                    pass
        if error_text is not None:
            self.notify(error_text, severity='error', timeout=8)
            return
        if result is not None:
            self.query_one('#field-game', Input).value = result['game']
            self.save_settings()
            size_mb = result['bytes'] / (1024 * 1024)
            self.manager.notice = f"Серверная сборка готова ({size_mb:.0f} МБ): {result['game']}"
            self.notify('Серверная сборка скачана и выбрана', timeout=6)

    def refresh_status(self):
        try:
            status_line = self.query_one('#status', Static)
            telemetry = self.query_one('#server-telemetry', Static)
            start = self.query_one('#server', Button)
            stop = self.query_one('#stop', Button)
            prepare_maps = self.query_one('#prepare-maps', Button)
            game = self.query_one('#field-game', Input).value.strip()
        except NoMatches:
            # The timer can fire while a modal is open or during screen teardown.
            return
        self.refresh_client_preparation(game)
        status = self.manager.server_status()
        settings = self.manager.settings
        owned = self.manager.server is not None and self.manager.server.running
        pid = getattr(getattr(self.manager.server, 'process', None), 'pid', None) if owned else None
        rss = _process_rss_mb(pid)
        dot = '●' if status == 'Сервер работает' else '○'
        status_line.set_class(status == 'Сервер работает', 'running')
        status_line.set_class('Ошибка' in status, 'error')
        extra = f'  ·  {settings.host}:{settings.http_port} / UDP {settings.login_port}'
        if rss is not None:
            extra += f'  ·  RSS {rss:.0f} МБ'
        status_line.update(f'{dot} {settings.server_name}  /  {status}{extra}')
        mode_tag = '1 ГБ VPS (inline)' if _has_low_ram_preset(settings.custom_env) else 'стандартный (queue)'
        telemetry_lines = [
            f'Статус: {status}' + (f'  (PID {pid})' if pid else ''),
            f'Сеть:   HTTP {settings.host}:{settings.http_port}   |   Login UDP {settings.login_port}',
            f'Режим:  {mode_tag}' + (f'   |   RAM сервера: {rss:.0f} МБ' if rss is not None else ''),
        ]
        telemetry.update('\n'.join(telemetry_lines))
        start.disabled = owned or self.manager.busy or status not in ('Сервер остановлен', 'Ошибка запуска сервера')
        stop.disabled = not owned
        prepare_maps.display = self.manager.can_prepare_maps
        prepare_maps.disabled = self.manager.busy or status not in (
            'Сервер остановлен', 'Ошибка запуска сервера')

    def poll(self):
        try:
            log = self.query_one('#log', RichLog)
            notice = self.query_one('#notice', Static)
            preparation = self.query_one('#map-preparation', Static)
        except NoMatches:
            self.manager.drain()
            return
        for line in self.manager.drain():
            log.write(Text(line))
        notice.update(self.manager.notice)
        preparation.update(
            self.manager.map_preparation_status() if self.manager.settings.local_connection else '')

    def action_refresh_log(self):
        try:
            self.query_one(TabbedContent).active = 'log-tab'
            log = self.query_one('#log', RichLog)
            log.clear()
            content = read_log(self.manager.settings.state)
            log.write(Text(content or 'Журнал сервера пока пуст.'))
        except OSError as error:
            self.notify(str(error), severity='error')

    def action_clear_log(self):
        try:
            self.query_one('#log', RichLog).clear()
        except NoMatches:
            pass

    def action_quit(self):
        if self.manager.busy:
            self.notify('Дождись завершения текущей операции', severity='warning')
            return
        self.manager.stop_server()
        if self.manager.server is not None and self.manager.server.running:
            self.notify('Сервер завершает работу. Нажми Ctrl+Q ещё раз после остановки')
            return
        self.exit()

    def on_unmount(self):
        self.manager.stop_server()


def run(config):
    Terminal(config).run()
