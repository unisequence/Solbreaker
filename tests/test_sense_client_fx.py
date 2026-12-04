from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from xml.etree import ElementTree

from solbreaker import big_boss, client_boss_supply, client_ui, dvpl
from solbreaker.arena_time_stop import BattleTimeStop
from solbreaker.consumables import ACTIVE, COOLDOWN


class SenseClientEffectTests(TestCase):
    def test_missing_legacy_sprites_are_restored_only_in_prepared_client(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'pinned'
            particle_dir = source / 'Data' / client_boss_supply.PARTICLES
            source_sprite = particle_dir / 'PzVI_Ausf_FX_BP/flowmap_1.txt.dvpl'
            source_sprite.parent.mkdir(parents=True)
            source_sprite.write_bytes(dvpl.encode(b'1\ntexture0.packed.webp\n16 16\n'))
            source_atlas = source_sprite.parent / 'texture0.packed.webp.dvpl'
            source_atlas.write_bytes(b'packed atlas')
            local = root / 'client/Data'
            local.mkdir(parents=True)
            (local / 'Gfx').symlink_to(source / 'Data/Gfx', target_is_directory=True)

            for _ in range(2):
                client_boss_supply._install_legacy_sprites(local, source)

            self.assertFalse((particle_dir / 'FM2').exists())
            copied = local / client_boss_supply.PARTICLES / 'FM2'
            self.assertEqual(dvpl.read(copied / 'flowmap.txt.dvpl'),
                             b'1\nflowmap_atlas.packed.webp\n16 16\n')
            self.assertEqual((copied / 'flowmap_atlas.packed.webp.dvpl').read_bytes(), b'packed atlas')

    def test_sense_preloads_active_effects_using_native_mode_filters(self):
        source = b'''<root>
          <healingAuraL5><gameModeFilter><bossmode/></gameModeFilter></healingAuraL5>
          <healingAuraL4><gameModeFilter><bossmode/></gameModeFilter></healingAuraL4>
          <poisonedShellL5><gameModeFilter><bossmode/><virtual/></gameModeFilter></poisonedShellL5>
          <shieldGiverAbilityL5><gameModeFilter><bossmode/></gameModeFilter></shieldGiverAbilityL5>
        </root>'''
        relative = client_ui.EQUIPMENT_CATALOG + 'consumables/bossmode.xml.dvpl'
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'bossmode.xml.dvpl'
            path.write_bytes(dvpl.encode(source))
            root = ElementTree.fromstring(dvpl.decode(client_ui.patched_resource(path, relative)))
        self.assertEqual([[mode.tag for mode in equipment.find('gameModeFilter')] for equipment in root],
                         [['bossmode', 'virtual'], ['bossmode'],
                          ['bossmode', 'virtual'], ['bossmode']])

    def test_private_healing_and_supply_auras_can_end_independently(self):
        arena = Mock(sense_abilities=None, sense_match=None, vehicles={200: object()})
        arena.state_modifiers.return_value = (4,)
        timeline = SimpleNamespace(arena=arena, entity=200)
        supply = big_boss.ROLE_ACTIVE[big_boss.SUPPLIER][-1].compact_id
        healing = big_boss.HEAL_AURA_MODIFIERS[-1]
        previous = None
        for wave, state, expected in (
            (None, ACTIVE, (4, big_boss.SUPPLY_AURA_MODIFIER)),
            ((1, 2., 2, 4), ACTIVE, (4, healing, big_boss.SUPPLY_AURA_MODIFIER)),
            ((1, 2., 2, 4), COOLDOWN, (4, healing)),
            (None, COOLDOWN, (4,)),
        ):
            frame = SimpleNamespace(ability_views=((supply, state, 4, 12, 1),),
                                    heal_wave=wave, traps=(), abilities_used=0)
            BattleTimeStop._present_abilities(timeline, frame, previous)
            arena.emit.assert_called_with('time_stop_modifiers', 200, modifiers=expected)
            previous = frame
