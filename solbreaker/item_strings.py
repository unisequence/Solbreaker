"""Missing item and battle labels in the pinned English and Russian catalogs."""

# Use the XML spelling verbatim. In particular tungstenTip is lower case in
# both localization keys, and the European rations have non-artefact keys.
ITEM_STRINGS = {
    '#artefacts:tungstentip/name': ('Tungsten Rounds', 'Вольфрамовые сердечники'),
    '#artefacts:tungstentip/descr': (
        'Shots fired while active deal 105–125% of the shell’s average damage.',
        'Пока снаряжение активно, выстрелы наносят 105–125% среднего урона снаряда.'),
    'provisions/headOfCheese/Name': ('Wheel of Cheese', 'Головка сыра'),
    'provisions/headOfCheese/Description': (
        'Increases crew mastery by 10%.', 'Повышает мастерство экипажа на 10%.'),
    'provisions/cinnamonRoll/Name': ('Cinnamon Roll', 'Булочка с корицей'),
    'provisions/cinnamonRoll/Description': (
        'Increases crew mastery by 3%.', 'Повышает мастерство экипажа на 3%.'),
    'provisions/ration_czech_hq/Name': ('Large Czech Ration', 'Большой чешский паёк'),
    'provisions/ration_czech_hq/Description': (
        'Increases crew mastery by 10%.', 'Повышает мастерство экипажа на 10%.'),
    'provisions/ration_czech_regular/Name': ('Czech Ration', 'Чешский паёк'),
    'provisions/ration_czech_regular/Description': (
        'Increases crew mastery by 3%.', 'Повышает мастерство экипажа на 3%.'),
    'provisions/camouflagePaint/Name': ('Camouflage Paint', 'Маскировочная краска'),
    'provisions/camouflagePaint/Description': (
        'Improves concealment on the move.', 'Повышает незаметность танка в движении.'),
    '#artefacts:desert_power/name': ('Desert Kit', 'Пустынный комплект'),
    '#artefacts:desert_power/descr': ('Effects are not implemented yet.', 'Эффекты пока не реализованы.'),
    'consumables/makeContusion/Name': ('Concussive Shells', 'Контузящие снаряды'),
    'consumables/makeContusion/Description': (
        'Hits can injure members of the enemy crew.',
        'При попадании снаряд может контузить членов экипажа противника.'),
    '#artefacts:railgunCharger/descr': (
        'Once charged, your next shot deals 30% more damage and travels faster.',
        'После зарядки следующий выстрел наносит на 30% больше урона, а снаряд летит быстрее.'),
    '#artefacts:healingAura/name': ('Restoration Zone', 'Зона восстановления'),
    '#artefacts:healingAura/descr': (
        'Restores HP to you and nearby allies and damages enemies within 50 m.',
        'Восстанавливает прочность вашего танка и союзников, наносит урон противникам в радиусе 50 м.'),
    '#artefacts:ally_buff/descr': (
        'Nearby allies improve your reload speed, aiming speed, and view range. Stacks up to 3 times.',
        'Союзники в радиусе 50 м ускоряют перезарядку и сведение и увеличивают обзор. '
        'Бонус суммируется до 3 раз.'),
    '#artefacts:respawn_moonwalk/name': ('Respawn Cloak', 'Маскировка при возрождении'),
    '#artefacts:respawn_moonwalk/descr': (
        'Hides your tank from enemies for 10 s after you respawn.',
        'После возрождения танк на 10 с становится невидимым для противников.'),
    'provisions/fortuneMedium/Name': ('Fortune I', 'Удача I'),
    'provisions/fortuneMedium/Description': (
        '50% chance to deal 25% more damage with a shot.', 'Шанс 50% нанести на 25% больше урона выстрелом.'),
    'provisions/fortuneStrong/Name': ('Fortune II', 'Удача II'),
    'provisions/fortuneStrong/Description': (
        '75% chance to deal 25% more damage with a shot.', 'Шанс 75% нанести на 25% больше урона выстрелом.'),
    'provisions/vampiric_boost/Name': ('Survival Boost', 'Усиление в «Выживании»'),
    'provisions/vampiric_boost/Description': (
        'Increases damage, reload speed, top speed, and engine power.',
        'Повышает урон, скорость перезарядки, максимальную скорость и мощность двигателя.'),
    'provisions/vampiric_curse/Name': ('Vampiric Curse', 'Проклятие вампира'),
    'provisions/vampiric_curse/Description': (
        'Your tank steadily loses HP. Damage enemies to restore it.',
        'Танк постепенно теряет прочность. Наносите урон противникам, чтобы её восстановить.'),
    '#artefacts:vampiric_death/name': ('Parting Blast', 'Предсмертный взрыв'),
    '#artefacts:vampiric_death/descr': (
        'When destroyed, your tank explodes and damages enemies within 50 m.',
        'При уничтожении танк взрывается и наносит урон противникам в радиусе 50 м.'),
    'provisions/zombie_mark/Name': ('Zombie Mark', 'Метка зомби'),
    'provisions/zombie_mark/Description': (
        'Increases mobility and ramming damage, but reduces shell damage.',
        'Повышает подвижность и урон от тарана, но снижает урон снарядов.'),
    'provisions/human_mark/Name': ('Survivor Mark', 'Метка выжившего'),
    'provisions/human_mark/Description': (
        'Reduces ramming damage taken. Your gun becomes stronger as fewer survivors remain.',
        'Снижает получаемый урон от тарана. Чем меньше выживших, тем сильнее ваше орудие.'),
}


RESULT_STRINGS = {
    '#battle_results:Reason_BiggerScore_Tie': (
        'Both teams earned the same number of victory points.',
        'Обе команды набрали одинаковое количество очков победы.'),
}


def fill_item_strings(document, locale):
    """Repair missing and literal keys, preserving real translations from packs."""
    index = ('en', 'ru').index(locale)
    changed = False
    for key, translations in (ITEM_STRINGS | RESULT_STRINGS).items():
        value = document.get(key)
        if not isinstance(value, str) or value.strip() in ('', key, key.removeprefix('#')):
            document[key] = translations[index]
            changed = True
    return changed


def sense_ability_labels(locale):
    """Names used by the ability draw in addition to the native item XML."""
    ru = locale == 'ru'
    return {
        '#solbreaker:TimeStop/Name': 'Остановка времени' if ru else 'Time Stop',
        '#solbreaker:Sense/HealingAura': 'Зона восстановления' if ru else 'Restoration Zone',
        '#solbreaker:Sense/SupplyAura': 'Воодушевление' if ru else 'Inspiration',
        '#solbreaker:Sense/BossBoost': 'Усилитель босса' if ru else 'Boss Tech Amplifier',
        '#solbreaker:Sense/BomberBoost': 'Усилитель бомбардира' if ru else 'Bomber Tech Amplifier',
        '#solbreaker:Sense/CatalystBoost': 'Усилитель катализатора' if ru else 'Catalyst Tech Amplifier',
    }
