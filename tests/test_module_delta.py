"""Only publish the research table when a module install changes it."""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from solbreaker.base import BaseEndpoint
from solbreaker.progression import item_cd


class ModuleDeltaTests(unittest.TestCase):
    def test_swap_and_research(self):
        module = SimpleNamespace(slot='gun', ident=103, tag='test')
        target = item_cd(module.slot, module.ident, 7)
        paired = item_cd('turret', 141, 7)
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.server = Mock()
        endpoint.native_rooms = Mock()
        endpoint.require_vehicle_available = Mock()
        endpoint.progression_catalog = {'rev': 13}
        endpoint.progression = Mock()
        endpoint.progression.resolve_type.return_value = SimpleNamespace(nation_id=7, modules=[module])
        client = SimpleNamespace(phase='account', account_created=True, arena_id=0,
                                 account_id=1, account_revision=80)
        for before, after, pair, changed in (
                ([target], [target], 0, False),
                ([], [target], 0, True),
                ([target], [target, paired], paired, True)):
            with self.subTest(before=before, after=after):
                endpoint.progression.prepare.return_value = {
                    'vehicles': [{'id': 643, 'type_cd': 123}], 'researched': before}
                endpoint.progression.research_and_install.return_value = {'researched': after}
                endpoint.progression_update = Mock(return_value=b'')
                body = struct.pack('<HHB4i', 241, 308, 4, 13, target, 643, pair)
                endpoint.module_purchase(client, 147, body, 241)
                endpoint.progression_update.assert_called_once_with(
                    client, vehicle_ids=(643,), include_unlocks=changed)
