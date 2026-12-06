# Установка и запуск Solbreaker

[Быстрый запуск](../README.ru.md)

## Требования

- Linux x86-64 или Windows x64. Самодостаточный Windows-архив уже содержит
  Python и все зависимости.
- Для запуска из исходников: Python 3.11+ и Rust/Cargo 1.85+.
- C/C++ toolchain и заголовки Python; если собираешь на Linux ещё и игровой
  клиент из исходников — понадобятся `clang` и `lld` для кросс-компиляции
  `d3d11.dll`.
- Собственные файлы совместимой сборки `11.21.0.1235_7376187`. Установщик
  проверяет версию и SHA-256 оригинального `wotblitz.exe`.
- Для Linux-клиента нужны Steam и Proton.
- На Windows сервер и клиент работают нативно; WSL2 остаётся запасным вариантом.

## Установка на Linux

На Debian/Ubuntu поставь базовые пакеты (если нужен только сервер без клиента,
`clang` и `lld` можно не ставить):

```sh
sudo apt update
sudo apt install python3 python3-venv python3-dev build-essential pkg-config curl clang lld
```

Поставь Rust 1.85+ через [rustup](https://rust-lang.org/tools/install/) и
открой новый терминал, чтобы обновился `PATH`.

Из папки проекта запусти установщик с путём к оригинальной игре:

```sh
./setup.sh --game /path/to/owned/game
./start-server.sh --state data --log-file data/server.log
```

Установщик создаст `.venv`, подтянет Python-зависимости, соберёт четыре
Rust-библиотеки, проверит их загрузку и инициализирует `data/`. По умолчанию
сервер слушает loopback HTTP `127.0.0.1:18080` и UDP 20016/20017. Начальный
логин лежит в `data/private/initial-login.txt`, а профиль подключения — в
`data/connection.json`.

Чтобы заодно подготовить отдельный Linux-клиент, передай путь к Proton и Steam:

```sh
./setup.sh --game /path/to/owned/game \
  --client ./lab-client \
  --proton /path/to/proton/proton \
  --steam "$HOME/.local/share/Steam"
```

После запуска сервера игра открывается через `./lab-client/start-client.sh`.
Клиент получает чистый `wotblitz.exe`, прокси `d3d11.dll`, отдельный профиль
`documents/DAVAProject` и Proton-prefix. Тяжёлые ресурсы подключаются через
симлинки, поэтому не удаляй и не перемещай исходную папку игры. При первом
входе подтверди соглашение и зарегистрируй аккаунт (или зайди под начальным
логином сервера).

В новом профиле сначала выбран «Полигон». Для боя 7×7 переключи режим на
«Бой с ботами» справа от кнопки «В бой!».

Если `data/` уже существует, установщик не перезапишет её без явного `--resume`
(с теми же адресом и портами). Существующую папку клиента он тоже не тронет —
для чистой пересборки клиента укажи новый путь.

## Нативная установка на Windows

Распакуй архив `windows-x64.zip` в папку с правами на запись и открой
`launch-gui.vbs`. Внутри уже есть Python 3.12.16, зависимости GUI/TUI и
сервера, четыре Rust-библиотеки и `d3d11.dll`. Для терминального интерфейса
открой `launch-tui.cmd`.

Мастер попросит указать папку с оригинальной сборкой 11.21 и отдельное место
под клиент. Интернет нужен только на этапе скачивания игры; уже подготовленный
локальный клиент и сервер работают офлайн. Переносить папку Solbreaker лучше
до первичной настройки, потом пути сохраняются в конфиге.

Если у тебя уже есть готовый Windows-клиент с полной копией 11.21 в `client`,
в настройках достаточно указать его папку с `manifest.json` — сервер возьмёт
ресурсы оттуда.

Для сборки из исходников на Windows поставь Rust (GNU toolchain, через
[rustup](https://rust-lang.org/tools/install/)) и запусти подготовку из
PowerShell:

```powershell
.\setup.ps1 -Game 'D:\Games\Build-11.21.0.1235_7376187' -Client 'D:\SolbreakerClient'
.\start-server.ps1
```

Для выделенного сервера убери `-Client`. После подготовки можно запускать
`tools\start-server.cmd` двойным кликом: по умолчанию он берёт `data` и пишет
лог в `data/server.log` (другая папка задаётся через `-State 'D:\SolbreakerData'`).
Версию сервера можно посмотреть через `.\tools\start-server.cmd -Version`
(на Linux — `./start-server.sh --version`).

Чтобы сервер читал ресурсы из уже готового клиента, передай
`-ResourceClient 'D:\SolbreakerClient'` в `start-server.ps1` (или в `setup.ps1`
вместо `-Game`). Если готовые DLL уже лежат в исходниках, добавь `-SkipBuild`
к `setup.ps1`.

У оригинала и клиента должны быть разные папки: Windows-клиент копируется
полностью, так что закладывай размер игры плюс 1 GiB запаса. При первом запуске
брандмауэр Windows может спросить разрешение для локального сервера.

## Запуск через WSL2

Если нужно гонять сервер внутри Linux, а клиент нативно на Windows: поставь
WSL2 с Ubuntu ([инструкция Microsoft](https://learn.microsoft.com/en-us/windows/wsl/install)):

```powershell
wsl --install -d Ubuntu
```

Внутри Ubuntu поставь Linux-зависимости и Rust из раздела выше. Распакуй
Solbreaker и оригинальную игру в обычные папки Windows, затем выполни в
PowerShell из папки проекта:

```powershell
.\setup.ps1 -UseWsl -Game 'D:\Games\Build-11.21.0.1235_7376187' -Client 'D:\SolbreakerClient'
.\start-server.ps1 -UseWsl
```

Для другого дистрибутива WSL добавь `-Distribution Debian` к обеим командам.
Клиент запускается через `D:\SolbreakerClient\start-client.cmd` и получает
полную копию файлов (нужен размер игры + 1 GiB). Исходную папку игры тоже
держи на месте — её читает сервер.

`start-server.ps1` сам обновляет IPv4 WSL в конфигах сервера и клиента перед
стартом (аккаунты и ключи сохраняются). Это работает для локального HTTP;
для HTTPS или внешнего доступа используй сетевой профиль из [SERVER.ru.md](SERVER.ru.md).

## Ручная подготовка сервера

Все шаги `setup.sh` можно выполнить по отдельности:

```sh
python3 -m venv .venv
.venv/bin/python tools/install_dependencies.py --profile server
.venv/bin/python tools/build_native.py --jobs 2
.venv/bin/python -m solbreaker init --game /path/to/owned/game --state data
```

`tools/build_native.py` собирает все четыре Rust-библиотеки (`armor_query`,
`impact_core`, `physics_core`, `sim_core`). При `--skip-build` установщик
просто проверяет их наличие и ABI; без них физика не запустится.

`start-server.sh` запускает сервер с нативной физикой Rust и отдельным
процессом на каждую арену. По умолчанию включены 1 арена, 6 союзных ботов,
7 противников и `SOLBREAKER_SIM_WORKERS=0` — любую переменную можно
переопределить в окружении перед стартом.

Для ускорения NumPy-проверок есть опциональный Cython-модуль:

```sh
.venv/bin/python tools/install_dependencies.py --profile support
.venv/bin/python tools/build_support_checks.py
```

## Терминальный интерфейс

Для управления сервером в консоли или по SSH есть TUI:

```sh
./launch-tui.sh
```

На Windows — `launch-tui.cmd`. TUI читает тот же `runtime/manager.json`, что и
GUI.

1. Если сервер уже запущен из GUI или другого терминала — сначала останови его.
   В TUI открой **Сервер → Запустить**.
2. Для чистой установки укажи папку игры и папку данных во вкладке **Пути**,
   нажми **Сохранить**, затем **Сервер → Подготовить** и **Запустить**.
3. По F5 открывается журнал. Tab переключает фокус, Ctrl+Q закрывает TUI и
   останавливает запущенный из него сервер. Для фоновой работы запускай сервер
   через `start-server.sh` / `start-server.ps1`.

## Как восстановить текстуры T49 П

Если нужны оригинальные текстуры T49 П, скачай три файла (~2 МБ) из Windows-депо
Steam от 15 июня 2022 года. Сохрани список в `t49-textures.txt`:

```text
Data/3d/Tanks/USA/images/A100_T49.dx11.dds.dvpl
Data/3d/Tanks/USA/images/A100_T49_NM.dx11.dds.dvpl
Data/3d/Tanks/USA/CamouflageMasks/A100_T49_CM.dx11.pvr.dvpl
```

Запусти [DepotDownloader](https://github.com/SteamRE/DepotDownloader#parameters)
и подтверди вход в Steam:

```sh
DepotDownloader -app 444200 -depot 444202 -manifest 8449057217499595862 -qr -filelist t49-textures.txt -dir t49-depot
```

Закрой игру, открой настройки лаунчера, нажми **Восстановить текстуры T49 П**
и выбери папку `t49-depot`. Лаунчер сверит SHA-256 и поставит файлы в клиент.
После создания нового клиента импорт нужно повторить.

То же самое из терминала:

```sh
python -m solbreaker restore-t49-textures --lab /path/to/SolbreakerClient --source t49-depot
```

## Если обновление прервалось

1. Закрой игру, сервер и все окна лаунчера. Проверь, что установщик не висит
   в фоне, и посмотри `runtime/launcher-update.log` (или раздел **Журнал**).
2. Если сбой случился ещё на скачивании — просто нажми **Обновить** ещё раз.
   Если мешает оставшаяся папка `.solbreaker-update` и внутри неё нет файла
   `transaction`, переименуй или удали её и повтори проверку.
3. Если `.solbreaker-update/transaction` есть, файлы могли замениться частично.
   Не трогай старую папку: распакуй свежий релиз в новый каталог и перенеси
   `runtime/manager.json`, как в разделе [ручного обновления](../README.ru.md#обновление).
   Если клиент или данные сервера лежали внутри старой папки, оставь их там и
   проверь пути в **Параметрах**. На Linux собери библиотеки в новой папке.
