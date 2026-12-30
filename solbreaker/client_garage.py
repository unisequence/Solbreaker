"""Client catalog overrides for the local sandbox's hangar."""
from xml.etree import ElementTree as ET

from . import dvpl


WAR_DUCK = 'XML/item_defs/vehicles/other/Oth10_WarDuck.xml.dvpl'
CAMOUFLAGES = 'XML/item_defs/vehicles/common/camouflages.xml.dvpl'


def _duck_tree(root):
    # The upgrades screen traverses unlock edges. Ownership alone only
    # displays the stock item in the original event vehicle definition.
    guns = root.find('turrets0/Turret_1_WarDuck/guns')
    if guns is None or [gun.tag for gun in guns] != [f'_Duck_Watergun_{i}' for i in (1, 2, 3)]:
        raise ValueError('Unsupported War Duck module layout')
    for previous, following in zip(guns, guns[1:]):
        if any((node.text or '').strip() == following.tag for node in previous.findall('unlocks/gun')):
            continue
        unlocks = previous.find('unlocks')
        if unlocks is None:
            unlocks = ET.SubElement(previous, 'unlocks')
        edge = ET.SubElement(unlocks, 'gun')
        edge.text = following.tag
        ET.SubElement(edge, 'cost').text = '0'


def _seasonal_shop(root):
    # Native slot filtering happens before cmd112. Advertise the same
    # seasons the sandbox accepts without changing vehicle restrictions.
    for paint in root.findall('camouflages/*'):
        if (paint.findtext('script') == 'Camouflage' and paint.findtext('group') == 'standard'
                and paint.findtext('notInShop') == 'false'
                and paint.findtext('kind') in ('winter', 'summer', 'desert')):
            paint.find('kind').text = 'desert summer winter'
            description = paint.find('description')
            if description is not None:
                description.text = '#vehicle_customization:Camouflage/Universal/Descr'


def patches(data, fallback=None):
    result = {}
    for relative, edit in ((WAR_DUCK, _duck_tree), (CAMOUFLAGES, _seasonal_shop)):
        path = data / relative
        if not path.is_file() and fallback is not None:
            path = fallback / relative
        if path.is_file():
            root = ET.fromstring(dvpl.read(path))
            edit(root)
            result[relative] = dvpl.encode(ET.tostring(root, encoding='utf-8'))
    return result
