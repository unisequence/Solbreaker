# 3D-мастерская танков · 3D tank workshop

[English](#english)

Мастерская читает модели из установленного Blitz 11.22 и собирает новую машину для Solbreaker. В браузере нужен WebGL 2. Сервер слушает только `127.0.0.1`, графика и скрипты работают без интернета.

## Запуск

В лаунчере выбери источник игры и подготовь отдельный клиент Solbreaker. Нажми **3D-мастерская** в боковом меню. Повторный клик откроет тот же редактор в новой вкладке. При выходе из лаунчера локальный сервер мастерской остановится.

Для запуска из исходников с настройками лаунчера выполни в окружении Solbreaker следующую команду.

```sh
python -m solbreaker workshop --config runtime/manager.json
```

Можно задать пути явно. Укажи каталог с папкой `Data` в качестве источника и отдельную папку, куда будут записываться архивы.

```sh
python -m solbreaker workshop --game "/path/to/Blitz" --packs "/path/to/packs" --port 18190 --no-browser
```

Открой напечатанный адрес в браузере. Параметр `--port 0` выберет свободный порт, Ctrl+C остановит сервер. Параметр `--no-browser` отключает автоматическое открытие вкладки.

- При явном `--game` без `--lab` мастерская сохраняет архивы в папке паков. Для прямой установки укажи также `--lab "/path/to/lab-client"`. Нужен корень подготовленной установки с `manifest.json` и папкой `client`.
- Без `--game` используются `game` и `client` из конфигурации. Если исходник недоступен, можно читать файлы из полной подготовленной копии. Выходной каталог задаёт `--packs` или поле `workshop_packs` в конфигурации. По умолчанию это `packs` рядом с папкой установки.
- Команда **Скачать .sbpack** отдаёт архив браузеру. **Собрать и установить** записывает архив и запускает штатный установщик в выбранной копии. Перед установкой закрой игровой клиент, а после установки перезапусти локальный игровой сервер и клиент. Удалять машину можно через **Моды**. Для общей игры участникам и серверу нужна одна и та же сборка.

## Сборка

1. Выбери **Взять за основу** или замени отдельные узлы. В окне выбора доступны название, нация, класс и уровень. Для башни и орудия можно менять вариант модуля.
2. Во вкладке **Монтаж** подгони стыки. Единицы смещений — метры, углы — градусы. X направлена вправо, Y вверх, перед машины направлен вдоль −Z. Смещение дочернего узла задаётся в системе родителя. У ходовой меняется масштаб, точка контакта с землёй остаётся закреплённой. При замене ходовой мастерская учитывает разницу высот гусениц. При изменении масштаба ходовой используются жёсткие ленты вместо цепочек подвески с координатами другого размера.
3. Для казематной ПТ отметь **Без башни**. Подвижная маска использует точку установки и угол горизонтальной наводки корпуса. Если у донора был полный оборот, по умолчанию доступно ±10°. Для каземата выбери орудие с собственной моделью брони. Если для варианта орудия в XML нет толщины одной из плит, смени вариант или донора. Дополнительные декоративные детали следуют за выбранным узлом и не добавляют броню.
4. На вкладке **ТТХ** задай базовые параметры. Под временем перезарядки показан расчёт для 100% экипажа донора корпуса без оборудования и амуниции. Например, при коэффициенте заряжающего 1,043 перезарядка 11,5 с в рецепте даёт 11,03 с в клиенте. Разовый урон, пробитие и скорость снаряда относятся к первому боеприпасу. УВН задаются положительными величинами вниз и вверх. Имена и описания редактируются для RU и EN.
5. Проверь вид сбоку и спереди. Слишком большие сдвиги могут физически разнести узлы. Для карусели и дерева режим **Авто** снимает танк в перспективе сверху и спереди. Масштаб подбирается по корпусу, у длинного орудия конец ствола может выходить за нижний край. Для списка команд всегда создаётся отдельный боковой силуэт. **С этого ракурса** повторяет текущий угол камеры для основной иконки. После изменения геометрии пересними её. Можно выбрать штатные иконки донора корпуса.
6. Сохрани рецепт в JSON. В нём только имена доноров, варианты, трансформы, ТТХ и тексты. Ручной снимок и ресурсы игры туда не входят. Для обмена передавай рецепт, у получателя должны быть соответствующие локальные файлы той же версии клиента.

## Совместимость и проверка

Поддерживаются обычные однобашенные машины и казематные ПТ. Модели со сменой состояния брони, несколькими активными башнями и лётной физикой не предлагаются. Код использует файлы клиента по месту. В репозитории нет необходимости хранить модели, текстуры, собранные архивы или снимки игры.

Тег машины зависит от нормализованного рецепта. Любое изменение рецепта создаёт новую машину. Повторная сборка того же рецепта может обновить иконки. Свободные ID выбираются с учётом каталогов клиента, установленных модов и архивов в папке паков. При конфликте со сторонним модом, установленным позднее, собери архив заново из рецепта в актуальном окружении.

```sh
python -m unittest tests.test_workshop -v
```

Тесты создают синтетические файлы во временной папке. Для ручной проверки открой в ангаре доноров и новую машину, проверь иконки, стыки и свет. В тренировке проверь ход, поворот, ограничители орудия, выстрел и попадание в составную броню.

## English

Select a local Blitz 11.22 installation and prepare a Solbreaker client, then choose **3D workshop** in the launcher. Use a WebGL 2 browser. Closing the launcher stops its loopback server. The examples above work in the Solbreaker Python environment. The default CLI port is 18190. Use `--port 0` for a free port, `--no-browser` to print the URL and Ctrl+C to stop.

- Choose a base or pick a chassis, hull, turret and gun separately. Adjust offsets in metres, angles in degrees and uniform scale. The editor uses +Y up, −Z forward. Child mounts follow their parents. Changing chassis adjusts the hull for the difference in track heights. Scaled chassis use rigid tracks. Visual accessories have no hitboxes.
- Select a casemate for limited traverse. Use a gun with collision armor for this layout. If a plate is undefined in the donor XML, select a different module or donor. Set base stats, Russian and English titles and descriptions. The reload preview uses the hull donor’s 100% crew without equipment or provisions. Damage, penetration and shell velocity apply to the first round. Check clearances at the joints. Automatic carousel and tree portraits use an elevated front three-quarter perspective. Framing follows the body, so long barrels may extend past the lower edge. Use the current view for a full custom angle, or keep the hull donor's icons. The team list uses a separate side profile.
- Share the JSON recipe. It contains no meshes, textures, screenshots or native IDs. Other players can compile it against their own local client of the same version. Changing the recipe creates a new vehicle.
- **Download .sbpack** saves through the browser. **Build and install** saves the archive and installs it into a prepared client. An explicit `--game` uses save-only mode unless you supply `--lab` as well. Choose `--packs` or set `workshop_packs` to change the default output folder next to the lab. Close the game before installing. Restart the local game server and client after changing mods. Use **Mods** to uninstall.
- Dynamic armor, multiple active turrets and aircraft are outside the current editor. Check donor and assembled tanks in the hangar, then test steering, traverse, gun limits, damage and icons in a training match.
