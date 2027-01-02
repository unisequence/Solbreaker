# Changelog

## 0.9.4

- **USSR Object 430 -> Object 430U WoT PC branch & importer upgrades** (`solbreaker/wot_pc.py`, `solbreaker/desktop_wot_pc.py`):
  - Added the 7th WoT PC vehicle branch: **Object 430 -> Object 430U** (`ussr-430u`, placed on `tree_row=9` above T-44 with 122 mm sound, stock modules, bone-bound roadwheels via `use_wheel_bones`, and split recoil mantlet via `recoil_mask_depth`).
  - Added optional package cache retention (`SOLBREAKER_KEEP_WOT_CACHE=1` + GUI checkbox), `PATH` fallback for `DepotDownloader`, `shared_content` package inclusion for Object 430, and cleared stale Steam error text in the import dialog.
- **Rust bot navigation, real-player heatmaps & Bot AI combat overhaul** (`solbreaker/native/physics_core/`, `solbreaker/native_navigation.py`, `solbreaker/bot_navigation.py`, `solbreaker/bot_heatmap.py`, `solbreaker/bot_ai.py`, `solbreaker/bot_traffic.py`, `solbreaker/assets/player_heatmaps.json.gz`):
  - Ported bot navigation primitives to Rust (`physics_core`): `12×` faster nav-grid rasterization, `22×` faster landmark Dijkstra fields, `5×` faster OBJ collision export, directed cell A* within the arena budget, and per-hull clearance grids (`light` / `medium` / `heavy`) with bend smoothing (−40% ally collisions and −21% CPU p99 in evaluation runs).
  - Bundled real-player tactical heatmaps (`player_heatmaps.json.gz`) covering 32 Blitz maps, gated by frontline band progress.
  - Hardened navigation and capture behavior (`exp/bot-polish`, `exp/bot-navmesh-v2`): crushable prop planning, dead-end pocket recovery, oncoming pullout braking, capture-progress preservation, pinned scout gun-limit targeting, and improved stall escape.
  - Upgraded bot combat behavior and body language: prebattle turret fidget and lively travel scans, cached vehicle armor/mass profiles, armor-aware turret angling (only ≥140 mm side-armored boxy turrets) and cupola gun-blocking at close range, reactive hull wiggle gated by enemy aim/reload and corridor clearance, HE/HESH switching against soft weakspot armor, track shots against moving targets, opportunistic mass/finisher ramming, close-quarters clinch (facehug / casemate sidehug), side-armored heavy bait peeks, and healthy-heavy bodyblocking for one-shot allies.
- **15v15 Arena performance & startup latency** (`solbreaker/arena.py`, `solbreaker/arena_mad_games.py`, `solbreaker/bot_roster.py`, `solbreaker/dava_scene.py`, `solbreaker/native/physics_core/src/world.rs`):
  - Refactored `_drive_steps` into direct `_drive_prepare` / `_drive_finish` paths with hoisted per-tick invariants (3× faster Python drive step), combined crew scans in `_consumables`, and staggered periodic spotting rechecks on 15v15 (`len(living) > 16`) so 30-tank battles hold `1.000×` real-time without frame drops.
  - Accelerated spotting/visibility ray queries in Rust (early stop on first exposed point and face-hit coherence), prewarmed the bot roster catalog, switched YAML loading to `CSafeLoader`, and optimized the `dava_scene` KeyedArchive parser.
- **Fixes** (`solbreaker/garage.py`, `solbreaker/native_rooms.py`, `solbreaker/progression.py`, `solbreaker/market.py`, `solbreaker/news.py`, `solbreaker/dava_scene.py`):
  - Fixed `NameError` in `GarageStore.buy_vehicle` when purchasing vehicles for credits (#41).
  - Fixed training room `Not Ready` (`cmd 403`) rejecting `numbers[0] == 0` and unlocked the `AC Wedge` (`Oth61_Pz_VM_Set`) root in starter mode.
  - Fixed Premium offer sprite blur (`Banner+50`), cleared `starter_mode` on `unlock_all`, handled `/id/signin/token/` SSO redirects in popup news links, and preserved `Archive.value()` subclass dispatch in `dava_scene`.

### Русский

- **Ветка СССР Объект 430 -> Объект 430У из WoT PC и улучшения импортёра** (`solbreaker/wot_pc.py`, `solbreaker/desktop_wot_pc.py`):
  - Добавлена 7-я ветка из WoT PC: **Объект 430 -> Объект 430У** (`ussr-430u`, расположена в строке `tree_row=9` над Т-44, звук 122 мм, стоковые модули, привязка катков к костям `use_wheel_bones` и разделение маски орудия `recoil_mask_depth`).
  - Добавлено сохранение кэша пакетов WoT PC (`SOLBREAKER_KEEP_WOT_CACHE=1` + галочка в интерфейсе), поиск `DepotDownloader` в `PATH`, подхват `shared_content` для Об. 430 и очистка старой ошибки Steam в диалоге.
- **Навигация ботов на Rust, тепловые карты игроков и переработка боевого ИИ** (`solbreaker/native/physics_core/`, `solbreaker/native_navigation.py`, `solbreaker/bot_navigation.py`, `solbreaker/bot_heatmap.py`, `solbreaker/bot_ai.py`, `solbreaker/bot_traffic.py`, `solbreaker/assets/player_heatmaps.json.gz`):
  - Ключевые алгоритмы навигации перенесены в Rust (`physics_core`): растеризация сетки быстрее в `12×`, поля ориентиров Дейкстры в `22×`, экспорт OBJ-коллизий в `5×`, направленный клеточный A* в бюджете арены и раздельные clearance-сетки под габариты ЛТ/СТ/ТТ со сглаживанием поворотов (−40% столкновений союзников и −21% CPU p99 на тестовых прогонах).
  - Встроены реальные тепловые карты позиций игроков (`player_heatmaps.json.gz`) для 32 карт Blitz с привязкой к линии фронта.
  - Устранены типовые застревания и срывы захвата (`exp/bot-polish`, `exp/bot-navmesh-v2`): прокладка маршрутов через разрушаемые объекты, выход из тупиковых карманов, торможение перед встречными объездами, сохранение прогресса захвата и стрельба зажатых ЛТ в пределах УВН.
  - Обновлена боевая часть и язык тела ботов: осмотр башней до боя и на марше, кэшированные профили брони/массы, умный отворот башни (только толстые коробки с бортом ≥140 мм) и прикрытие лючка пушкой вблизи, реактивные мансы под чужой ствол с проверкой коридора, переключение на ОФ/HESH по картону, выстрелы в каток по движущейся цели, таран по массе/добиванию, клинч (facehug / sidehug ПТ), байт на выстрел на крепких ТТ и прикрытие шотного союзника корпусом.
- **Производительность 15 на 15 и скорость запуска** (`solbreaker/arena.py`, `solbreaker/arena_mad_games.py`, `solbreaker/bot_roster.py`, `solbreaker/dava_scene.py`, `solbreaker/native/physics_core/src/world.rs`):
  - Переписан цикл `_drive_steps` (`_drive_prepare` / `_drive_finish`, 3× ускорение Python-драйва), ускорены `_consumables` и разнесён по фазам периодический пересчёт засвета в 15 на 15 (`len(living) > 16`) — бои 30 танков идут ровно в `1.000×` реального времени без просадок.
  - Ускорены лучи видимости и засвета в Rust, добавлен прогрев каталога ботов, включён YAML `CSafeLoader` и оптимизирован парсер `dava_scene`.
- **Исправления** (`solbreaker/garage.py`, `solbreaker/native_rooms.py`, `solbreaker/progression.py`, `solbreaker/market.py`, `solbreaker/news.py`, `solbreaker/dava_scene.py`):
  - Исправлен `NameError` в `GarageStore.buy_vehicle` при покупке техники за кредиты (#41).
  - Исправлено снятие готовности (`cmd 403`) в тренировочной комнате и разблокировка корня `AC Wedge` (`Oth61_Pz_VM_Set`) в стартовом режиме.
  - Исправлено размытие баннера премиум-предложений (`Banner+50`), сброс `starter_mode` при `unlock_all`, обработка SSO-редиректов `/id/signin/token/` в новостях и диспетчеризация `Archive.value()` в `dava_scene`.

## 0.9.3

- **Zero-Start progression, Daily Quests, Premium Account & Daily ×2** (`solbreaker/profile.py`, `solbreaker/progression.py`, `solbreaker/quests.py`, `solbreaker/market.py`, `solbreaker/battle_rewards.py`, `solbreaker/garage.py`, `solbreaker/base.py`):
  - Reworked **Zero-Start** mode: fresh accounts start with three Tier I starters (`T-26`, `Pz. II`, `M2 Light`), `500` gold, `50,000` credits, and `1` day of Premium Account; fixed duplicate `tutorial_bot` clones, missing starter vehicles after reset, and paid-shell sell/gun-change blocks (unused paid shells are now refunded in credits).
  - Added native **Daily & Weekly Quests (`TaskJournal`)**: 15 localized quest types with garage-class awareness and anti-repeat, Tier I–IV newbie journal with a dedicated newbie milestone chest (`33008`), automatic promotion to the standard weekly journal at Tier V+, direct 3D milestone chest opening, and clean plural targets.
  - Added **Premium Account** (+50% battle XP and credits, Shop section `1003` offers for 1/7/30 days) and **Daily ×2 first-victory bonus** per vehicle (`multipliedXPVehs` dict format fixed for 11.22).
  - Added strict `±1` tier matchmaking for Zero-Start, pure bot XP in post-battle scoreboards, and an explicit full-wipe warning directly in the Reset Account offer title and short description (RU/EN).
- **Persistent Auto-Login** (`solbreaker/login_preferences.py`, `solbreaker/base.py`):
  - Added sliding `token2` renewal, a local `solbreaker-saved-login.json` vault, and `device_data.dat.bk` fallback so clients stay signed in across restarts unless the player explicitly logs out.
- **3D Tank Workshop fixes** (`solbreaker/workshop/scene.py`, `solbreaker/workshop/custom_mesh.py`, `solbreaker/workshop/static/viewer.js`, `solbreaker/workshop/static/editor.js`):
  - Fixed imported `.glb` / `.obj` attachments disappearing in Blitz 11.22 (added missing `rb.classname = 'RenderBatch'`, `rb.sortingKey = 248`, native instance -> parent `NMaterial` hierarchy, and `baseRMMap` binding).
  - Fixed HSV tint baking on PBR `_BC` textures by patching DX10 sRGB DXGI formats (`72/75/78/99 -> UNORM`) before Pillow decode.
  - Fixed `Fit to view` and dimension readouts for pitched barrels in `V`-mode, enforced a `480 px` minimum center viewport on `1280×720` splitters, auto-cleared validation banners on valid input/export/language switch, and localized malformed `.obj` / `.glb` parse errors.
- **Combat, VFX, Results & Packs QA fixes** (`solbreaker/arena.py`, `solbreaker/battle.py`, `solbreaker/battle_events.py`, `solbreaker/uprising.py`, `solbreaker/results.py`, `solbreaker/containers.py`, `solbreaker/packs.py`, `solbreaker/client_garage.py`, `solbreaker/client_ui.py`):
  - Fixed `Voidbreaker 0x207` APS heal crashing both clients (missing `target` entity ID on `health` event).
  - Fixed invisible Blood Trail VFX in Uprising and Sense, Chain Lightning II aiming at absolute coordinates instead of relative displacement, Big Boss red aura (`129`) disappearing after respawn, and lingering fire/smoke on respawned vehicles (`health_reason=9`, `clientEffects` cleanup, fire-induced ammo-rack `ammo_bay_exploded=True`).
  - Fixed post-battle results: Efficiency tab now populates `damaged` and `interactionDetails` (`deathReason=-1` for non-kills), survivors no longer show "Destroyed by n/a", blocked damage (`potentialEnemyDamage`) and Premium / `×2` flags are emitted, `practice_slots` ghost rows are filtered out, and XP boosters no longer inflate `base_xp`.
  - Added a `0.75 s` per-`(account, kind)` `ContainerOpenGuard` so rapid `Open ×10` clicks cannot drain multiple batches before the reward modal appears.
  - Fixed `install_sandbox_bindings` / `install_ui_guards` clobbering installed pack XML patches (such as Voidbreaker `0x207` camo `5207` in `camouflages.xml.dvpl`; `SANDBOX_BINDINGS_VERSION` bumped `97 -> 98`).
  - Fixed hull fall-impact double damage debounce, custom bot roster slicing on maps with `capacity > 7`, and Tank Football room timer & system goal announcements.

### Русский

- **Прокачка «Нулёвка», ежедневные задачи, Премиум-аккаунт и ежедневный ×2** (`solbreaker/profile.py`, `solbreaker/progression.py`, `solbreaker/quests.py`, `solbreaker/market.py`, `solbreaker/battle_rewards.py`, `solbreaker/garage.py`, `solbreaker/base.py`):
  - Переработана **«Нулёвка»**: на старте выдаются 3 актуальных танка I уровня (`Т-26`, `Pz. II`, `M2 Light`), `500` золота, `50 000` кредитов и `1` день Премиум-аккаунта; убраны дубли `tutorial_bot`, поправлено отображение всех стартеров после сброса и возврат кредитов за платные снаряды при продаже танка и смене орудия.
  - Добавлены нативные **ежедневные и недельные задачи (`TaskJournal`)**: 15 локализованных типов с учётом классов в ангаре и защитой от повторов, журнал новичка на I–IV уровнях с отдельным сундуком (`33008`), автопереход к стандартному недельному журналу с V уровня и прямое 3D-открытие сундуков вех.
  - Добавлены **Премиум-аккаунт** (+50% к опыту и кредитам за бой, раздел магазина `1003` на 1/7/30 дней) и **ежедневный бонус ×2** за первую победу на танке (исправлен формат словаря `multipliedXPVehs`, ронявший клиент 11.22 при входе).
  - Введён строгий балансировщик `±1` уровень для «Нулёвки», отображение чистого опыта от ботов в результатах и явное предупреждение об удалении техники и ресурсов прямо в заголовке оффера сброса аккаунта (RU/EN).
- **Устойчивый автовход** (`solbreaker/login_preferences.py`, `solbreaker/base.py`):
  - Добавлено скользящее продление `token2`, локальное хранилище `solbreaker-saved-login.json` и резервное чтение `device_data.dat.bk`, чтобы клиент не разлогинивался сам до явного выхода.
- **Исправления 3D-мастерской** (`solbreaker/workshop/scene.py`, `solbreaker/workshop/custom_mesh.py`, `solbreaker/workshop/static/viewer.js`, `solbreaker/workshop/static/editor.js`):
  - Исправлено исчезновение импортированных `.glb` / `.obj` деталей в клиенте 11.22 (добавлены `rb.classname = 'RenderBatch'`, `rb.sortingKey = 248`, пара instance -> parent `NMaterial` и привязка `baseRMMap`).
  - Исправлено запекание HSV-тонировки на PBR-текстурах `_BC` (патч DX10 sRGB-форматов `72/75/78/99 -> UNORM` перед декодом Pillow).
  - Исправлена кнопка «Вписать модель» и габариты для поднятого ствола в режиме `V`, задана минимальная ширина центрального вьюпорта `480 px` на `1280×720`, добавлено автоскрытие ошибок валидации и русская локализация ошибок парсинга `.obj` / `.glb`.
- **Исправления боя, VFX, итогов и паков по итогам QA** (`solbreaker/arena.py`, `solbreaker/battle.py`, `solbreaker/battle_events.py`, `solbreaker/uprising.py`, `solbreaker/results.py`, `solbreaker/containers.py`, `solbreaker/packs.py`, `solbreaker/client_garage.py`, `solbreaker/client_ui.py`):
  - Исправлен краш обоих клиентов при лечении APS у `Voidbreaker 0x207`.
  - Исправлены невидимый «Кровавый след» в Возрождении и Sense, улетающая в небо «Цепная молния II» (кодирование относительного вектора), пропажа красной ауры Большого босса (`129`) на второй жизни и залипающий огонь/дым на возрождённом танке (`health_reason=9`, очистка `clientEffects`, `ammo_bay_exploded=True` при подрыве БК от пожара).
  - Исправлены итоги боя: вкладка «Эффективность» теперь показывает повреждённые/уничтоженные цели (`damaged` + `interactionDetails`), выжившие не помечаются «Уничтожен игроком н/д», передаются заблокированный урон и множители Премиума / `×2`, убраны фантомные строки `practice_slots`, бустеры опыта больше не раздувают `base_xp`.
  - Добавлена защита от повторного списания на быстрых кликах «Открыть ×10» (`ContainerOpenGuard`, окно `0.75 с`).
  - Исправлено затирание XML-патчей установленных `.sbpack` (включая скин Voidbreaker `0x207` / `5207` в `camouflages.xml.dvpl`) при обновлении биндингов клиента (`SANDBOX_BINDINGS_VERSION` `97 -> 98`).
  - Исправлен двойной урон от одного падения корпуса, срез слотов ботов на картах с `capacity > 7`, таймер комнаты и системные сообщения о голах в Танковом футболе.

## 0.9.2

- **3D Tank Workshop freedom upgrade** (`solbreaker/workshop/`):
  - Raised decorative attachments limit from `6` to `24` (and recipe JSON limit to `64 KB`), added **Duplicate** and **Mirror X** attachment actions, and added **per-axis scaling (`sx`, `sy`, `sz`)** in both the inspector and the 3D gizmo (`S` + `X/Y/Z`).
  - Added **custom `.glb` / `.obj` 3D model import** (`solbreaker/workshop/custom_mesh.py`, zero external dependencies): upload custom geometry and embedded textures directly in the browser, preview in WebGL, and bake into native Blitz 11.22 `SC2/SCG` + `DDS` inside `.sbpack`.
  - Added **real-time HSV color tinting & DDS baking** (`hue`, `sat`, `val`, quick color presets, and apply-to-all): previews live in WebGL and bakes into albedo `.dx11.dds.dvpl` without touching normal/roughness maps.
  - Overhauled the **Armament UI**: firing-system mode switcher (`Single` / `Clip` / `Burst` / `Autoreloader`), live visual magazine with per-round reload times and `▶ Test` salvo simulation, **3D barrel recoil + hull rock + muzzle flash** (via `▶ Test` or `Space`), live **pitch/traverse arc radar**, per-shell kind selector (`AP` / `APCR` / `HEAT` / `HE` / `ATGM` with auto-raised missile `maxSpeed`), per-shell `explosionRadius`, and negative gun depression (`-89°..60°`) for vertical-launch setups.
  - Added manual **Nation**, **Vehicle Class**, **Gun Sound**, and **Engine Sound** overrides (with full cross-nation component/icon/collision registration) and **draggable column splitters** with `localStorage` persistence.
- **Server performance & 1 GB VPS mode** (`solbreaker/arena_owner.py`, `solbreaker/owner_channel.py`, `solbreaker/bot_navigation.py`, `solbreaker/ballistics.py`, `solbreaker/terminal.py`, `examples/solbreaker-server.service`):
  - Added `SOLBREAKER_OWNER_IPC=inline` to run the arena owner inside the main server process, cutting RAM usage by ~66–95 MB per arena so a 1-core / 1 GB RAM VPS comfortably hosts battles.
  - Optimized bot navigation, consumables, and `BodyState` hot paths, lifted vehicle tier caps to `MAX_VEHICLE_TIER = 11`, and added unknown Account RPC hex-preview logging.
  - Modernized the **TUI launcher** (`solbreaker/terminal.py`) with the Solbreaker obsidian/lavender theme, live PID/RSS telemetry, 1 GB VPS preset, `.sbpack` Mods tab, and bug report export.
- **Replay Viewer restyle** (`solbreaker/replay_viewer.py`): refreshed the HTML replay viewer in the Solbreaker theme with a collapsible info drawer, bottom playback bar, and layout-independent hotkeys (`Space`, `1/2`, `F`, `R`, `←/→`).

### Русский

- **Крупный апгрейд 3D-мастерской танков** (`solbreaker/workshop/`):
  - Лимит декоративных деталей поднят с `6` до `24` (а лимит `.json` рецепта до `64 КБ`), добавлены кнопки **Дублировать** и **Отразить по X**, а также **раздельный масштаб по осям (`sx`, `sy`, `sz`)** в инспекторе и в 3D-гизмо (`S` + `X/Y/Z`).
  - Добавлен **импорт своих 3D-моделей `.glb` / `.obj`** (`solbreaker/workshop/custom_mesh.py`, без внешних зависимостей): модель с текстурой сразу видна в WebGL и при сборке `.sbpack` запекается в нативный `SC2/SCG` + `DDS` под Blitz 11.22.
  - Добавлена **покраска / тонировка деталей** (`hue`, `sat`, `val`, 6 быстрых пресетов и кнопка «На весь танк»): работает в реальном времени в 3D-вьюпорте и запекается в albedo `.dx11.dds.dvpl` при сборке пака.
  - Переделан раздел **Вооружение**: переключатель режимов огня (`Цикл` / `Барабан` / `Очередь` / `Дозарядка`), живая схема обоймы с временами дозарядки и кнопкой `▶ Залп`, **откат ствола + раскачка корпуса + дульная вспышка в 3D** (по `▶ Залп` или `Пробелу`), **мини-радар УВН / УГН**, выбор типа снаряда на каждый слот (`ББ / БП / КС / ОФ / ПТУР` с авто-поднятием `maxSpeed` для ПТУР), радиус осколков и отрицательное склонение (`-89°..60°`) для вертикальных пусковых установок.
  - Добавлен ручной выбор **нации**, **класса техники**, **звука орудия** и **звука двигателя**, а также **перетаскиваемые границы колонок** (с сохранением ширины в браузере и сбросом по двойному клику).
- **Оптимизация сервера и режим для VPS на 1 ГБ ОЗУ** (`solbreaker/arena_owner.py`, `solbreaker/owner_channel.py`, `solbreaker/bot_navigation.py`, `solbreaker/ballistics.py`, `solbreaker/terminal.py`, `examples/solbreaker-server.service`):
  - Добавлен режим `SOLBREAKER_OWNER_IPC=inline`, экономящий ~66–95 МБ ОЗУ на арену, чтобы сервер спокойно крутился даже на VPS с 1 ядром и 1 ГБ ОЗУ.
  - Ускорены горячие пути навигации ботов, расходников и `BodyState`, потолок уровней техники поднят до `MAX_VEHICLE_TIER = 11`, добавлено логирование неизвестных RPC-методов аккаунта.
  - Обновлён **TUI-лаунчер** (`solbreaker/terminal.py`): тема Solbreaker, живая телеметрия PID/RSS, пресет 1 ГБ VPS, вкладка модов `.sbpack` и экспорт багрепорта.
- **Обновлённый просмотрщик реплеев** (`solbreaker/replay_viewer.py`): оформление в стиле Solbreaker, сворачиваемая панель информации, нижняя полоса плеера и хоткеи, не зависящие от раскладки (`Space`, `1/2`, `F`, `R`, `←/→`).

## 0.9.1

- Added the built-in **3D Tank Workshop** (`solbreaker/workshop/`, `solbreaker/cli.py`, `solbreaker/desktop.py`, `docs/WORKSHOP.md`): assemble custom tanks from any Blitz 11.22 donor hull, chassis, turret, and gun in a local WebGL viewport with Blender-style controls (`G`/`R`/`S` + axis/plane locks + numeric input, layout-independent hotkeys), interactive turret/gun/track preview (`V` mode), DoF rendering, TD/oscillating-turret-aware randomizer, full stat & 3-shell editing with proportional mass scaling, native-angle 3D icons, and one-click `.sbpack` export/install directly from the launcher (`3D workshop`).
- Implemented working **Boosters** (`solbreaker/containers.py`, `solbreaker/profile.py`, `solbreaker/battle_rewards.py`, `solbreaker/arena_owner_settlement.py`): fixed slot sync (`syncData['boosters']`) so installing/removing boosters highlights slots with native sound, and wired XP/credit/crew/free-XP/gold booster bonuses and battle consumption into live Rust arena settlement.
- Added **bulk container opening (`×10` / `All`)** in Storage (`solbreaker/containers.py`, `solbreaker/base.py`, `solbreaker/native/client_dll/core_patches.c`).
- Fixed **Zero-Start** Tier I vehicle unlocking on fresh profiles (`solbreaker/progression.py`, `solbreaker/garage.py`, `solbreaker/entities.py`).
- Fixed scheduled news filtering (`solbreaker/news.py`), switched `server.log` to UTF-8 (`solbreaker/server.py`), added Windows NTFS ACL reset (`icacls /reset`) during update extraction (`solbreaker/updates.py`), and added a **Save bug report** button with confirmation and quick folder/@solbreaker_dev actions in the launcher (`solbreaker/desktop.py`, `solbreaker/desktop_i18n.py`).

### Русский

- Добавлена встроенная **3D-мастерская танков** (`solbreaker/workshop/`, `solbreaker/cli.py`, `solbreaker/desktop.py`, `docs/WORKSHOP.md`): сборка собственных танков из корпусов, ходовых, башен и орудий любых машин Blitz 11.22 в локальном WebGL-редакторе с управлением как в Blender (`G`/`R`/`S`, оси/плоскости, ввод цифр, поддержка русской раскладки), тестовым режимом наведения и хода (`V`), глубиной резкости, рандомайзером с учётом ПТ и качающихся башен, редактированием расширенных ТТХ, всех 3 типов снарядов и пропорциональной массы, генерацией иконок и прямой сборкой/установкой `.sbpack` по кнопке «3D-мастерская» в лаунчере.
- Заработали **бустеры** (`solbreaker/containers.py`, `solbreaker/profile.py`, `solbreaker/battle_rewards.py`, `solbreaker/arena_owner_settlement.py`): поправлена синхронизация слотов (`syncData['boosters']`), установка и снятие теперь подсвечивают слот и воспроизводят звук, а бонусы (опыт, серебро, свободный опыт, опыт экипажа, золото) и списание бустеров применяются при расчёте боя на Rust-арене.
- Добавлено **массовое открытие контейнеров (`×10` / `Все`)** в Хранилище (`solbreaker/containers.py`, `solbreaker/base.py`, `solbreaker/native/client_dll/core_patches.c`).
- Исправлена разблокировка техники I уровня в режиме **«Нулёвка»** (`solbreaker/progression.py`, `solbreaker/garage.py`, `solbreaker/entities.py`).
- Поправлена фильтрация отложенных новостей (`solbreaker/news.py`), переведён `server.log` на UTF-8 (`solbreaker/server.py`), добавлен сброс прав NTFS (`icacls /reset`) при обновлении на Windows (`solbreaker/updates.py`) и кнопка **«Собрать репорт»** в настройках лаунчера (`solbreaker/desktop.py`, `solbreaker/desktop_i18n.py`).

## 0.9.0

Final major release for classic WoT Blitz **11.22.0.1379_7407169**:

- Added the local native 11.22 **In-Game Shop & Storage** backend (`solbreaker/market.py`, `solbreaker/containers.py`, `solbreaker/black_boxes.py`, `solbreaker/daily_chests.py`, `solbreaker/mystery.py`, `solbreaker/market_art.py`, `solbreaker/native/client_dll/core_patches.c`): full storefront sections, native 3D container opening animations in Storage, charms, official drop tables, local SQLite reward persistence, and procedurally rendered clean fallback icons (optional `.sbpack` icon overrides remain separate).
- Added **Zero-Start** progression mode (`solbreaker/profile.py`, `solbreaker/progression.py`, `solbreaker/garage.py`, `solbreaker/desktop.py`): start a fresh profile with only the MS-1 in the garage and unlock vehicles, modules, and resources through battles and containers.
- Added native in-game **Welcome Popups & News Feed** (`solbreaker/news.py`, `solbreaker/connection.py`, `solbreaker/server.py`, `solbreaker/native/client_dll/core_patches.c`): serves `/news/<locale>/`, `/popup-news/<locale>/`, `/portal/<locale>/<id>` 302 redirects for external links, and `/api/news` backed by `https://solbreaker.dev/feed/news.json` with a 15-minute TTL, local disk cache (`private/news-cache.json`), and `SOLBREAKER_NEWS_URL=off` opt-out.
- Improved Steam depot downloads (`solbreaker/desktop_depot.py`, `solbreaker/desktop_i18n.py`): capped `DepotDownloader` concurrency with `-max-downloads 4` and surfaced raw error details directly in the download status label.

### Русский

Финальный крупный релиз для классического WoT Blitz **11.22.0.1379_7407169**:

- Добавили локальный нативный **Магазин 11.22 и Хранилище** (`solbreaker/market.py`, `solbreaker/containers.py`, `solbreaker/black_boxes.py`, `solbreaker/daily_chests.py`, `solbreaker/mystery.py`, `solbreaker/market_art.py`, `solbreaker/native/client_dll/core_patches.c`): витрина с разделами, нативная 3D-анимация открытия контейнеров в Хранилище, талисманы, официальные таблицы дропа, сохранение наград в локальный SQLite и чистые процедурные иконки-заглушки (опциональные `.sbpack` иконки подключаются отдельно).
- Добавили режим **«Нулёвка»** (`solbreaker/profile.py`, `solbreaker/progression.py`, `solbreaker/garage.py`, `solbreaker/desktop.py`): старт с нуля с одним МС-1 в ангаре и постепенной прокачкой техники, модулей и ресурсов в боях и из контейнеров.
- Добавили нативные **баннеры при входе и вкладку «Новости → Лента»** (`solbreaker/news.py`, `solbreaker/connection.py`, `solbreaker/server.py`, `solbreaker/native/client_dll/core_patches.c`): эндпоинты `/news/<locale>/`, `/popup-news/<locale>/`, `/portal/<locale>/<id>` (редирект внешних ссылок в браузер) и `/api/news` с подтягиванием ленты с `https://solbreaker.dev/feed/news.json`, кэшем на диске (`private/news-cache.json`) и рубильником `SOLBREAKER_NEWS_URL=off`.
- Улучшили загрузчик Steam-депо (`solbreaker/desktop_depot.py`, `solbreaker/desktop_i18n.py`): ограничили `DepotDownloader` до 4 потоков (`-max-downloads 4`) и вывели реальный текст ошибки прямо в строку статуса.

## 0.8.0

Stable release for WoT Blitz **11.22.0.1379_7407169** (includes all `0.8.0-alpha.1` through `0.8.0-beta.2` work: 11.22 port, Gravitizing, classic 7.8 maps, Hangar switcher, Voidbreaker, fixed-wing jets, Unicum Bot AI, autonomous aircraft bots, TR bot picker overhaul, FPS unlock and `.sbpack` ID collision checks), plus the following fixes and tools:

- Fixed 30–70 second battle loading stalls introduced in `0.8.0-beta.2` (`solbreaker/native/client_dll/fps_unlock.c`, `d3d11.dll`): moved QPC frame pacing out of `IDXGISwapChain::Present` onto the main loop (`Win32Platform::Run`) so the DX11 render thread stays free for map texture/mesh uploads, and kept non-battle screens paced at 60 FPS while full unlocked FPS (`120..360`, `MAX`) runs in battle (load times dropped from ~66 s / ~29 s back to ~6 s).
- Fixed raw `Local/BattleSettings/Unicum` and `Local/SbSetupUseTeam` localization keys showing up after installing or replaying `.sbpack` mods over an older localization backup (`solbreaker/packs.py`, `solbreaker/client_battle_settings.py`, bumped `BATTLE_SETTINGS_UI_VERSION` to `87`).
- Fixed `TypeError` in `solbreaker/bot_ai.py` when bots targeted airborne aircraft `aim_point` coordinates (#37), and added bot reaction to flanking and unspotted incoming fire.
- Fixed `T49_Rocket` Error 4 when using Enhanced Charge (`solbreaker/loadout_effects.py`, #38) by scaling `missile.max_speed` cleanly.
- Added an **Env vars** dialog in the desktop launcher sidebar (`solbreaker/desktop.py`, `solbreaker/management.py`) with quick toggles (`SOLBREAKER_NO_DX11_HOOK`, `SOLBREAKER_DX11_SHADERS`, `SOLBREAKER_DEVELOPER_MODE`) and free-form `KEY=VALUE` lines passed to server and client launches.
- Expanded the launcher bug-report `.zip` archive (`solbreaker/desktop.py`, `solbreaker/base.py`, `solbreaker/arena_owner_service.py`): added `logs/solbreaker-dx11.log`, installed `.sbpack` list (`mods.json`), CPU/RAM/disk/env diagnostics in `diagnostics.txt` (with secret redaction), and `battle_load_timing` measurements in `server.log`.
- Improved Steam QR / hangar depot download feedback (`solbreaker/desktop_hangars.py`, `solbreaker/desktop_depot.py`, `solbreaker/hangar_depot.py`).

### Русский

Стабильный релиз для WoT Blitz **11.22.0.1379_7407169** (включает все изменения с `0.8.0-alpha.1` по `0.8.0-beta.2`: порт на 11.22, Гравитайзинг, классические карты 7.8, выбор ангаров, Voidbreaker, реактивную авиацию, ИИ ботов `Unicum`, автономных ботов-пилотов, новый пикер ботов в ТК, анлок FPS и проверку коллизий ID в `.sbpack`), плюс исправления и диагностика:

- Исправили долгую загрузку боёв (30–70 секунд), появившуюся в `0.8.0-beta.2` (`solbreaker/native/client_dll/fps_unlock.c`, `d3d11.dll`): перенесли QPC-pacer из `IDXGISwapChain::Present` в главный поток `Win32Platform::Run`, чтобы не блокировать поток рендера DX11 во время заливки текстур и мешей карты, и оставили экраны вне боя на 60 FPS при полном анлоке (`120..360`, `MAX`) в бою (время загрузки упало с ~66 с / ~29 с до ~6 с).
- Исправили отображение сырых ключей `Local/BattleSettings/Unicum` и `Local/SbSetupUseTeam` после установки или перенаката `.sbpack` модов поверх старого бэкапа локализации (`solbreaker/packs.py`, `solbreaker/client_battle_settings.py`, `BATTLE_SETTINGS_UI_VERSION = 87`).
- Исправили `TypeError` в `solbreaker/bot_ai.py` при прицеливании ботов по воздушной технике (#37) и добавили реакцию ботов на огонь с фланга и из инвиза.
- Исправили ошибку Error 4 на `T49_Rocket` с «Усиленным зарядом» (`solbreaker/loadout_effects.py`, #38).
- Добавили кнопку **«Переменные»** в сайдбаре лаунчера (`solbreaker/desktop.py`, `solbreaker/management.py`) с быстрыми тумблерами (`SOLBREAKER_NO_DX11_HOOK`, `SOLBREAKER_DX11_SHADERS`, `SOLBREAKER_DEVELOPER_MODE`) и свободными строками `КЛЮЧ=ЗНАЧЕНИЕ` для запуска сервера и клиента.
- Расширили архив баг-репорта (`.zip`) в лаунчере (`solbreaker/desktop.py`, `solbreaker/base.py`, `solbreaker/arena_owner_service.py`): добавили `logs/solbreaker-dx11.log`, список установленных `.sbpack` модов (`mods.json`), сводку по CPU/RAM/диску/переменным в `diagnostics.txt` (с очисткой секретов) и событие `battle_load_timing` с точным временем загрузки боя в `server.log`.
- Доработали сообщения и UX при скачивании ангаров через Steam QR (`solbreaker/desktop_hangars.py`, `solbreaker/desktop_depot.py`, `solbreaker/hangar_depot.py`).

## 0.8.0-beta.2

- Overhauled Bot AI (`solbreaker/bot_ai.py`, `solbreaker/bot_heatmap.py`, `solbreaker/bot_navigation.py`, `solbreaker/bot_orders.py`, `solbreaker/bot_roster.py`, `solbreaker/arena.py`) and added the `unicum` difficulty tier (now the default): deterministic archetypes (`brawler`, `cautious`, `flanker`, `support`), danger heatmaps, `ArmorModel` weakspot probing, enemy reload tracking and punishment, crossfire positioning, 180-degree 5-ray local lane scanning, team push roles (`vanguard`/`backline`), hull-down crest play, automatic partial drum reloads (`C`), mid/late-game tempo escalation for ~5-minute battles, Blitz-style class caps (max 2 TD / 2 LT in 7v7, 3/3 in 15v15), gun depression/elevation slope awareness with fast crest repositioning, and smoother tank body language (turret pre-aim/scanning, hull angling and under-fire wiggling, blind shots, steering hysteresis).
- Added autonomous bot aircraft pilots for fixed-wing jets (`A-10A`) and helicopters (`Ka-50`) in `solbreaker/arena.py` and `solbreaker/bot_ai.py`: airborne target selection with velocity lead, strafing runs, forward terrain lookahead pull-up, flare-evasion breaks, and lethal high-speed fuselage/terrain crash damage.
- Improved the training-room bot tank picker (`solbreaker/client_battle_setup.py`, `solbreaker/client_practice_picker.py`, `solbreaker/native/sandbox_client.c`, `d3d11.dll`, `solbreaker/packs.py`, `solbreaker/wot_pc/required.py`, `solbreaker/wot_pc_import.py`): automatic `solbreaker-targets.bin` refresh on `.sbpack` install/uninstall and WoT PC branch import, tier X-to-I sorting, one-click Tier X filter order, default top modules, an **Assign to whole team** (`UseTeam`) button, and a fix for `StopIteration` in `solbreaker/bot_roster.py` when launching a custom bot lineup from spectator mode.
- Added configurable FPS unlock (`fps_unlock.c`, `dx11_hook.c`, `dllmain.c`, `solbreaker/client_dll.py`, `solbreaker/desktop.py`) in `d3d11.dll` and the desktop launcher.
- Added `.sbpack` XML `<id>` / `<ids>` collision detection in `solbreaker/packs.py` so conflicting mod packs are rejected before patching the client.
- Fixed 3-vertex casemate pivot turret rejection in `solbreaker/collision_scene.py` (`Oth69_Souleater`, `Oth74_Argonaut`, `R217_Object_Kust`, `Ch34_WZ-131G_FT_BP`), fixed `UnboundLocalError` on `emergency_drive` in `solbreaker/arena.py` (#36), and stopped clip/autoreloader bots from wasting adrenaline.

### Русский

- Переработали ИИ ботов (`solbreaker/bot_ai.py`, `solbreaker/bot_heatmap.py`, `solbreaker/bot_navigation.py`, `solbreaker/bot_orders.py`, `solbreaker/bot_roster.py`, `solbreaker/arena.py`) и добавили сложность `unicum` (теперь по умолчанию): архетипы поведения (`brawler`, `cautious`, `flanker`, `support`), карты опасности, пробитие слабых зон через `ArmorModel`, отслеживание и наказание вражеского КД, перекрёстный огонь, 180-градусное сканирование проездов, командные роли продавливания (`vanguard`/`backline`), игру от рельефа, сброс неполного барабана на `C`, разгон темпа боя к ~5 минутам, лимиты классов по-блицовски (макс. 2 ПТ / 2 ЛТ в 7×7, 3/3 в 15×15), учёт упора в УВН на склонах с быстрым съездом и более живой язык тела (осмотр башней, ромб и мансы под огнём, блайнды, сглаженное руление).
- Добавили автономных ботов-пилотов для реактивных самолётов (`A-10A`) и вертолётов (`Ka-50`) в `solbreaker/arena.py` и `solbreaker/bot_ai.py`: выбор воздушных и наземных целей в полёте с упреждением, боевые заходы на цель, упреждение рельефа для ухода от гор, отворот с отстрелом ЛТЦ и фатальный урон при жёстком крушении о землю/скалы.
- Доработали пикер танков для ботов в ТК (`solbreaker/client_battle_setup.py`, `solbreaker/client_practice_picker.py`, `solbreaker/native/sandbox_client.c`, `d3d11.dll`, `solbreaker/packs.py`, `solbreaker/wot_pc/required.py`, `solbreaker/wot_pc_import.py`): автообновление `solbreaker-targets.bin` после установки/удаления `.sbpack` и импорта веток WoT PC, сортировка с X уровня вниз, выбор X уровня в один клик, автовыбор топовых модулей, кнопка **«Всей команде»** (`UseTeam`) и фикс `StopIteration` в `solbreaker/bot_roster.py` при запуске ручного состава ботов из наблюдателей.
- Добавили разблокировку FPS (`fps_unlock.c`, `dx11_hook.c`, `dllmain.c`, `solbreaker/client_dll.py`, `solbreaker/desktop.py`) в `d3d11.dll` и настройках лаунчера.
- Добавили проверку коллизий числовых XML `<id>` / `<ids>` в `solbreaker/packs.py` — конфликтующие мод-паки теперь блокируются до патчинга клиента.
- Исправили отбраковку 3-вершинных опорных башен на ПТ-САУ в `solbreaker/collision_scene.py` (`Oth69_Souleater`, `Oth74_Argonaut`, `R217_Object_Kust`, `Ch34_WZ-131G_FT_BP`), починили `UnboundLocalError` в `emergency_drive` (`solbreaker/arena.py`, #36) и запретили барабанным ботам тратить адреналин.

## 0.8.0-beta.1

- Added fixed-wing jet support (`<flightSpec>jet</flightSpec>`) in `solbreaker/flight.py`, `solbreaker/arena.py`, `solbreaker/airframe.py`, `solbreaker/battle_events.py`, and `d3d11.dll` (`flight_hud.c`, `wheel_steer.c`, `sandbox_client.c`): mouse-aim flight instructor, catapult takeoff and landing, expanded airspace bounds beyond the tank border (`airspace_entities`), Fire-and-Forget AGM-65D seeker locking with a DX11 TV seeker overlay, compact autocannon HUD + rotary fire cadence for `_30mm_GAU_8A`, and 30-axis control surface / landing gear / wing-tail detachment replication (`TFS1JET1`).
- Added live Rapier collider reshaping (`reshape_jet`) and localized wing/tail damage filtering in `solbreaker/airframe.py` and `solbreaker/native/physics_core`, plus per-wing store tracking on detachment and repair.
- Fixed 50+ ms server tick stalls during jet dives and building impacts in `solbreaker/native/physics_core/src/step.rs` by disabling swept-TriMesh CCD on jets at 240 Hz substeps while keeping CCD active for fast tanks, fixed compound collider contact offsets (`subshape_pos1/2`), and added a 512x512 `RoadMask` in `terrain.rs` to skip static raycasts over open terrain.
- Fixed `AttributeError: 'DepotLogPanel' object has no attribute 'append_line'` in `solbreaker/desktop_classic_maps.py` that blocked classic Blitz `7.8` map downloads when clicking the download button.
- Fixed the `H` HUD toggle in `d3d11.dll` (`sandbox_client.c`) so `HUDReplayLayer` and `HUDReplay` also hide in markers-only and clean-frame replay modes.
- Added Wwise audio curves for jet engines (`a10_engine_bank`) and launch-gated weapon attenuation (`a10_weapon_bank`) in `solbreaker/wot_pc/wwise_patcher.py`.

### Русский

- Добавили поддержку реактивной авиации (`<flightSpec>jet</flightSpec>`) в `solbreaker/flight.py`, `solbreaker/arena.py`, `solbreaker/airframe.py`, `solbreaker/battle_events.py` и `d3d11.dll`: полётный инструктор по мыши, руление на шасси, взлёт и посадку, расширенное воздушное пространство за красной линией карты (`airspace_entities`), ПТУР «выстрелил и забыл» с DX11 ТВ-прицелом, компактный счётчик и скорострельную очередь для `_30mm_GAU_8A`, а также репликацию 30-осевой механизации, подвески шасси и отрыва крыльев/килей (`TFS1JET1`).
- Добавили живую перестройку Rapier-коллайдера (`reshape_jet`) и фильтрацию попаданий при отрыве крыльев и килей (`solbreaker/airframe.py`, `physics_core`), с учётом подвесов на оторванной консоли.
- Устранили просадки тика сервера (до 50+ мс) при пролётах и ударах самолёта о здания в `physics_core/src/step.rs` (отключение swept-CCD только для `jet` на 240 Гц с сохранением CCD для быстрых танков), исправили смещение точек контакта составных коллайдеров (`subshape_pos1/2`) и добавили `RoadMask` (512×512) в `terrain.rs` для ускорения подвески на открытой местности.
- Исправили `AttributeError: 'DepotLogPanel' object has no attribute 'append_line'` в `solbreaker/desktop_classic_maps.py`, из-за которого кнопка скачивания классических карт `7.8` не запускала загрузку.
- Исправили скрытие строки реплея (`HUDReplayLayer` / `HUDReplay`) при переключении HUD клавишей `H` в `d3d11.dll` (`sandbox_client.c`) в режимах «только маркеры» и «чистый кадр».
- Добавили кривые Wwise для реактивных двигателей (`a10_engine_bank`) и подавления перекрытия звука пушки при пуске ракет (`a10_weapon_bank`) в `solbreaker/wot_pc/wwise_patcher.py`.

## 0.8.0-alpha.4

- Fixed `KeyError: '#id'` in `solbreaker/wot_pc/sc2_patcher.py` (`break_track_visuals`) that broke installation of tracked WoT PC branches (Object 705A, Soviet double-barrels, Swedish TDs, Czech LTs) on `0.8.0-alpha.3` (#35).
- Fixed Windows stalls and hidden error details when downloading classic Blitz `7.8` maps (#35): stopped redirecting Windows profile/AppData paths into a fresh temp directory on every `DepotDownloader` launch, added a live collapsible `DepotLogPanel` to `ClassicMapsProgress`, and surfaced the actual `DepotDownloader` error line on failure.
- Eliminated the `48 ms / 16 ms` motion-packet delivery sawtooth in both `ArenaOwnerTransport.start_ticker` and `BaseEndpoint.tick` by keeping tick phase enabled for all arenas and gently centering wakeups at `0.5 * interval` inside `Arena.step()`'s accumulator window.
- Added a 3-mode HUD toggle on `H` in `d3d11.dll` (`sandbox_client.c`) for battles and replays: full HUD → 3D vehicle markers only (hiding crosshair, equipment and panels) → completely clean frame (hiding all UI, replay bar and DX11 overlays).
- Improved `Duplicate shell catalog CD` diagnostics in `solbreaker/catalog.py` to report the nation and both conflicting shell tags.

### Русский

- Исправили `KeyError: '#id'` в `solbreaker/wot_pc/sc2_patcher.py` (`break_track_visuals`), из-за которого в `0.8.0-alpha.3` не устанавливались гусеничные ветки WoT PC (Объект 705А, советские двустволки, шведские ПТ, чешские ЛТ) (#35).
- Исправили зависание на Windows и скрытые ошибки при загрузке классических карт Blitz `7.8` (#35): убрали подмену профильных переменных `AppData`/`USERPROFILE` на временную папку при каждом запуске `DepotDownloader.exe`, добавили раскрываемый лог (`DepotLogPanel`) в диалог загрузки карт и вывод фактической строки ошибки.
- Устранили пилу `48 мс / 16 мс` в интервалах отправки пакетов движения в `ArenaOwnerTransport.start_ticker` и `BaseEndpoint.tick` — удержание фазы тикера включено для всех арен, а фаза пробуждения мягко центрируется в середине окна `0.5 * interval` аккумулятора `Arena.step()`.
- Добавили циклическое переключение 3 режимов интерфейса по клавише `H` в `d3d11.dll` (`sandbox_client.c`) для боёв и реплеев: полный HUD → только 3D-маркеры над танками (без прицела и панелей) → полностью чистый кадр без интерфейса, панели реплея и DX11-оверлеев.
- Улучшили диагностику `Duplicate shell catalog CD` в `solbreaker/catalog.py` — теперь ошибка сразу указывает нацию и оба конфликтующих тега снарядов.

## 0.8.0-alpha.3

- Added private hangar switching and on-demand download of historical Blitz hangar scenes from Steam depots, with a dedicated Hangar picker in the desktop launcher.
- Added a dedicated launcher prompt and download action for classic Blitz `7.8` maps (#33).
- Fixed Linux auto-updater failures on `v0.8.0-alpha.2` builds (#32).
- Fixed mid-battle disconnect / arena quarantine crash on `11.22` (`Unsupported movement avatar message 0xa8` in `solbreaker/motion.py`) when dense 7v7/15v15 motion updates split across packets (#34).
- Added `.sbpack` compatibility versioning (`schema: 2`, `compatibility.solbreaker` / `compatibility.blitz`) so older clients reject incompatible packs cleanly, added automatic `gun_effects.yaml.dvpl` mirroring on pack install, and fixed garage sync resilience after removing an installed vehicle pack.
- Added Voidbreaker (`VB-01` / `0x207`) mechanics: Tandem Salvo double-shot (`+0.3 s` burst with slot `32` full-HP activation bypass in `d3d11.dll`), active protection (Base and Bit-Flip reflect APS), and a universal DX11 APS HUD (`TFS1APSH`) with RU/EN localization.

### Русский

- Добавили переключение ангаров и загрузку исторических сцен Блица по требованию из Steam-депо, с отдельным выбором ангара в лаунчере.
- Добавили в лаунчере предложение и отдельную кнопку для докачки классических карт Blitz `7.8` (#33).
- Исправили сбой автообновления на Linux в сборках `v0.8.0-alpha.2` (#32).
- Исправили обрыв соединения во время боя на `11.22` (`Unsupported movement avatar message 0xa8` в `solbreaker/motion.py`), возникавший при разбиении плотных пакетов движения в боях 7×7 и 15×15 (#34).
- Добавили версионирование совместимости для мод-паков `.sbpack` (`schema: 2`, поля `compatibility.solbreaker` и `compatibility.blitz`), авто-зеркалирование `gun_effects.yaml.dvpl` при установке паков и защиту синхронизации ангара после удаления мод-пака.
- Добавили механики Voidbreaker (`VB-01` / `0x207`): Тандемный залп (дуплет с задержкой `0.3 с` и обходом запрета активации слота `32` на полном ХП в `d3d11.dll`), активную защиту КАЗ (обычный и Bit-Flip с отражением урона) и универсальный DX11-индикатор КАЗ (`TFS1APSH`) с RU/EN локализацией.

## 0.8.0-alpha.2

- Added native **Gravitizing** (`arenaBonusType = 42`) combining Uprising respawns, elixir, perks and abilities with low-gravity flight, calibrated from live 11.22 replays (`3.53 m/s²` gravity, `6.2784 m/s²` shell gravity, recoil and hit impulse scaled by caliber, shell velocity and vehicle mass). Fixed the Vortex indicator on respawned players.
- Added classic Blitz `7.8` maps — **Lost Temple** (`10_asia_as`, id `17`), **Ordeal** (`15_ordeal_ord`, id `22`) and **Mirage** (`20_lake_lk`, id `24`) — with `SFV2` v30 scene support and clean-room Steam depot download from the `7.8` manifest (`1186116999894887093`).
- Redesigned the in-game battle rules picker into a categorized card grid (`All modes`, `Standard`, `Fun modes`) using native Blitz mode descriptions.
- Fixed Windows simulation tick stalls and `dropped_seconds` on Python 3.12 (#31) by measuring local step budgets with `time.perf_counter()`, guaranteeing at least one fixed step per tick and enabling `timeBeginPeriod(1)` on Windows for server and arena-owner processes.
- Fixed Steam QR depot downloads in the launcher: redraw refreshed QR codes on `The QR code has changed:`, report region-locked / missing-license accounts (`is not available from this account`) clearly and auto-expand the log panel on failure.
- Bundled Linux `.so` libraries in `linux-x86_64.zip`, added automatic native rebuild fallback on Linux in `tools/setup_state.py`, stopped showing Windows Defender hints on non-Windows hosts, and shortened the sidebar version badge so prerelease tags no longer clip (#30).

### Русский

- Добавили нативный режим **«Гравитайзинг»** (`arenaBonusType = 42`): три жизни, эликсир, перки и способности «Возрождения» в условиях низкой гравитации. Откалибровали физику по живым реплеям 11.22 (гравитация `3.53 м/с²`, баллистика `6.2784 м/с²`, отдача и импульс попадания с учётом калибра, скорости снаряда и массы). Исправили значок «Вихря» после возрождения.
- Добавили классические карты из Blitz `7.8` — **«Затерянный храм»** (`10_asia_as`, id `17`), **«Испытание»** (`15_ordeal_ord`, id `22`) и **«Мираж»** (`20_lake_lk`, id `24`) — с поддержкой сцен `SFV2` v30 и докачкой через Steam-манифест `7.8` (`1186116999894887093`).
- Обновили внутриигровой пикер правил боя: сетка карточек с вкладками «Все режимы», «Обычные» и «Фан-режимы» и родными описаниями режимов Блица.
- Исправили просадки симуляции и рост `dropped_seconds` на Windows / Python 3.12 (#31): замер локального бюджета шага переведён на `time.perf_counter()`, гарантирован минимум один шаг за тик, на Windows включён `timeBeginPeriod(1)` для сервера и процесса арены.
- Исправили загрузку через Steam QR в лаунчере: перерисовка при обновлении QR (`The QR code has changed:`), понятная подсказка при регион-локе / отсутствии лицензии (`is not available from this account`) и авто-раскрытие лога при ошибке.
- Включили Linux `.so` в архив `linux-x86_64.zip`, добавили автосборку нативных библиотек на Linux при отсутствии в `tools/setup_state.py`, убрали упоминание Защитника Windows на не-Windows и сократили кнопку версии в сайдбаре, чтобы тег пререлиза не обрезался (#30).

## 0.8.0-alpha.1

- Updated the server, client DLL and resources to Blitz `11.22.0.1379_7407169`. Added Cz30_TBT, Oth99_Relic, GB144_Cutter and A201_Jezevec.
- Existing garages keep engine research, loaded shells and saved ammunition layouts. Upgrades restore complete WoT PC imports and resolve shell ID conflicts on French wheeled tanks and Object 705A.
- The launcher upgrades a prepared 11.21 client or managed depot using Steam QR or local 11.22 files. It reuses matching data, verifies the full build, reapplies patches and reinstalls saved mods. An interrupted upgrade can be resumed from the same installation.
- Included the 0.7.4 fixes for missing item strings, movable Titan armor and disk cleanup. Battle results now show the selected game mode and a localized tie reason.
- In Sense Leakage, time stop uses frozen armor when selecting targets and respects its own cooldown. Bots wait for conflicting equipment effects to expire.
- Added archive extraction limits, checks for redirected paths, rollback on mod installation failures and bounds checks for incoming game messages. The Windows pre-release installer selects the matching alpha package.

### Русский

- Перенесли сервер, DLL и ресурсы на Blitz `11.22.0.1379_7407169`. Добавили Cz30_TBT, Oth99_Relic, GB144_Cutter и A201_Jezevec.
- При обновлении ангара сохраняются исследованные и установленные двигатели, загруженные снаряды и раскладки боекомплекта. Лаунчер восстанавливает полностью импортированные машины WoT PC. Устранили конфликты номеров снарядов у французских колёсных танков и «Объекта 705А».
- Лаунчер обновляет подготовленный клиент или управляемое депо 11.21 через Steam QR или из локальной сборки 11.22. Он использует совпадающие данные, проверяет сборку целиком, заново применяет патчи и устанавливает сохранённые моды. После прерывания можно повторить обновление в той же папке.
- Перенесли из 0.7.4 исправления локализации предметов, подвижной брони «Титанов» и очистки диска. В результатах боя отображаются выбранный режим и перевод причины ничьей.
- В «Утечке смысла» выбор цели учитывает положение бронеплит на момент остановки времени. Сама способность соблюдает время перезарядки. Боты дожидаются окончания несовместимых эффектов.
- Ограничили объём распаковки архивов, добавили проверку путей, откат при ошибках установки модов и проверку размеров входящих игровых сообщений. Установщик предварительной версии для Windows выбирает соответствующий архив альфы.

## 0.7.4

- Fixed missing RU/EN localization strings for consumables, provisions and fun-mode abilities (including `#artefacts:tungstentip/*`, `provisions/headOfCheese/*`, `#artefacts:railgunCharger/descr` and 26 other missing keys), added `solbreaker/item_strings.py`, automatic string repair on launch after mod backup restore, and an audit tool (`tools/audit_item_strings.py`).
- Fixed client crash when entering battle with Tier VII Titan H-Nd and other movable-armor Titan vehicles: stopped sending `_sync_movable_armor` on parked zero-HP practice slots before `createEntity`, routed `GameArenaFactory` through `load_battle_vehicle`, preserved fixed collision parts (tracks, gun, hull/turret) alongside moving armor plates in `ArmorModel`, and skipped the degenerate 5 cm turret pivot triangle on Titan JPanther II in `CollisionScene`.
- Added safe disk housekeeping (`solbreaker/housekeeping.py`, `solbreaker/staging.py`) and RAII install scratch cleanup in `Solbreaker.exe` (`InstallScratch` in `solbreaker/native/launcher/src/main.rs`) to remove stale temporary staging directories, deferred locked-file depot remnants, old update payloads and excess logs without touching profiles, mods or manual Steam installs.

### Русский

- Исправлены пропавшие строки локализации (RU/EN) для расходников, амуниции и способностей режимов — включая `#artefacts:tungstentip/*`, `provisions/headOfCheese/*`, `#artefacts:railgunCharger/descr` и ещё 26 пропущенных ключей; добавлен полный аудит (`tools/audit_item_strings.py`) и автоисправление пропусков из старых резервных копий при запуске.
- Исправлен вылет клиента при входе в бой на Titan H-Nd (VII уровень) и других «Титанах» с подвижной бронёй: убрана отправка смены брони по зарезервированным слотам до `createEntity`, `GameArenaFactory` переведён на `load_battle_vehicle`, в `ArmorModel` сохраняются неподвижные части коллизии (гусеницы, орудие, корпус/башня) вместе с подвижными плитами, а в `CollisionScene` отфильтрован вырожденный 5-см треугольник башни Titan JPanther II.
- Добавлена безопасная очистка лишних временных файлов (`solbreaker/housekeeping.py`, `solbreaker/staging.py`) и автоудаление временной папки установки в `Solbreaker.exe` (`InstallScratch`): убираются зависшие остатки загрузки депо, временные архивы импорта, старые апдейты и лишние логи без удаления профилей, модов и ручных установок Steam.

## 0.7.3

- Fixed camouflage display resetting in the hangar after relogin on large garages (#29): `account_profile_parts` now keeps `settings` (`SINGLE_CAMO_MODE`) alongside `camos` and `serialized` in the bootstrap packet and defers `shells` first so large garages do not spill `camos` into `Account40` deltas.
- Fixed missing camouflages and attachments on the post-battle results screen (#29) by populating `VehiclePublicResults` fields `106` (`camouflage`) and `116` (`customization`) in `solbreaker/results.py`.
- Automatically stop the running local server after installing or removing `.sbpack` mods or WoT PC vehicle packs in the desktop launcher, and read setup state manifests strictly as UTF-8.
- Added SPAAG radar HUD (`TFS1RADR` telemetry and DX11 CRT scope) and proximity-fuse SAM airburst support for radar-equipped vehicles, plus RU/EN DX11 HUD localization read live from `DAVA::LocalizationSystem`.
- Added helicopter ground taxiing, takeoff/landing (`Space`/`DESCEND`), engine toggle on `I` with smooth rotor spool-down/up (`TFS1ROTR` visible to all players/observers) and Wwise RTPC engine sound fade-out.
- Fixed WoT PC / mod tank icon generation (`icons.py`) to ignore zero-area pivot triangles and write native 11.21 `.packed.webp` sprite metadata.

### Русский

- Исправлен сброс отображения камуфляжа в ангаре при перезаходе на больших гаражах (#29): в первый bootstrap-пакет теперь всегда попадают `settings` (`SINGLE_CAMO_MODE`), `camos` и `serialized`, а `shells` уходит в дельты, чтобы камуфляжи не выпадали из первого пакета.
- Исправлено отсутствие камуфляжей и обвесов на экране завершения боя (#29) — в `VehiclePublicResults` добавлены поля `106` (`camouflage`) и `116` (`customization`).
- Лаунчер теперь сам останавливает запущенный локальный сервер после установки или удаления `.sbpack`-модов и пака танков WoT PC; чтение манифестов в `setup_state.py` переведено на UTF-8.
- Добавлены радар ЗСУ (`TFS1RADR` + зелёный CRT-экран в DX11 HUD), радиовзрыватель для ЗУР и автоматическое переключение языка DX11 HUD (RU/EN) по текущей локали клиента.
- Для вертолётов добавлены руление по земле, взлёт/посадка, глушение двигателя на `I` с плавной остановкой винтов (видимой и другим игрокам через `TFS1ROTR`) и затуханием звука двигателя через Wwise RTPC.
- Исправлен рендер иконок модовой техники (`icons.py`): фильтрация вырожденных треугольников и запись нативных метаданных `.packed.webp` 11.21.

## 0.7.1

- Fixed fresh client preparation failing with `Unknown private registration resource: UI/Screens3/PreLogin/Entry.yaml.dvpl` by moving the Steam/Facebook login-button hiding into `client_ui.py` (which already owns `Entry.yaml.dvpl`) and bumping `SANDBOX_BINDINGS_VERSION` to `62`.
- Added determinate progress bars and live percentage/MiB counters to depot staging (`stage-depot`), shared resource linking (`report_link`), and client resource copying in the setup wizard.
- Updated the GitHub Actions release publisher (`.github/workflows/release.yml`) to prepend bilingual (RU/EN) direct `Solbreaker.exe` download links and SmartScreen instructions to release notes automatically.

## 0.7.0

- Added a standalone Windows bootstrapper (`Solbreaker.exe`, Rust/Win32 dark UI)
  with install folder selection, SHA-256 verification, OneDrive-aware desktop
  shortcut creation and automatic handling of in-place updates (exit code 42).
- Redesigned the desktop launcher with a clean sidebar (`Play`, `Mods`, `Replays`,
  `Multiplayer`, `Settings`, `Logs`), full-width Hero home banner, full-window
  first-run onboarding screen and a dedicated **Solbreaker Features** controls
  dialog (`Numpad` / `Laptop` presets backed by `sandbox_bindings.py`).
- Made the ~22 GB World of Tanks PC vehicle pack optional with an explicit
  incompatibility warning for servers/replays using those vehicles; base Blitz
  11.21 now launches without downloading WoT PC.
- Automated classic T49 P texture download (~4 MB in the same Steam session) and
  application during client setup, defaulted depot downloads to the client drive
  so NTFS hardlinks keep total disk usage around ~23 GB, and enabled Sandbox
  mode by default on new profiles.
- Added `.sbpack` content pack support (`solbreaker/packs.py`, CLI and **Mods**
  GUI) with pre-install archive validation, backups and snapshot rollback, plus
  offline `.zip` launcher updates.
- Unlocked 538 hidden `notInShop` camouflages (`575 → 1,113`, #26).
- Fixed AE Phase I battle entry error 4 (split multi-track merge), Waffen F1.0
  150 mm gun swap (#25), stat presets outside Proving Ground (#27) with a
  visible `SaveHint` on the preset panel, Tank Football vehicle restrictions,
  autoloader intra-clip reload display, and WoT PC LOD1/LOD2 wheels and broken
  tracks (`SFV2` v48).
- Upgraded replay `C` HUD toggle in `d3d11.dll` (`sandbox_client.c`) to a
  3-state cycle: full HUD → markers/nicknames only → clean screen.
- Fixed Windows setup crashes on non-Latin paths (`--options-file` UTF-8) and
  non-EU `regions_publish.yaml.dvpl` (`initial_regions` fallback), plus bug
  report `log_tail` `TypeError` and `launcher-client.log` path resolution.

### Русский

- Добавлен отдельный Windows-установщик `Solbreaker.exe` (Rust/Win32 в тёмной
  теме) с выбором папки установки, проверкой SHA-256, созданием ярлыка на
  Рабочем столе (включая OneDrive) и поддержкой встроенного обновления (код 42).
- Переработан дизайн лаунчера: чистое боковое меню (`Играть`, `Моды`, `Реплеи`,
  `С друзьями`, `Настройки`, `Журнал`), полноширинный Hero-экран, полноэкранный
  онбординг при первом запуске и окно **Возможности Solbreaker** с переключением
  раскладки (`Numpad` / `Ноутбук`) из единого источника `sandbox_bindings.py`.
- Пак танков World of Tanks (~22 ГБ) стал опциональным с предупреждением о
  несовместимости на серверах/реплеях, где они включены: базовый Blitz 11.21
  запускается без их загрузки.
- Автоматизирована докачка (~4 МБ в той же сессии Steam) и установка
  классических текстур T49 П; депот по умолчанию качается на один диск с
  клиентом для работы хардлинков (~23 ГБ вместо 45 ГБ); песочница включена по
  умолчанию на новых профилях.
- Добавлена система `.sbpack` паков (CLI и раздел **Моды**) с предварительной
  проверкой архива, бэкапом и откатом при ошибке, а также офлайн-обновление
  лаунчера из `.zip`.
- Открыты 538 скрытых `notInShop` камуфляжей (`575 → 1113`, #26).
- Исправлены: ошибка 4 при входе в бой на AE Phase I, смена 150-мм орудия на
  Waffen F1.0 (#25), пресеты характеристик вне Полигона (#27) и подсказка
  «Сохранить» на панели пресетов, допуск всех танков в «Танковый футбол»,
  индикация внутрибарабанного КД, а также пропадание катков/гусениц на дальности
  и ломание гусениц у моделей WoT PC.
- В `d3d11.dll` (`sandbox_client.c`) клавиша `C` в реплеях теперь переключает
  3 режима: полный HUD → только маркеры/ники → чистый экран.
- Исправлены падения установки на Windows из-за кириллицы в путях и отсутствия
  ключа `Europe` в `regions_publish.yaml.dvpl`, а также `TypeError` при сборе
  баг-репорта и путь поиска `launcher-client.log`.

## 0.6.3

- Unlocked non-XP event-season modules for all 16 Hybrid/Other nation seasonal tanks
  (`prx_season_1`..`prx_season_6`) and zero-cost alternate guns without `<unlocks>`
  (`War Duck`, `MS-1`), including automatic reconciliation for existing profiles.
- Eliminated the 1–2 s hangar freeze on camo, attachment, ammo, consumable, provision,
  equipment, and module changes by replacing full-garage snapshots with single-vehicle
  sparse `AccountData` deltas (shrinking module swaps from 31 packets / 27 KB to 1
  packet / 214 bytes).
- Allowed single-season camouflages (such as Sand Drift / Wild Dunes) to be equipped
  across all map slots and in "one camo for all maps" mode, on both server and client
  catalog (`client_garage.py`, `SANDBOX_BINDINGS_VERSION = 60`).
- Fixed `Oth10_WarDuck` battle join error 4 by supporting the `torpedo` projectile
  tracer and wired all three swappable guns into its hangar upgrade tree.
- Fixed the client crash when clicking the player avatar in Profile by patching
  `AvatarsScreen.yaml.dvpl` (`selectedTabEmpty`) and disabling the inactive avatar
  trigger in `PlayerInfo.yaml.dvpl`.
- Fixed the Czech autocannon magazine HUD (`sandbox_client.c` + `battle.py`) so the
  custom bar is visible from the first frame of the pre-battle countdown.

### Русский

- Открыты модули с сезонной валютой (`prx_season_1`..`prx_season_6`) у всех 16 сезонных
  танков Сборной нации и бесплатные сменные пушки без `<unlocks>` (`War Duck`, `MS-1`),
  включая автоматическую довыдачу для уже существующих аккаунтов.
- Устранён фриз на 1–2 с при любом действии в ангаре (камо, обвес, амуниция, снаряжение,
  оборудование, модули): сервер переведён с полной пересылки гаража на точечные дельты
  по одному танку (смена модуля сократилась с 31 пакета / 27 КБ до 1 пакета / 214 байт).
- Разрешена установка односезонных камуфляжей (включая «Песчаный бархан») на любые
  типы карт и в режиме «один камо для всех карт» на сервере и в клиентском каталоге.
- Исправлена ошибка 4 при входе в бой на `War Duck` (добавлена поддержка трассера
  `torpedo`) и открыты все 3 сменные пушки в дереве улучшений с изменением внешки и ТТХ.
- Исправлен краш клиента при клике на аватарку в профиле (`AvatarsScreen.yaml.dvpl` и
  `PlayerInfo.yaml.dvpl`).
- Доработана чешская полоска магазина (`sandbox_client.c`), чтобы она отображалась сразу
  с первого кадра отсчёта до начала боя.

## 0.6.2

- Fixed the "one camo for all maps" toggle (`cmd 11351`, vehicle settings bit `0x40`)
  and shared seasonal camouflage synchronization across hangar reloads.
- Unlocked all 55 tank attachments (slot 3) in the garage and propagated equipped
  `custom_set` attachments into battle, respawns, and reconnects.
- Patched missing localization keys for 33 legendary skins and `set_flashlights` so raw
  `#vehicle_customization:...` paths no longer appear, and unlocked rank-gated camos
  (`anim_rank_03/04/05`) when ranks are inactive.
- Fixed Big Boss client freezes/crashes on Boss respawn by deferring `BOSS_AURA_MODIFIER`
  by 0.5 s until the revived particle tree is ready, and fixed reconnect lockups caused by
  premature `RESET_ENTITIES` and infinite `ReconnectLease` renewal.
- Fixed tank-to-tank sticking and runaway yaw spin when turning in close contact with
  another hull (`unified_physics.py`, `physics_core` `step.rs` / `world.rs`).
- Hid the garage "Buy Slot" button that crashed on the disabled shop and removed the
  5-vehicle local garage cap.
- Restricted the custom magazine counter HUD to Czech autocannon light tanks and preloaded
  it during the pre-battle countdown so the stock drum does not flash.
- Added a `certifi` SSL fallback for the launcher updater and refreshed Steam QR rendering
  when tokens rotate.

### Русский

- Починен тумблер «один камо для всех карт» (`cmd 11351`, бит `0x40`) и синхронизация
  сезонных слотов камуфляжа после перезахода.
- Открыты 55 обвесов (слот 3) в ангаре с отображением в бою (`custom_set`), после
  возрождения и при переподключении.
- Исправлены отсутствующие названия у 33 легендарных скинов и «Проблескового маячка»,
  разблокирована установка скинов за ранги (`anim_rank_03/04/05`).
- Исправлены зависание и краш клиента при возрождении Босса в «Большом боссе» (аура
  отложена на 0,5 с) и вечное «Подключение...» при переподключении в бой.
- Исправлены прилипание к ботам и резкая раскрутка при повороте в упор (`unified_physics.py`,
  `physics_core`).
- Скрыта кнопка «Купить слот» в ангаре, вызывавшая краш, и снят лимит в 5 слотов.
- Кастомная полоска магазина оставлена только для чешских ЛТ с автопушками и подгружается
  сразу на отсчёте до начала боя.
- Добавлен SSL fallback через `certifi` в апдейтере лаунчера и обновление QR-кода Steam
  при смене токена.

## 0.6.1

- Fixed World of Tanks Steam depot downloads for non-CIS accounts (EU, NA, ASIA,
  Turkey, etc.) by letting DepotDownloader select the account's regional depot
  for app `1407200` and matching any `<region>/res/packages` folder instead of
  hardcoding depot `1407580` (`ru/res/packages`).

### Русский

- Исправлена загрузка пакетов World of Tanks через Steam для аккаунтов других
  регионов (Турция, ЕС, США, Азия и др.): убрана жёсткая привязка к депо
  `1407580` (`ru/res/packages`), теперь DepotDownloader сам выбирает доступный
  аккаунту региональный депо `1407200` и принимает любую папку `res/packages`.

## 0.6.0

- Imported the Czechoslovak light tank branch (Škoda T 17, Vz. 64 Blesk, LPT-67 Šelma,
  Vz. 71 Tesák, and Vz. 68 Squall) with held-fire autocannons, barrel heat buildup,
  overheat lockout, a heat-arc HUD indicator, and `fast_guns` Wwise audio.
- Tuned Czech LT health pools (Šelma 1600 HP, Tesák 1700 HP) and per-shell module
  damage so autocannon bursts do not trigger instant ammo-rack detonations.
- Wired native Blitz 11.21 ammo-rack detonation handling: `showAmmoBayExplosion`,
  floating `AmmoBangIcon` damage marker, kill-feed ammo-rack icon, and detached turret
  physics for turreted vehicles.
- Added tournament observer mode with live tank attachment on battle start, team-panel
  switching, free camera (`C`), and full spotting/reload updates for both teams.
- Improved bot patrol/combat navigation, filtered small maps out of random 15v15
  selection, disabled intrusive battle hints, and allowed asymmetric 30-tank rooms to
  start.
- Redesigned the desktop launcher with a compact navigation rail, server toggle,
  expanded diagnostics and replay viewer, styled dropdown/spinbox controls, a WoT
  package cache cleanup button, and offline ZIP update installation with confirmation
  prompts.
- Fixed Steam QR sign-in for World of Tanks depot downloads, atomic launcher update
  staging, safe cleanup of launcher-owned temporary Blitz depots, and Battle Settings
  return navigation after saving (`localReturnLevels = 1`).
- Batched each native Rapier3D physics tick into a single Rayon pool dispatch,
  cutting 15v15 p99 tick times by 21–29%.

### Русский

- Добавлена ветка чехословацких ЛТ (Škoda T 17, Vz. 64 Blesk, LPT-67 Šelma, Vz. 71
  Tesák и Vz. 68 Squall) со стрельбой очередями по удержанию ЛКМ, перегревом ствола,
  дугой перегрева в HUD и звуками `fast_guns` в Wwise.
- Настроены прочность (Šelma — 1600 ХП, Tesák — 1700 ХП) и урон по модулям у снарядов
  чешских ЛТ, чтобы очереди автопушек не подрывали БК мгновенно.
- Подключены штатные механизмы подрыва боеукладки Blitz 11.21: эффект взрыва
  `showAmmoBayExplosion`, иконка `AmmoBangIcon` у урона, плашка БК в логе убийств
  и отлёт башни для башенных машин.
- Добавлен режим турнирного наблюдателя с мгновенной привязкой камеры к живому танку,
  переключением по ушам команд, свободной камерой (`C`) и полным засветом/КД обеих команд.
- Доработаны навигация и бой ботов, из рандомайзера 15×15 убраны маленькие карты,
  отключены навязчивые боевые подсказки, разрешён старт несимметричных комнат до 30 танков.
- Обновлён интерфейс лаунчера: компактная боковая панель, управление сервером,
  расширенные логи и реплеи, переработанные выпадающие списки, кнопка очистки кеша
  пакетов WoT, а также установка обновлений из локального ZIP-архива с подтверждением.
- Исправлены вход по QR в Steam для загрузки файлов WoT, атомарное применение
  обновлений лаунчера, очистка временных депо Blitz и возврат из экрана настроек боя
  после сохранения.
- Каждый тик нативной физики Rapier3D теперь выполняется за один dispatch пула Rayon,
  что снизило p99-время тика 15×15 на 21–29%.

## 0.6.0-rc.6

- Fixed a hang on “Synchronizing data” on slower servers. The server loads the
  vehicle catalog at startup and keeps processing UDP while it checks the
  player's garage for outdated ammunition and equipment.

## 0.6.0-rc.5

- The launcher now requires all 18 World of Tanks vehicles before Play. Install
  them from Steam or select `ru/res/packages` from an existing World of Tanks installation.
  Clients with all vehicles installed can launch immediately.
- Steam downloads use the current public depot manifest and validate cached
  chunks. The importer accepts changing package part numbers.

## 0.6.0-rc.4

- Added an importer for 18 World of Tanks vehicles from four branches: French EBRs,
  British wheeled mediums, Object 705A, and Soviet double-barrel heavies. The
  importer can fetch the required Steam packages into a separate cache. The
  release archives contain no World of Tanks game resources.
- Fixed holding X to fire a double-barrel salvo in standard battles.
- Bundled DepotDownloader 3.4.0 with both dedicated server archives. The TUI
  disables client preparation when a server-only depot is selected.
- Renamed the Linux launcher ZIP to `Solbreaker-*-linux-x86_64.zip`. The
  `*-source.zip` asset remains available for earlier launchers.
- Fixed the description overlapping other text in the training-room header.

## 0.6.0-rc.3

- Added terminal QR depot download (`DepotDownloader -qr` with a server-only `-filelist` downloading ~1 GB instead of ~20.8 GB) via `python -m solbreaker download-depot` and the new **Скачать сборку (QR)** button in `launch-tui`.

## 0.6.0-rc.2

- Fixed first-time client preparation failing with `No such file or directory: .../TankMarkers.yaml.dvpl` by restoring the stock 11.21 marker paths (`Minimap.yaml.dvpl` and `VehicleUIObjectMarker.yaml.dvpl`) in `solbreaker/client_recon.py`.
- Kept camo unlocks in the account bootstrap packet and capped close-contact grounded yaw spin in `solbreaker_physics_core`.

## 0.6.0-rc.1

- Replaced the split Bullet/PyBullet physics backend with a single 6DOF Rapier3D
  (`rapier3d-f64`) simulation in `solbreaker_physics_core`, eliminating
  ground/airborne handoff transitions, cutting per-arena worker RAM by ~2.3x
  (~260 MB vs ~617 MB in 56-player benchmarks), and speeding up map collision
  setup by ~7x.
- Removed `pybullet` from runtime dependencies, Windows release bundles,
  `requirements/lock.json`, and `licenses/`. Building from source on Windows no
  longer requires MSVC Build Tools for PyBullet.
- Tuned 6DOF track lateral grip, suspension damping, hill climbing with real
  slope inertia on >38° cliffs, overturned hull friction, drivable roofs/bridges,
  and Gravity Force / Thruster air attitude control.
- Added orientation-aware anti-tunneling terrain protection and expanded
  automatic unstuck recovery to trigger when a tank wedges inside static map
  geometry (such as houses or rocks) for more than 2.5 s.
- Fixed Battle Settings UI in `d3d11.dll` (`BotModeTabs` vs `RoomModeTabs`
  centering and `localReturnLevels = 2` so closing settings no longer triggers
  the Exit Game dialog) and reduced Sense Leakage Thruster jump scale from 3.0
  to 2.25.
- Fixed large-garage account bootstrap (>64 KB with 758 vehicles and full camo
  unlocks) so all serialized vehicles arrive in the first sync chunk and the
  client restores the last selected hangar tank instead of resetting to A-20.
- Unified and updated documentation (`README.md`, `README.ru.md`, `docs/`) and
  added Russian translations for `CLIENT_PATCHES.ru.md` and
  `NATIVE_PHYSICS.ru.md`.

### Русский

- Старый раздельный бэкенд Bullet/PyBullet заменён на единый 6DOF-движок
  Rapier3D (`rapier3d-f64`) в `solbreaker_physics_core`: исчезли переходы между
  наземной и воздушной физикой, расход RAM на арену упал примерно в 2,3 раза
  (~260 МБ против ~617 МБ в бенчмарке на 56 игроков), а загрузка коллизий карт
  ускорилась в ~7 раз.
- Зависимость `pybullet` полностью удалена из кода, `requirements/lock.json`,
  лицензий и Windows-архивов. Для сборки из исходников на Windows больше не
  нужны MSVC Build Tools.
- Доработаны боковой зацеп гусениц, демпфирование подвески, заезд в горки с
  реальной инерцией на уклонах >38°, трение перевёрнутого корпуса о землю,
  езда по крышам и мостам, а также управление корпусом в воздухе в «Гравитации»
  и при прыжках на ускорителе.
- Добавлена защита от провалов под рельеф с учётом ориентации корпуса и
  автовытаскивание при застревании внутри статики (дома, камни) дольше 2,5 с.
- Исправлен экран настроек боя в `d3d11.dll` (убрана пустая вкладка в боях с
  ботами и лишний возврат, открывавший окно выхода из игры), ослаблен прыжок
  ускорителя в Sense Leakage (`3.0 → 2.25`).
- Исправлена загрузка полного ангара на 758 танков со всеми камуфляжами: все
  машины теперь помещаются в первый пакет синхронизации, и ангар запоминает
  выбранный танк вместо сброса на `A-20`.
- Обновлена и выровнена документация (`README.md`, `README.ru.md`, `docs/`),
  добавлены русские версии `CLIENT_PATCHES.ru.md` и `NATIVE_PHYSICS.ru.md`.

## 0.5.5

- Removed the legacy on-disk executable patcher (`client_sandbox.py`,
  `client_sandbox_history.py`, `.S` adapters, and old upgrade chains). Clients
  now always run from unmodified stock `wotblitz.exe` 11.21 plus `d3d11.dll`.
  Existing 0.4.x patched labs automatically revert their executable in-place via
  `stock_unpatch.bin` (with SHA-256 verification), or can fetch only stock
  `wotblitz.exe` (~74 MB) via `restore-stock-exe` using DepotDownloader QR.
- Made the DX11 post-processing shader pack (ACES, Bloom, SSAO) opt-in and
  disabled by default (`SOLBREAKER_DX11_SHADERS=1` / checkbox in launcher
  Settings), keeping critical `d3d11.dll` hooks isolated from DX11/DXGI.
- Upgraded the sandbox control wire protocol to v2 (`TFS-SBX2\0`) with disjoint
  held-state bits and `u8` command opcodes, eliminating the `ITEM_TRIGGER` /
  `TARGET_AI` collision.
- Added battle chat slash commands (`/help`, `/god`, `/heal`, `/tank`, `/ai`,
  `/border`, `/timestop`, `/stats`) for sandbox/editor sessions and hashed
  secret codes with RU/EN layout normalization.
- Added a **Laptop (no Numpad)** sandbox keybinding preset in launcher Settings
  and moved game addresses in `sandbox_client.c` into `client_dll/symbols.h`.
- Removed the legacy `SOLBREAKER_NATIVE_PHYSICS=0` flag and dead `drive_workers`
  plumbing, consolidated all `SOLBREAKER_*` flags into `runtime_config.py`, and
  migrated Sense Leakage from an `Arena` mixin into `ModeRules`.
- Added `tools/smoke_client_dll.py` to the Windows release workflow before tag
  publication.

### Русский

- Удалён старый дисковый патчер `wotblitz.exe` (`client_sandbox.py`,
  `client_sandbox_history.py`, `.S`-адаптеры и цепочки апгрейда). Клиент всегда
  работает от стокового `wotblitz.exe` 11.21 + `d3d11.dll`. Старые 0.4.x-лабы
  автоматически откатывают `wotblitz.exe` на месте по таблице
  `stock_unpatch.bin` (со сверкой SHA-256); при несовпадении доступна докачка
  одного `wotblitz.exe` (~74 МБ) через `restore-stock-exe` по QR в Steam.
- DX11-шейдеры (ACES, Bloom, SSAO) выключены по умолчанию и включаются галкой в
  настройках лаунчера (`SOLBREAKER_DX11_SHADERS=1`), чтобы критичный прокси не
  трогал DX11/DXGI без запроса.
- Протокол управления песочницы переведён на v2 (`TFS-SBX2\0`): удерживаемые
  флаги и разовые опкоды разделены, устранена коллизия `ITEM_TRIGGER` и
  `TARGET_AI`.
- Добавлены чат-команды в бою (`/help`, `/god`, `/heal`, `/tank`, `/ai`,
  `/border`, `/timestop`, `/stats`) для песочницы и владельцев комнат, а также
  секретные коды по хэшу с поддержкой русской и английской раскладок.
- В настройках лаунчера добавлен выбор раскладки песочницы **«Ноутбук (без
  Numpad)»**, голые адреса из `sandbox_client.c` вынесены в `symbols.h`.
- Убраны `SOLBREAKER_NATIVE_PHYSICS=0` и мёртвый `drive_workers`, все флаги
  `SOLBREAKER_*` переведены на `runtime_config.py`, Sense Leakage вынесен из
  миксина `Arena` в `ModeRules`.
- В релизный Windows-воркфлоу добавлена smoke-проверка `d3d11.dll` до публикации
  тега.

## 0.5.4

- Fixed a client crash (`0xC0000005`) when opening **Battle Settings** from the
  Bot Battle / Proving Ground mode picker under `d3d11.dll`: `bs_settings_get`
  in `battle_settings_bridge.c` called `0x00D55DC0` as `__cdecl(void)` instead
  of `__thiscall(form_ctrl)` and used the legacy `SolbreakerBotV2!` query
  string instead of `SolbreakerBotV4!`.

### Русский

- Исправлен вылет клиента (`0xC0000005`) при открытии **«Настройки боя»** из
  выбора режима (Бой с ботами / Полигон) под `d3d11.dll`: в
  `battle_settings_bridge.c` функция `bs_settings_get` вызывала `0x00D55DC0`
  как `__cdecl(void)` вместо `__thiscall(form_ctrl)` и отправляла старый запрос
  `SolbreakerBotV2!` вместо `SolbreakerBotV4!`.

## 0.5.3

- Fixed a `FailedToCreateSwapchain` / `0xC0000005` crash on native Windows
  DirectX 11 when the client creates a second `ID3D11Device` or recreates the
  swapchain after startup (`d3d11.dll` now releases old device states/shaders on
  device re-attach, clears tracked backbuffer references and unbinds render
  targets before `CreateSwapChain`/`ResizeBuffers`, logs failure `HRESULT`s, and
  supports `SOLBREAKER_NO_DX11_HOOK=1` as a fallback switch).
- Smoothed ground <-> airborne vehicle transitions in `collision_dynamics.py`:
  landing handoff now projects Bullet's actual `angular_velocity` into the hull
  frame with clamping instead of using finite-difference pose deltas,
  `_dynamic_can_handoff` decays `settled_steps` on single-tick contact noise and
  damps small upward micro-bounces, and `_queue_dynamic` carries grounded
  pitch/roll/yaw rates into takeoff.

### Русский

- Исправлен вылет `FailedToCreateSwapchain` / `0xC0000005` на нативной Windows
  под DirectX 11 при повторном `D3D11CreateDevice` или пересоздании swapchain
  после запуска (`d3d11.dll` теперь освобождает старые стейты/шейдеры при смене
  девайса, сбрасывает ссылки на backbuffer и отвязывает RT перед
  `CreateSwapChain`/`ResizeBuffers`, пишет `HRESULT` при ошибке и поддерживает
  флаг `SOLBREAKER_NO_DX11_HOOK=1`).
- Сглажены переходы земля <-> воздух (трамплины и посадка) в
  `collision_dynamics.py`: при посадке угловые скорости подвески берутся из
  проекции реальной `angular_velocity` Bullet с ограничением вместо конечной
  разности, добавлен гистерезис `settled_steps` с гашением микроотскоков, а при
  взлёте пробрасываются текущие угловые скорости корпуса.

## 0.5.2

- Fixed `Proving ground requires the pinned SC2 map resources` on copied
  (`resource_policy=copy`) clients when the original Steam installation of
  World of Tanks Blitz has auto-updated to 11.22+. Client resource refresh now
  checks `Data/version.txt.dvpl` before reading from the external game folder
  and falls back to the lab's own pinned 11.21.0 copy for maps, weather
  variants, and idempotent UI/card upgrades.

### Русский

- Исправлена ошибка `Proving ground requires the pinned SC2 map resources` на
  скопированных клиентах (`resource_policy=copy`), если оригинальная папка
  World of Tanks Blitz в Steam успела обновиться до 11.22+. Перед чтением
  внешней папки игры теперь проверяется `Data/version.txt.dvpl`, а при
  несовпадении версии обновление карт, погоды и карточек режимов берёт
  ресурсы из собственной копии 11.21.0 внутри лабы.

## 0.5.1

- Fixed a client crash when opening or creating a training room under the
  `d3d11.dll` proxy (`room_parameter` still called a removed `.mkray` address
  instead of `bs_set_int`).
- Fixed the **Sense Leakage** mode card and updated resources missing on
  clients upgraded from 0.4.x (including Windows copied labs where
  `refresh_client_resources` was skipped): `install_sandbox_bindings` now
  re-patches `GameTypeScreen.yaml.dvpl` and the hangar UI files
  (`SANDBOX_BINDINGS_VERSION = 56`).
- Automatically install and update the bundled `d3d11.dll` on client launch so
  existing 0.4.x labs migrate to the runtime proxy and stock `wotblitz.exe`
  without manual steps.

### Русский

- Исправлен вылет клиента при открытии или создании тренировочной комнаты под
  прокси `d3d11.dll` (`room_parameter` всё ещё обращался к старому адресу
  удалённой секции `.mkray` вместо `bs_set_int`).
- Исправлено отсутствие карточки режима **«Утечка смысла»** и новых ресурсов на
  клиентах, обновлённых с 0.4.x (включая скопированные Windows-лабы, где раньше
  пропускался `refresh_client_resources`): миграция теперь перепатчивает
  `GameTypeScreen.yaml.dvpl` и файлы ангара (`SANDBOX_BINDINGS_VERSION = 56`).
- Добавлена автоматическая установка и обновление встроенного `d3d11.dll` при
  запуске клиента, чтобы старые лабы 0.4.x сами переходили на прокси и стоковый
  `wotblitz.exe`.

## 0.5.0

- Added the **Sense Leakage** free-for-all mode with random ability draws on
  respawn (41 abilities across Mad Games, Uprising, Big Boss, Gravity Force
  and level-5 Time Stop), custom melee items (Clapper, Fish with a finisher
  cutscene, Banhammer, Plunger, Banana, Megaphone, Swapper), a 37-map rotation
  with in-arena lobby voting, and training room support with sandbox controls.
- Replaced on-disk patching of `wotblitz.exe` with a Win32 `d3d11.dll` proxy
  that applies runtime hooks in memory on an unmodified game executable,
  migrating existing 0.4.x labs automatically. Also includes a DX11 shader pack
  (ACES Filmic, Bloom, Depth SSAO, cutscene framing and shader overrides).
- Added procedural internal module and crew hitboxes for tanks missing
  hand-authored geometry, and routed module, crew and fire state changes
  through non-silent native damage reasons so the stock commander voice lines
  play on hits, repairs and fires.
- Replaced Time Stop audio with mechanical clock ticking (played only for the
  activator), fixed melee items blocking main-gun fire during Time Stop, and
  updated God Mode to block all damage sources, crits, fires and track breaks.
- Added a 1.5 s activation delay and edge-speed scaling to Graviton traps,
  increased steering grip to reduce light/medium tank drift, prevented sideways
  landing flips, and softened the Himmelsdorf railway dock bevels.
- Fixed fire and Reflector FX leaking across respawns and widened slot-8
  targeted ability reticle assist.

### Русский

- Добавлен режим **«Утечка смысла»** (каждый сам за себя): случайные наборы
  способностей при возрождении (41 способность из Mad Games, «Возрождения»,
  «Большого босса», «Гравитации» и Time Stop 5-го уровня), кастомные предметы
  ближнего боя (Хлопушка, Рыба с добиванием, Банхаммер, Вантуз, Банан,
  Мегафон, Сваппер), ротация из 37 карт с голосованием в лобби, а также запуск
  в тренировочных комнатах с разделом песочницы.
- Патчинг `wotblitz.exe` на диске заменён на Win32-прокси `d3d11.dll`: все
  хуки ставятся в памяти поверх стокового исполняемого файла, старые лабы
  0.4.x мигрируют автоматически. Туда же встроен DX11-шейдерпак (ACES Filmic,
  Bloom, Depth SSAO, кинорамка добиваний и оверрайды шейдеров).
- Добавлена процедурная генерация внутренних модулей и экипажа для танков без
  ручной геометрии, а события повреждения модулей, контузии и пожара переведены
  на не-тихие родные коды клиента — командир снова озвучивает криты, починку и
  пожары.
- Обновлён звук Time Stop (механические часы с замедлением тиков, слышны только
  инициатору), исправлена стрельба из орудия в Time Stop при экипированном
  предмете ближнего боя, а годмод теперь блокирует любой урон, криты, пожары и
  сбитие гусениц.
- Ловушке гравитона добавлена задержка активации 1.5 с и плавное затягивание,
  усилено сцепление при поворотах для ЛТ/СТ, убраны перевороты при боковом
  приземлении и сглажены скосы железнодорожных платформ на Химмельсдорфе.
- Исправлены перенос пожара и визуала «Отражателя» через респавн и доводка
  прицельных способностей в 8-м слоте.

## 0.4.2

- Big Boss adds the Quartermaster. Its orange aura refills one round of each
  equipped shell type per pulse and speeds up reloads for the Quartermaster
  and nearby allies by up to 35%. The Regenerator's aura damages enemies
  at half its healing rate.
- The team lineup editor can configure every tank slot in a 30-tank battle.
- Fixed control settings being reset on server restart and module research
  with combat XP on affected tanks, including the ISU-152.
- Fixed an arena startup failure in the benchmark and added a 15×15 option
  for bots and network players on full-size maps.
- Reduced repeated wall contact probes in 30-tank battles and adjusted
  the arena worker budget for bursts of player input.

### Русский

- В «Большом боссе» появилась роль «Снабженец». С каждым импульсом оранжевая
  аура возвращает по одному снаряду каждого снаряжённого типа и ускоряет
  перезарядку себе и союзникам в радиусе действия. На максимальном уровне
  бонус составляет 35%.
  Аура регенератора наносит противникам половину от объёма её лечения.
- Редактор состава команд позволяет настроить все места в бою на 30 танков.
- Исправлены сброс управления при перезапуске сервера и исследование модулей
  за боевой опыт на ряде танков, включая ИСУ-152.
- Исправлен сбой при запуске арены в бенчмарке. На полноразмерных картах
  доступен формат 15×15 с ботами и сетевыми игроками.
- В боях на 30 танков сократили повторные проверки контактов у стен
  и скорректировали бюджет тика при массовой отправке команд.

## 0.4.1

- In Bot Battle, **Battle Settings** opens directly from the mode selector.
  Saving returns to the hangar. The form shares the map picker, tank presets,
  team lineup, and battle rules with training rooms.
- The **30 tanks** format supports uneven teams in Bot Battle and in training
  rooms on full-size maps. In Bot Battle, the count buttons move a bot from
  one team to the other. Added wider spawn formations for large teams.
- Big Boss now defaults to 20 minutes. The battle time setting can still
  override the limit. In the 30-tank format each team can have up to three bosses.
- When Free Battle is enabled on the server, players can place auxiliary
  targets outside the Proving Ground.
- Added a server selector to the launcher's home page and fixed launching
  on Linux when the Python virtual environment is a symbolic link.

### Русский

- В «Бою с ботами» настройки открываются прямо из выбора режима. После
  сохранения игра возвращает в ангар. Выбор карты, пресеты, состав команд
  и правила боя общие с тренировочными комнатами.
- Формат «30 танков» поддерживает неравные команды в боях с ботами и
  тренировочных комнатах на полноразмерных картах. В бою с ботами кнопки
  количества переносят бота между командами. Стартовые позиции больших
  команд расставлены шире.
- В «Большом боссе» по умолчанию 20 минут. Время можно изменить в настройках
  боя. В формате на 30 танков в каждой команде может быть до трёх боссов.
- При включённом «Свободном бое» вспомогательные мишени можно ставить
  и за пределами испытательного полигона.
- На главном экране лаунчера появился список серверов. Исправлен запуск
  на Linux, когда виртуальное окружение Python подключено через симлинк.

## 0.4.0

- Each arena runs on one Bullet world. The Rust track controller uses the
  same terrain and contacts as airborne tanks. Improved traction, landings
  and recovery after rollovers.
- Fixed spotting in Big Boss and feedback for blind hits. Trees and bushes
  contribute to concealment. Aim time and dispersion match the server.
- Water starts a ten-second drowning countdown when it covers the hull.
  An on-screen warning shows the time remaining before automatic recovery.
- Control settings persist across restarts. Spend Free XP to research and
  install a gun and its required turret together.
- Fixed discovery on Linux adapters named `radminvpn0` and similar.

- Training rooms on Rudniki can use teams of up to 15 in Encounter mode.
  The room owner selects 15×15 in the room settings. The battle HUD was
  checked at 1920×1080. At 1280×800, the right roster can overlap the shell panel.
- Other players now see the new tank after a training-room vehicle swap.

### Русский

- На каждой арене танки используют общий мир Bullet. Обновлены сцепление,
  приземление и автоматический переворот.
- Исправлены засвет в «Большом боссе» и обратная связь при попадании по
  незасвеченному танку. Кусты и деревья дают маскировку. Параметры сведения
  и разброса синхронизированы с сервером.
- Когда вода покрывает корпус, начинается десятисекундный отсчёт утопления.
  Перед автоматическим переворотом появляется предупреждение.
- Настройки управления сохраняются после перезапуска. Пушку и необходимую
  башню можно исследовать и установить вместе за свободный опыт.
- Исправлен поиск серверов через интерфейсы вроде `radminvpn0` на Linux.
- Во встречном бою на «Рудниках» владелец комнаты может выбрать 15×15.
  Боевой HUD проверен на 1920×1080. На 1280×800 правый список может
  перекрывать панель снарядов.
- После смены танка в тренировочном бою остальные игроки видят новую машину.

## 0.3.2

- On Windows, a fully copied Solbreaker client can start and provide resources
  for the local server after the original Steam installation is updated or
  removed. The supported Blitz build is still 11.21.0.1235_7376187.
- Removed Qt build intermediates that could cause Windows updates to fail
  while extracting files in longer installation paths. See issue #17.

## 0.3.1

- Fix benchmark startup when the server state is accessed through an alternate
  installation path, including short Windows temporary-directory paths.

## 0.3.0 — Chat Update

- Search for players by nickname, manage friend requests, and use private,
  general, training room, or battle chat. Battle chat includes six voiced
  quick commands and a ground marker on E.
- The launcher supports stable and preview updates. Server benchmarks can be
  configured and stopped from the launcher and produce offline HTML and JSON
  reports. Players can submit a summary to the
  [community table](https://unisequence.github.io/Solbreaker/#community).
- Interrupted battle result writes are retried after restart. LAN and VPN
  hosts should allow the chat TCP port (20018 by default).

## 0.3.0-rc.2

- The launcher can switch between stable and preview updates.
- Open **Server benchmark** from the launcher sidebar to choose maps, scenarios,
  and load. The journal shows time remaining and CPU and memory use. You can
  stop a run from the journal.
- Completed runs produce an offline HTML report and a JSON file. The launcher
  opens the HTML report in the browser.
- Use **Submit result** after a run to share a summary in the
  [community benchmark table](https://unisequence.github.io/Solbreaker/#community).
  Submissions require confirmation and no player account. The table can filter
  by version and workload and sort by column.

## 0.3.0-rc.1 — Chat Update

- Find players by nickname and send private messages. The General channel is
  available in the hangar, and each training room has its own chat.
- Send, accept, or decline friend requests in the client. The friends-only
  private message setting persists across sign-ins.
- Battle chat supports team and all-player messages, six voiced quick
  commands, and a ground marker on E.
- Fixed Cyrillic input in chat under Proton/X11.
- Battle results are retried after an interrupted database write, including
  after a server restart.
- LAN and VPN hosts need the chat TCP port open. It defaults to 20018
  (BaseApp port + 1).

## 0.2.1

- Fixed server error 8 when entering battle with the T110E5. The armor loader
  skips faces without an assigned material. [Issue #15](https://github.com/unisequence/Solbreaker/issues/15)
- The server log now includes the original error when an arena worker fails to start.

## 0.2.0 — Core Overdrive

- The server groups input commands between processes by default. Movement,
  aiming and fire commands still run in order, with physics ticks keeping
  their place in the queue.
- Ground movement reuses static collision queries. Rapier returns compact
  contact and pose data to Python, reducing the cost of each physics step.
- Run `python -m solbreaker benchmark` to measure battle tick rate, input
  latency and UDP drops under scripted player or Classic AI load.
- The dedicated Linux archive includes the native contact collector.
- Fixed installation checks for paths that point to the same folder through
  different aliases, including paths used to prepare the Proving Ground.

## 0.1.0

- Classic bots can push together after a spotted opponent fires. They call
  off the push if another threat appears.
- Fixed detection of renamed Radmin VPN and Hamachi adapters on Windows.
- Fixed the sign-in prompt for an incorrect email or password.
- Added English fallback text for Solbreaker UI labels in other game languages.
  Fixed the untranslated Supremacy label on the battle loading screen.
- The launcher explains common setup, update, network and map-loading errors
  and tells players what to check next. The journal keeps the technical details.

## 0.1.0-rc.3

- The launcher can find LAN servers through Radmin VPN and Hamachi.
- Classic bots push forward more often. They look for a clearer firing lane
  when blocked and sometimes break off to finish a spotted low-health tank.
- Fixed tracks dipping below the ground after a rough landing.
- Setup checks the vehicle catalog early and names the missing or unreadable
  file in the launcher.

## 0.1.0-rc.2

- Added the Proving Ground, a 1 km² map with a shooting range, a suspension
  circuit, stunt ramps, a quarry, a runway, a demolition zone and an arena
  for PvP. Open it from its own hangar card or create a training room on it.
  Solbreaker builds the map from its bundled layout and the player's local
  compatible game files.
- The solo Proving Ground has three rebindable ability slots. Use **7** for
  the Gravity thruster, **8** for Mad Games Dash and **9** for High-Octane
  Fuel. Each slot has its own timer, and Dash works during a jump.
- Added a field-of-view slider. Keyboard and mouse bindings and the sniper
  zoom setting persist across sessions. Graphics settings can be opened
  during battle.
- Battle queues and loading screens show the selected mode's name. The
  hangar shows eligible Gravity abilities, and bots take routes and choose
  positions according to their vehicle class.
- Improved low-gravity contacts and recoil, and fixed tracks sinking into
  the ground when landing after sandbox flight. High-Octane Fuel lets tanks
  turn faster and slide farther.
- Camouflage can be set separately for summer, winter and desert. Added a
  replay viewer to the launcher and a link to GitHub in the hangar.
- Fixed battle startup on Windows when the collision cache is stored in a
  folder with Cyrillic characters.

## 0.1.0-rc.1

- Set up bot teams before battle or in a training room. Pick a tank and its
  modules for each slot, set filters for automatic selection, or leave it empty.
- Use the sandbox menu to pick and replace targets on the Polygon and save up
  to four presets for tank stats.
- The original reticle returns with a solid dispersion ring and a timer for
  full aim. Manual sniper zoom persists across restarts.
- Tanks slide along walls, carry momentum through teleports and coast after
  destruction. Rams can register against airborne tanks. A lethal high-speed
  ram can detach the turret, which is restored on respawn.
- High-Octane Fuel adds hull traverse and reduces lateral grip. Dash adds an
  impulse on the ground or in the air and lets the tank keep its momentum.
- The hangar shows tank abilities for Mad Games and Uprising. Uprising restores
  the spawn cloak visuals and clears velocity when an ability turns a tank.
- Steam depot downloads can resume after interruption. The launcher removes
  its temporary depot after a successful installation.

## 0.1.0-alpha.16

- The launcher shows the update download percentage, bytes transferred and
  speed. It displays extraction and verification as a separate stage.
- Download the pinned Blitz build from the setup wizard with the bundled
  DepotDownloader 3.4.0. Sign in with a Steam mobile QR code, follow the
  download percentage and verify the files by SHA-256 when it finishes.
  The Steam console is still available in the wizard.
- Linux updates rebuild server libraries only when their build inputs change.

## 0.1.0-alpha.15

- Choose and apply camouflage on regular tanks in the garage.
- The solid dispersion ring follows the server's aim and smooths changes
  between updates. As the gun settles, shells land closer to the aim point
  more often. Reticle Calibration reduces aim time.
- A track-only hit now shows the shell's blocked damage to the player who
  took the hit. Vehicle HP stays the same.
- The client preserves custom controls when the server disconnects. The
  launcher remembers LAN servers by identity and can find them at a new
  address. The server accepts connections while loading map metadata.
- Preserve team spotting in Time Stop and use the same dispersion model
  for shots fired on the private timeline.

## 0.1.0-alpha.14

- Play Uprising in solo bot battles and training rooms. Tanks get three
  lives. Earn elixir in battle and spend it on upgrades between lives.
- Use each tank's Uprising ability, such as Time Jump, Moonwalk or Hunter's
  Mark. Upgrades include Duplet and Chain Lightning.
- Team spotting and the detection lamp now work across battle modes.
  Shell dispersion accounts for aiming time, movement and gun stats.
- The aiming HUD shows the dynamic dispersion circle again. Reload and
  range share one panel below the crosshair.
- Leave Mad Games or Uprising from the pause menu. Time Stop shows a
  battle notification when active equipment prevents activation. Big Boss
  abilities continue to work after Time Stop and use the reticle's aim point.

## 0.1.0-alpha.13

- Choose Mad Games from the battle-rules menu for a solo battle with bots or
  a training room. Tanks at tiers V–X use the ability pairs from the pinned
  client catalog.
- Use the extra ability slot for Chameleon, Discharge, and other active
  abilities. Passive ability icons sit above the health bar. Tab shows the
  regular provisions.
- Spotting, ability effects, and bot behavior follow the rules of Mad Games.
  On reconnect, the client restores the current abilities and battle state.
- Keep movement going after Time Stop and apply stored damage in stages.
  The reticle groups the reload and distance readouts around the aim point.
  Switching shell type preserves the current reload progress.

## 0.1.0-alpha.11

- Try Time Stop in sandbox battles. Press F8 to enter a private timeline and
  press it again to return early. Movement is free. Shots and supported Big
  Boss abilities spend energy, and their effects apply when you return.
- Other players keep fighting. An animated clock marks your departure point,
  and brief color glitches mark your departure and return.
- Change tanks from the pause menu and rejoin a running training battle.
  The previous hull stays on the map during tank selection.
- Add camouflage selection in the garage and a unified battle reticle.

## 0.1.0-alpha.8

- Improve track support when crossing low ledges. Resolve the map's active
  destruction index so supported props break and disappear in clients.
- In the solo sandbox, cycle target tanks, enable return fire for new targets
  and clear the range. A separate binding restores your vehicle to full HP.
- Charge equipment unlock prices by vehicle tier and equipment level.
- Add dedicated Linux and Windows server archives with a TUI and a file list
  for downloading the pinned server resources. Show the version in the TUI.

## 0.1.0-alpha.7 — 2026-11-13

- Choose sunset or fog variants of Mines, Falls Creek and Vineyards in
  training rooms and bot battles. Replays keep the map variant used in battle.
- Set unlimited respawns, a battle duration and unlimited ammunition in bot
  battles as well as training rooms. Change maps in an existing room without
  recreating it.
- With server sandbox enabled, press NumPad 5 for a 0.5-second reload or
  NumPad 6 to teleport to the aim point. The client shows confirmations.
- Keep missile camera mode armed between launches and retain vehicle markers
  in missile view and replay free camera. Adjust motion blur in Graphics.
- Restore crew callouts when you destroy an enemy or your track breaks.
- After publishing a complete release, CI updates the download link in both READMEs.

## 0.1.0-alpha.6 — 2026-11-13

- Set bot counts for both teams in the training room. The room header shows
  the selected mode, battle time and bot counts.
- Choose unlimited lives, set a time limit or turn the timer off. Respawned
  tanks can use consumables again. Players and bots stay on the scoreboard
  while team kills accumulate. Supremacy still displays capture points.
- Keep a training battle open while anyone is still playing, even if an
  entire team leaves.
- Check Git contents and run Linux tests on PRs and pushes to main. Version
  tags build both updater archives and test the Windows bundle before release.

## 0.1.0-alpha.5 — 2026-11-13

- Play Gravity Force in bot battles and training rooms. Eligible tanks get a
  thruster on Ability 1 with a 20-second HUD cooldown. The hull levels out
  after takeoff, and gun recoil can change its trajectory.
- Open 22 hidden maps and variants, including Wasteland, Sea of Tranquility
  and Everfrost. Training rooms can set battle rules and add bots to either team.
- Steer guided missiles by hand or lock on to a tank. The sandbox adds boost,
  flight and a missile camera with rebindable keys. Its solo training ground
  runs until you leave and lets you place physical targets and respawn.
- Restore T49 A textures with the optional original-resource repair. Refill
  ammunition automatically after battles, show provisions on the Tab panel
  and restore missing loadout prices.
- Reuse the prepared client when switching between a local and remote server.
  New saved-login tokens last 30 days.

## 0.1.0-alpha.4 — 2026-11-12

- Keep prepared map geometry and navigation data between battles and server
  restarts. The server prepares maps in the background and gives the
  requested map priority when a battle starts.
- Use **Prepare maps** in the desktop or terminal launcher to start your
  local server and prepare maps before opening the game.
- Build the Rapier and native ground worlds in parallel in the arena
  process. Add startup timings and cache statistics to diagnostic logs.

## 0.1.0-alpha.3 — 2026-11-12

- Allow up to 120 seconds to initialize an arena. The command timeout during
  play remains 45 seconds. This fixes error 8 when a full bot battle takes
  longer than 45 seconds to load.
- Find nearby servers from the setup wizard over IPv4 LAN or Tailscale.
  Hosts can select a network adapter in My server.
- Add a branded Windows desktop shortcut from Settings.
- Show the Steam download size and estimated time before download. Expand
  troubleshooting, LAN setup and update recovery in the guides.

## 0.1.0-alpha.2 — 2026-11-12

- The desktop launcher can download, verify and install new releases from
  GitHub. It restarts after installation and keeps settings and server data.
- On Linux, the launcher can also install a release alongside a Git checkout.
- The dependency check now uses the version declared by the project.

## 0.1.0-alpha.1 — 2026-11-11

First public alpha of Solbreaker, compatible with build 11.21.0.1235_7376187.

- Self-hosted server with accounts, garage, multiplayer rooms and battle results.
- Local 7×7 bot battles, base capture and supremacy.
- GUI/TUI setup and server management; Russian and English GUI.
- Windows portable runtime and Linux source installation.
- Rust ground controller enabled by default, Rapier dynamics and Bullet queries.
- Bot navigation and reload-time maneuvers. Retreats preserve the hull's front
  toward the enemy; close combat restores facing after a route or target change.
- Optional detailed server logs, connection profiles, HTTPS configuration and backups.

### Known limits

This is an experimental release. It does not cover every game mechanic or
original-service feature. Internal damage-module geometry has limited coverage.
Bots and collision behavior may vary between maps and vehicles. Performance
depends on hardware and arena workload; development measurements are not a
guarantee of frame time on another host.

Game files are not included. Windows client preparation requires space for a
separate full client copy. First server preparation can take noticeably longer
than subsequent launches. Some TUI glyphs may render as squares in the legacy
Windows console.
