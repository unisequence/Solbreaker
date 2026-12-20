from types import SimpleNamespace
from unittest import TestCase

from solbreaker.consumables import ConsumableSpec, ConsumableState, READY
from solbreaker.sense_leakage.abilities import AbilityLoadouts, CATALOG, active_slot, debug_perk_slots


class AbilityLoadoutTests(TestCase):
    def test_owner_and_mirror_agree_and_respawn_resets_only_assigned_slots(self):
        bag = AbilityLoadouts('one match')
        equipment = ConsumableState(ConsumableSpec('stock', 1, 1, 3., 20.))
        def actor(entity):
            return SimpleNamespace(entity_id=entity, generation=0, consumables=(equipment,))
        first, mirror = actor(7), actor(7)
        bag.spawn(first)
        AbilityLoadouts('one match').spawn(mirror)
        self.assertEqual(bag.specs(first), bag.specs(mirror))
        self.assertEqual(len(set(bag.specs(first))), 5)
        self.assertEqual([bag.passive(spec.ident) for spec in bag.specs(first)],
                         [False, False, False, True, True])
        self.assertEqual(first.consumables[:3], (equipment, None, None))
        for slot in first.consumables[3:]:
            self.assertTrue(slot.activate(60.))
        original = first.consumables
        bag.spawn(first)
        self.assertIs(first.consumables, original)
        first.generation += 1
        bag.spawn(first)
        self.assertIs(first.consumables[0], equipment)
        for slot in first.consumables[3:]:
            self.assertEqual(slot.state_at(2.).state, READY)
        assignments = set()
        for i in range(18):
            participant = actor(i)
            bag.spawn(participant)
            assignments.add(bag.specs(participant))
        self.assertGreater(len(assignments), 1)

    def test_active_roles_stay_on_the_same_keys_for_each_life(self):
        bag = AbilityLoadouts('fixed roles')
        rolled = set()
        for entity in range(32):
            actor = SimpleNamespace(entity_id=entity, generation=0, consumables=())
            bag.spawn(actor)
            first = tuple(spec.ident for spec in bag.specs(actor))
            generation, preview = bag.prepare_respawn(actor)
            actor.generation = generation
            bag.spawn(actor)
            self.assertEqual(tuple(spec.ident for spec in bag.specs(actor)), preview)
            for abilities in (first, preview):
                self.assertEqual([active_slot(ident) for ident in abilities[:3]], [0, 1, 2])
                self.assertTrue(all(bag.passive(ident) for ident in abilities[3:]))
                rolled.update(abilities[:3])
        self.assertIn(248, rolled)
        self.assertIn(42, rolled)

    def test_debug_perks_pin_human_slots_and_respawn_previews(self):
        debug = AbilityLoadouts('fixed', debug_perks='portableProblems, -, 250, 181, -')
        stock = AbilityLoadouts('fixed')
        human = SimpleNamespace(account_id=7, entity_id=200, generation=0, consumables=())
        bot = SimpleNamespace(account_id=None, entity_id=201, generation=0)
        self.assertEqual(debug._draw(bot, 0), stock._draw(bot, 0))
        debug.spawn(human)
        first = tuple(spec.ident for spec in debug.specs(human))
        generation, preview = debug.prepare_respawn(human)
        human.generation = generation
        debug.spawn(human)
        self.assertEqual(tuple(spec.ident for spec in debug.specs(human)), preview)
        for perks in (first, preview):
            self.assertEqual((perks[0], perks[2], perks[3]), (248, 250, 181))
            self.assertEqual(len(set(perks)), 5)

    def test_debug_perks_reject_wrong_categories_and_repeated_passives(self):
        for config in ('42', '248,248', '-,-,-,181,181', '-,-,-,250', '-,999'):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, 'DEBUG_PERKS'):
                debug_perk_slots(config)

    def test_passive_and_forged_slots_do_not_dispatch(self):
        passive = next(a for a in CATALOG if a.invoke is None)
        bag = AbilityLoadouts('match')
        arena = SimpleNamespace(started=1., finished_at=0., time_stop=None)
        actor = SimpleNamespace(alive=True, consumables=(None, None, None, ConsumableState(passive.spec)))
        for slot in (False, -1, 3, 4, 0):
            self.assertFalse(bag.activate(arena, actor, slot, 1.))

    def test_ai_waits_for_an_available_time_branch(self):
        from unittest.mock import Mock
        from solbreaker.sense_leakage.abilities import TIME_STOP
        bag = AbilityLoadouts('match')
        clock = SimpleNamespace(ready=False, pending=None, entity=None, activate_vehicle=Mock())
        arena = SimpleNamespace(started=1., finished_at=0., time_stop=clock, _fire_active=lambda v: False)
        actor = SimpleNamespace(alive=True, entity_id=10, pose=SimpleNamespace(position=(1., 0., 1.)),
                                consumables=(None, None, None, ConsumableState(TIME_STOP)))
        for ready, pending, entity in ((False, None, None), (True, object(), None), (True, None, 11)):
            clock.ready, clock.pending, clock.entity = ready, pending, entity
            bag.think(arena, actor, actor, 1.)
        clock.activate_vehicle.assert_not_called()
        clock.ready, clock.pending, clock.entity = True, None, None
        from solbreaker.consumables import ConsumableSpec
        active = ConsumableState(ConsumableSpec('ordinary', 1, 1, 1., 10.))
        active.activate(1.)
        actor.consumables = (active, *actor.consumables[1:])
        for tick in range(60):
            bag.think(arena, actor, actor, 1. + tick / 60.)
        clock.activate_vehicle.assert_not_called()
        bag.think(arena, actor, actor, 2.)
        clock.activate_vehicle.assert_called_once_with(actor)

    def test_slot_zero_includes_new_items_and_pool_avoids_redundant_duplicates(self):
        from solbreaker.sense_leakage.abilities import PASSIVE_EXCLUSIONS

        bag = AbilityLoadouts('pool-audit')
        self.assertNotIn(26, bag.by_id)
        slot0, slot1, slot2 = set(), set(), set()
        for entity in range(180):
            actor = SimpleNamespace(entity_id=entity, generation=0, consumables=())
            bag.spawn(actor)
            ids = tuple(spec.ident for spec in bag.specs(actor))
            slot0.add(ids[0])
            slot1.add(ids[1])
            slot2.add(ids[2])
            passives = set(ids[3:])
            for group in PASSIVE_EXCLUSIONS:
                self.assertFalse(group <= passives, f'Redundant passives rolled together: {passives}')
        self.assertTrue({246, 247, 248} <= slot0)
        self.assertTrue({245, 252} <= slot1)
        self.assertTrue({251, 253} <= slot2)
