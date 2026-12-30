"""Unit tests for Voidbreaker (VB-01 / 0x207) Tandem Salvo, APS, and audio filtering."""
from types import SimpleNamespace
import unittest

from solbreaker import voidbreaker
from solbreaker.armor import ShotResult
from solbreaker.ballistics import Impact, Projectile
from solbreaker.consumables import ACTIVE, COOLDOWN, ConsumableSpec, ConsumableState
from solbreaker.entities import BattleEvent, Vehicle
from solbreaker.collision import Pose
from solbreaker.sense_leakage import media
from solbreaker.vehicle_data import Shell


def _vb_vehicle(entity_id=10, *, camo=0, health=1500, max_health=2300, yaw=0.0):
    v = Vehicle(entity_id=entity_id, account_id=entity_id, team=1,
                nickname='VB', descriptor=b'', health=health, max_health=max_health,
                pose=Pose((0.0, 0.0, 0.0), yaw, 0.0, 0.0))
    v.definition = SimpleNamespace(name=voidbreaker.VEHICLE_NAME)
    v.camouflage = camo
    return v


def _shell(kind='ARMOR_PIERCING_CR', damage=480.0, pen=(265.0, 246.0), missile=None):
    return Shell(
        compact_id=5211, caliber=140.0, damage=damage, penetration=pen,
        speed=1350.0, gravity=9.81, max_distance=720.0, effect_index=4,
        normalization=2.0, ricochet=70.0,
        kind=kind, tag='_140mm_VB01_APCR', missile=missile,
    )


class _DummyArena:
    def __init__(self, *, rng_values=(0.1,), sense_match=None):
        self.unique_id = 12345
        self.started = True
        self.finished_at = 0.0
        self.simulation_time = 10.0
        self.sense_media = None
        self.sense_match = sense_match
        self.vehicles = {}
        self.events = []
        self._rng_iter = iter(rng_values)
        self.rng = SimpleNamespace(random=lambda: next(self._rng_iter))

    def emit(self, kind, actor=0, target=0, **data):
        self.events.append(BattleEvent(kind, actor, target, data))


class VoidbreakerAudioFilterTests(unittest.TestCase):
    def test_owner_only_and_exclude_owner_sound_filtering(self):
        arena = _DummyArena()
        vb = _vb_vehicle(entity_id=10)
        other = _vb_vehicle(entity_id=20)
        arena.vehicles = {10: vb, 20: other}

        voidbreaker.play_tandem_second_audio(arena, vb, 10.0)
        sound_events = [e for e in arena.events if e.kind == 'sense_media_start' and 'sound' in e.data]
        self.assertEqual(len(sound_events), 1)

        owner_player = SimpleNamespace(vehicle_id=10, team=1)
        other_player = SimpleNamespace(vehicle_id=20, team=2)

        # Owner gets EV_SHOT_TANDEM_2ND (personal concussion tail); other players do not.
        self.assertTrue(media.event_message(arena, owner_player, sound_events[0], 10))
        self.assertFalse(media.event_message(arena, other_player, sound_events[0], 10))


class VoidbreakerTandemTests(unittest.TestCase):
    def test_tandem_damage_and_penetration_helpers(self):
        base = _shell(damage=480.0, pen=(265.0, 246.0))
        self.assertAlmostEqual(base.damage * voidbreaker.TANDEM_FIRST_DAMAGE_SCALE, 400.0)
        self.assertAlmostEqual(base.damage * voidbreaker.TANDEM_SECOND_DAMAGE_SCALE, 600.0)
        boosted = voidbreaker.boosted_penetration_shell(base)
        self.assertAlmostEqual(boosted.penetration[0], 265.0 * 1.20)
        self.assertAlmostEqual(boosted.penetration[1], 246.0 * 1.20)

    def test_active_tandem_state_detection_and_stop(self):
        spec = ConsumableSpec(voidbreaker.TANDEM_TAG, voidbreaker.TANDEM_IDENT,
                              (voidbreaker.TANDEM_IDENT << 8) | 0xfb, 15.0, 38.0)
        state = ConsumableState(spec)
        vb = _vb_vehicle()
        vb.consumables = (state,)
        self.assertIsNone(voidbreaker.active_tandem_state(vb, 10.0))

        self.assertTrue(state.activate(10.0))
        self.assertIs(voidbreaker.active_tandem_state(vb, 12.0), state)
        self.assertEqual(state.state_at(12.0).state, ACTIVE)

        state.stop(12.0)
        self.assertIsNone(voidbreaker.active_tandem_state(vb, 12.0))
        self.assertEqual(state.state_at(12.0).state, COOLDOWN)


class VoidbreakerAPSTests(unittest.TestCase):
    def _impact_event(self, *, direction=(0.0, 0.0, -1.0), at=10.0, damage=410):
        # Tank faces +Z (yaw=0), so incoming direction (0, 0, -1) hits straight into the front.
        return Impact(
            shot=1, shooter=20, point=(0.0, 1.0, 3.0), direction=direction,
            at=at, target=10, obstacle=None,
            result=ShotResult('penetrated' if damage > 0 else 'not_penetrated', SimpleNamespace(point=(0.0, 1.0, 3.0), normal=(0.0, 0.0, 1.0), part='hull', zone='armor_1', external=False), damage, 335.0, 200.0, 0.0),
        )

    def test_aps_ignores_apcr_and_rear_hits(self):
        arena = _DummyArena()
        vb = _vb_vehicle(yaw=0.0)
        shooter = _vb_vehicle(entity_id=20)

        # APCR ignored
        ev = self._impact_event(direction=(0.0, 0.0, -1.0))
        self.assertIsNone(voidbreaker.try_aps(arena, vb, shooter, _shell(kind='ARMOR_PIERCING_CR'), ev, ev.result, direct=True))
        self.assertEqual(vb.aps_charges, 2)

        # Rear HEAT ignored (incoming along +Z hits rear of yaw=0 tank)
        ev_rear = self._impact_event(direction=(0.0, 0.0, 1.0))
        self.assertIsNone(voidbreaker.try_aps(arena, vb, shooter, _shell(kind='HOLLOW_CHARGE', damage=410.0), ev_rear, ev_rear.result, direct=True))
        self.assertEqual(vb.aps_charges, 2)

    def test_base_vb01_aps_halves_damage_and_respects_charges_and_cooldown(self):
        arena = _DummyArena()
        vb = _vb_vehicle(camo=0, yaw=0.0)
        shooter = _vb_vehicle(entity_id=20)
        heat = _shell(kind='HOLLOW_CHARGE', damage=410.0)

        ev1 = self._impact_event(at=10.0)
        out1 = voidbreaker.try_aps(arena, vb, shooter, heat, ev1, ev1.result, direct=True)
        self.assertIsNotNone(out1)
        self.assertEqual(out1.mode, 'base')
        self.assertFalse(out1.bitflip)
        self.assertEqual(out1.result.damage, 205)
        self.assertEqual(vb.aps_charges, 1)

        # Blocked by 40s cooldown at t=25s
        ev_cd = self._impact_event(at=25.0)
        self.assertIsNone(voidbreaker.try_aps(arena, vb, shooter, heat, ev_cd, ev_cd.result, direct=True))

        # 2nd charge fires at t=55s
        ev2 = self._impact_event(at=55.0)
        out2 = voidbreaker.try_aps(arena, vb, shooter, heat, ev2, ev2.result, direct=True)
        self.assertIsNotNone(out2)
        self.assertEqual(vb.aps_charges, 0)

        # Out of charges at t=120s
        ev3 = self._impact_event(at=120.0)
        self.assertIsNone(voidbreaker.try_aps(arena, vb, shooter, heat, ev3, ev3.result, direct=True))

        # Non-penetrating / zero-damage hit must not waste a charge
        vb_fresh = _vb_vehicle(camo=0)
        ev_zero = self._impact_event(at=10.0, damage=0)
        self.assertIsNone(voidbreaker.try_aps(arena, vb_fresh, shooter, heat, ev_zero, ev_zero.result, direct=True))
        self.assertEqual(vb_fresh.aps_charges, voidbreaker.APS_MAX_CHARGES)

    def test_0x207_bitflip_aps_all_three_outcomes(self):
        heat = _shell(kind='HOLLOW_CHARGE', damage=400.0)
        shooter = _vb_vehicle(entity_id=20)

        # 1. Deflect (roll < 1/3) — also verify compact camouflage CD ((5207 << 8) | 0xf8 = 1333240)
        arena = _DummyArena(rng_values=(0.1,))
        vb = _vb_vehicle(camo=(voidbreaker.CAMO_0X207_ID << 8) | 0xF8)
        ev = self._impact_event(at=10.0)
        out = voidbreaker.try_aps(arena, vb, shooter, heat, ev, ev.result, direct=True)
        self.assertEqual(out.mode, 'deflect')
        self.assertEqual(out.result.damage, 0)
        self.assertEqual(out.result.outcome, 'not_penetrated')
        self.assertGreater(out.deflect_direction[1], 0.5)

        # 2. Heal (1/3 <= roll < 2/3)
        arena = _DummyArena(rng_values=(0.5,))
        vb = _vb_vehicle(camo=voidbreaker.CAMO_0X207_ID)
        out = voidbreaker.try_aps(arena, vb, shooter, heat, ev, ev.result, direct=True)
        self.assertEqual(out.mode, 'heal')
        self.assertEqual(out.result.damage, 0)
        self.assertEqual(out.heal_amount, 100)  # 25% of 400

        # 3. Reflect standard (roll >= 2/3) -> 50%
        arena = _DummyArena(rng_values=(0.9,))
        vb = _vb_vehicle(camo=voidbreaker.CAMO_0X207_ID)
        out = voidbreaker.try_aps(arena, vb, shooter, heat, ev, ev.result, direct=True)
        self.assertEqual(out.mode, 'reflect')
        self.assertEqual(out.result.damage, 0)
        self.assertEqual(out.reflect_amount, 200)  # 50% of 400

        # 4. Reflect in Sense Leakage -> 100%
        arena_sense = _DummyArena(rng_values=(0.9,), sense_match=object())
        vb = _vb_vehicle(camo=voidbreaker.CAMO_0X207_ID)
        out = voidbreaker.try_aps(arena_sense, vb, shooter, heat, ev, ev.result, direct=True)
        self.assertEqual(out.mode, 'reflect')
        self.assertEqual(out.reflect_amount, 400)


class RemovedPackResilienceTests(unittest.TestCase):
    def test_native_inventory_skips_unknown_vehicle_and_unknown_consumable(self):
        from unittest.mock import patch
        from solbreaker import loadouts

        fake_item = SimpleNamespace(tag='largeRepairkit', ident=5)
        fake_catalog = SimpleNamespace(
            game='.',
            _items=lambda kind: (fake_item,) if kind == loadouts.CONSUMABLE else (),
            vehicle_preset=lambda nation, name: 'defaultPreset',
            equipment_slots=lambda preset: tuple((0,) for _ in range(9)),
        )
        vehicles = [
            {
                'id': 1, 'type_cd': 999999,
                'loadout': {'provisions': [None, None, None], 'consumables': ['removedPackItem', None, None],
                            'devices': [None] * 9, 'unlocked': 0},
            },
            {
                'id': 2, 'type_cd': 529,
                'loadout': {'provisions': [None, None, None], 'consumables': ['largeRepairkit', 'removedPackItem', None],
                            'devices': [None] * 9, 'unlocked': 0},
            },
        ]

        def fake_vehicle_key(_game, type_cd):
            if type_cd == 999999:
                raise KeyError(type_cd)
            return ('other', 'Oth_Test')

        with patch.object(loadouts, 'load_catalog', return_value=fake_catalog), \
             patch.object(loadouts, 'vehicle_key', side_effect=fake_vehicle_key):
            inv, states = loadouts.native_inventory('.', vehicles)

        self.assertNotIn(1, inv['eqs'])
        self.assertEqual(inv['eqs'][2], [(5 << 8) | 0xfb, 0, 0])
        self.assertIn(529, states)


class VoidbreakerCamoPackPreservationTests(unittest.TestCase):
    """SB-46: install_sandbox_bindings and client_garage must preserve/restore camo 5207."""

    _STOCK_CAMOS = (
        b'<root><camouflages>'
        b'<sand_std><id>101</id><script>Camouflage</script><group>standard</group>'
        b'<kind>desert</kind><notInShop>false</notInShop><description>orig</description></sand_std>'
        b'</camouflages></root>'
    )
    _VB_CAMO_XML = (
        '<skin_voidbreaker_0x207>'
        '<id>5207</id><userString>#vehicle_customization:camouflage/skin_voidbreaker_0x207/Name</userString>'
        '<description>#vehicle_customization:Camouflage/Universal/Skin/Descr</description>'
        '<icon>~res:/Gfx/UI/BigTankIcons/other-Oth_Voidbreaker_207.txt</icon>'
        '<category>free-zero-mask</category><group>legendary</group>'
        '<kind>desert summer winter</kind><notInShop>false</notInShop>'
        '<script>Camouflage</script><unlockCostCategory>legendary-skins-gold</unlockCostCategory>'
        '<vehicleFilter><include><vehicle><name>other:Oth_Voidbreaker</name></vehicle></include></vehicleFilter>'
        '</skin_voidbreaker_0x207>'
    )
    _OTHER_LIST_XML = (
        b'<root><Oth_Voidbreaker><id>207</id><tags>heavyTank</tags><level>10</level></Oth_Voidbreaker></root>'
    )

    def test_client_garage_patches_and_pack_replay_preserve_and_heal_camo_5207(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import xml.etree.ElementTree as ET
        from solbreaker import camouflage, client_garage, dvpl, packs

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_data = root / 'stock' / 'Data'
            lab = root / 'lab'
            client_data = lab / 'client' / 'Data'
            camos_rel = client_garage.CAMOUFLAGES
            (source_data / camos_rel).parent.mkdir(parents=True)
            (source_data / camos_rel).write_bytes(dvpl.encode(self._STOCK_CAMOS))
            (client_data / camos_rel).parent.mkdir(parents=True)
            (client_data / camos_rel).write_bytes(dvpl.encode(self._STOCK_CAMOS))
            other_list = client_data / 'XML/item_defs/vehicles/other/list.xml.dvpl'
            other_list.parent.mkdir(parents=True)
            other_list.write_bytes(dvpl.encode(self._OTHER_LIST_XML))

            pack_path = packs.build_pack(
                root / 'voidbreaker.sbpack',
                pack_id='voidbreaker',
                name='Voidbreaker',
                version='1.3',
                scope='shared',
                xml_patches=[{
                    'target': f'Data/{camos_rel}',
                    'op': 'upsert_child',
                    'parent': 'camouflages',
                    'tag': 'skin_voidbreaker_0x207',
                    'xml': self._VB_CAMO_XML,
                }],
            )
            packs.install_pack(lab, pack_path)

            # 1. client_garage.patches(client_data, fallback=source_data) must preserve 5207
            #    while still applying _seasonal_shop to stock standard paints.
            patched = client_garage.patches(client_data, fallback=source_data)
            parsed = ET.fromstring(dvpl.decode(patched[camos_rel]))
            self.assertEqual(parsed.findtext('camouflages/skin_voidbreaker_0x207/id'), '5207')
            self.assertEqual(parsed.findtext('camouflages/sand_std/kind'), 'desert summer winter')

            # 2. Simulate a previously clobbered lab (overwritten from stock without 5207):
            #    reapply_pack_xml_patches must self-heal camouflages.xml.dvpl.
            (client_data / camos_rel).write_bytes(dvpl.encode(self._STOCK_CAMOS))
            reapplied = packs.reapply_pack_xml_patches(lab, [camos_rel])
            self.assertEqual(reapplied, [f'Data/{camos_rel}'])

            healed = ET.fromstring(dvpl.read(client_data / camos_rel))
            self.assertEqual(healed.findtext('camouflages/skin_voidbreaker_0x207/id'), '5207')

            # 3. Server camouflage catalog sees skin_voidbreaker_0x207 (1333240) for Oth_Voidbreaker.
            camouflage._paint_catalog.cache_clear()
            camouflage._vehicle_tags_and_tier.cache_clear()
            vb_type_cd = (207 << 8) | (10 << 4) | 1  # nation index 10 ('other')
            from unittest.mock import patch
            with patch.object(camouflage, 'vehicle_key', return_value=('other', 'Oth_Voidbreaker')):
                paints = camouflage.compatible_paints(lab / 'client', vb_type_cd)
            self.assertEqual(paints.get('skin_voidbreaker_0x207'), (5207 << 8) | 0xf8)


if __name__ == '__main__':
    unittest.main()
