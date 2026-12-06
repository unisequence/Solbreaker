# Прокси-библиотека клиента (`d3d11.dll`)

Solbreaker не меняет `wotblitz.exe` на диске: рядом с ним кладётся
самостоятельная 32-битная Win32-библиотека `d3d11.dll`. Windows подгружает
локальную DLL автоматически, а на Linux под Proton лаунчер выставляет
`WINEDLLOVERRIDES=d3d11=n,b`. Исходная папка Blitz остаётся нетронутой.

## Поддерживаемая сборка

Solbreaker рассчитан на сборку Blitz `11.21.0.1235_7376187`. Перед подготовкой
клиента установщик сверяет размер и SHA-256 исполняемого файла:

| Файл | Размер (байт) | SHA-256 |
| --- | ---: | --- |
| Оригинальный `wotblitz.exe` | 73 841 664 | `5030ee4b9f6ec7db1c06efa2b92f9dd7243574be5d8d9578c118119318bc9608` |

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

Если у тебя остался клиент от 0.4.x, где старый патчер правил `wotblitz.exe`
прямо на диске, [`client_dll.restore_stock_executable`](../solbreaker/client_dll.py)
автоматически вернёт оригинальный EXE при запуске:

1. Если в исходной папке игры ещё лежит чистый `wotblitz.exe` 11.21 — просто
   скопирует его обратно.
2. Если оригинала уже нет (например, после обновления основной игры в Steam) —
   применит встроенный обратный патч [`stock_unpatch.bin`](../solbreaker/native/client_dll/stock_unpatch.bin)
   и проверит итоговый SHA-256 по `BUILD_SHA256`.
3. Если хеш всё равно не сошёлся — лаунчер остановит запуск и попросит
   пересобрать клиент из депо 11.21.
