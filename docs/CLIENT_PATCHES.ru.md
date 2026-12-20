# Прокси-библиотека клиента (`d3d11.dll`)

Solbreaker не меняет `wotblitz.exe` на диске: рядом с ним кладётся
самостоятельная 32-битная Win32-библиотека `d3d11.dll`. Windows подгружает
локальную DLL автоматически, а на Linux под Proton лаунчер выставляет
`WINEDLLOVERRIDES=d3d11=n,b`. Исходная папка Blitz остаётся нетронутой.

## Поддерживаемая сборка

Solbreaker рассчитан на сборку Blitz `11.22.0.1379_7407169`. Перед подготовкой
клиента установщик сверяет размер и SHA-256 исполняемого файла:

| Файл | Размер (байт) | SHA-256 |
| --- | ---: | --- |
| Оригинальный `wotblitz.exe` | 74 615 296 | `1a33f2ac03e7bc101d8642a8cc82a1cbef31d9bf696d051e32d1d28348878eaf` |

## Что `d3d11.dll` патчит в памяти

Исходники всех хуков лежат в [`solbreaker/native/client_dll/`](../solbreaker/native/client_dll/)
и кросс-компилируются под `i686-pc-windows-msvc` скриптом
[`client_dll.py`](../solbreaker/client_dll.py):

| Модуль | Назначение |
| --- | --- |
| [`dllmain.c`](../solbreaker/native/client_dll/dllmain.c) и [`patcher.c`](../solbreaker/native/client_dll/patcher.c) | Проброс вызовов в системную `System32\d3d11.dll` и патчинг кода в памяти с проверкой оригинальных байтов |
| [`core_patches.c`](../solbreaker/native/client_dll/core_patches.c) | Локальный выбор региона, тайминг всплывающего урона, луч прицела, удержание выстрела, управление реплеем, статистика боя, изолированный профиль документов Windows, TLS `CURLOPT_SSL_VERIFYPEER` + CA bundle, захват цели ПТУР |
| [`recon_bridge.c`](../solbreaker/native/client_dll/recon_bridge.c) и [`recon_client.c`](../solbreaker/native/recon_client.c) | Серверные обновления засвета, маркеры противников, миникарта, силуэты, лампочка и подсветка брони |
| [`battle_settings_bridge.c`](../solbreaker/native/client_dll/battle_settings_bridge.c) | Отдельный экран настроек боя (`SolbreakerBotV4!`), хук навигации и обмен сохранениями |
| [`sandbox_bridge.c`](../solbreaker/native/client_dll/sandbox_bridge.c) и [`sandbox_client.c`](../solbreaker/native/sandbox_client.c) | Ввод песочницы и камера ракеты, круг сведения, FOV, сохранение управления и зума, графика в бою, HUD и предметы Sense Leakage |
| [`dx11_hook.c`](../solbreaker/native/client_dll/dx11_hook.c) и [`shader_pack.c`](../solbreaker/native/client_dll/shader_pack.c) | Опциональный DX11-шейдерпак постобработки (ACES, Bloom, SSAO, пресеты, подмена DXBC) |

## Установка и миграция с 0.4.x

[`client_setup.prepare`](../solbreaker/client_setup.py) копирует чистый
`wotblitz.exe`, ставит `d3d11.dll`, записывает параметры подключения и патчит
локальные UI-ресурсы в `client/Data/`.

Для перехода с 11.21 нажми [Обновить до 11.22](INSTALL.ru.md#переход-с-blitz-1121) в лаунчере. Он обновит EXE, ресурсы игры и прокси DLL вместе. Таблица восстановления старого EXE предназначена для ремонта в пределах одной сборки.
