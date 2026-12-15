"""The local shop and module tree must expose server-supported choices."""
import unittest
from xml.etree import ElementTree as ET

from solbreaker.client_garage import _duck_tree, _seasonal_shop


class GarageCatalogTests(unittest.TestCase):
    def test_duck_upgrades_are_reachable_once_after_refresh(self):
        vehicle = ET.fromstring('''<root><turrets0><Turret_1_WarDuck><guns>
            <_Duck_Watergun_1>shared<maxAmmo>250</maxAmmo></_Duck_Watergun_1>
            <_Duck_Watergun_2/><_Duck_Watergun_3/>
            </guns></Turret_1_WarDuck></turrets0></root>''')
        _duck_tree(vehicle)
        _duck_tree(vehicle)
        guns = vehicle.find('turrets0/Turret_1_WarDuck/guns')
        self.assertEqual([(gun.tag, edge.text, edge.findtext('cost'))
                          for gun in guns for edge in gun.findall('unlocks/gun')],
                         [('_Duck_Watergun_1', '_Duck_Watergun_2', '0'),
                          ('_Duck_Watergun_2', '_Duck_Watergun_3', '0')])
        self.assertEqual(guns[0].text, 'shared')
        self.assertEqual(guns[0].findtext('maxAmmo'), '250')

    def test_shop_keeps_vehicle_filters_and_hidden_or_attachment_items(self):
        root = ET.fromstring('<root><camouflages/></root>')
        for tag, kind, hidden in [('sand', 'desert', 'false'), ('hidden', 'winter', 'true'),
                                  ('prop', 'customization', 'false')]:
            root[0].append(ET.fromstring(f'''<{tag}><script>Camouflage</script>
                <group>standard</group><kind>{kind}</kind><notInShop>{hidden}</notInShop>
                <description>original</description><vehicleFilter><exclude><nations>uk</nations>
                </exclude></vehicleFilter></{tag}>'''))
        _seasonal_shop(root)
        _seasonal_shop(root)
        self.assertEqual([paint.findtext('kind') for paint in root[0]],
                         ['desert summer winter', 'winter', 'customization'])
        self.assertEqual(root[0][0].findtext('vehicleFilter/exclude/nations'), 'uk')
        self.assertEqual(root[0][0].findtext('description'),
                         '#vehicle_customization:Camouflage/Universal/Descr')
        self.assertEqual(root[0][1].findtext('description'), 'original')
