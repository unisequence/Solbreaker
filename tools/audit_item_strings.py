"""Audit item localization in stock, generated and optional installed clients."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import yaml

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from solbreaker import client_ui, dvpl
from solbreaker.sense_leakage.abilities import CATALOG, DEMO_ABILITY


def item_references(game):
    """Read the actual catalogs, including disabled prototypes and hidden mode abilities."""
    root = Path(game)/'Data/XML/item_defs/vehicles/common'
    files = [root/'optional_devices.xml.dvpl']
    for kind in ('consumables', 'provisions'):
        directory = root/kind
        listing = directory/'list.xml.dvpl'
        declared = {item.attrib['path']+'.dvpl' for item in ET.fromstring(dvpl.read(listing)).findall('items')}
        present = {path.name for path in directory.glob('*.xml.dvpl') if path != listing}
        if not declared or declared - present:
            raise ValueError(f'Incomplete {kind} catalog: {sorted(declared - present)}')
        files.extend(directory/name for name in sorted(present))
    refs = defaultdict(list)
    for path in files:
        for item in ET.fromstring(dvpl.read(path)):
            if item.tag == 'nextAvailableId':
                continue
            fields = [('userString', item.findtext('userString')), ('description', item.findtext('description'))]
            fields.extend(('descrParam/name', param.findtext('name')) for param in item.iter('descrParam'))
            for field, key in fields:
                source = f'{path.relative_to(root).as_posix()}:{item.tag}/{field}'
                if not key or not key.strip():
                    raise ValueError(f'Missing localization reference at {source}')
                refs[key.strip()].append(source)
    return dict(refs)


def sense_references():
    keys = {ability.name_key for ability in (*CATALOG, DEMO_ABILITY)}
    keys.update(f'Local/Sense/Draw/Description/{ident}' for ident in client_ui.SENSE_DRAW_DESCRIPTIONS)
    keys.update(f'Local/Sense/Draw/{key}' for key in client_ui.SENSE_DRAW_STRINGS)
    return keys


def result_references():
    reasons = ['timeout', 'technical', 'failure', 'base_Win', 'base_Lose']
    reasons.extend(f'{kind}_{outcome}' for kind in ('extermination', 'MaxScore', 'BiggerScore')
                   for outcome in ('Win', 'Lose', 'Tie'))
    return {'#battle_results:Reason_' + reason for reason in reasons}


def missing(document, keys):
    return sorted(key for key in keys if not isinstance(document.get(key), str)
                  or document[key].strip() in ('', key, key.removeprefix('#')))


def audit(game, client=None):
    """Paths point to game roots containing Data/. Only read original resources."""
    refs = item_references(game)
    keys = set(refs) | sense_references() | result_references()
    # A pack may add a new item and its translation only to the client.
    # Such labels do not belong in the simulated stock patch.
    installed_keys = keys.union(item_references(client)) if client else keys
    sources = [source for rows in refs.values() for source in rows]
    result = dict(xml_items=sum(source.endswith('/userString') for source in sources),
                  xml_references=len(sources), xml_keys=len(refs),
                  all_keys=len(keys), locales={})
    if client:
        result['installed_keys'] = len(installed_keys)
    for locale in ('en', 'ru'):
        relative = f'Strings/{locale}.yaml.dvpl'
        source = Path(game)/'Data'/relative
        original = yaml.load(dvpl.read(source), Loader=client_ui._StringsLoader)
        patched = yaml.load(dvpl.decode(client_ui.patched_strings(source, relative)),
                            Loader=client_ui._StringsLoader)
        row = dict(stock_missing=missing(original, refs),
                   stock_results_missing=missing(original, result_references()),
                   patched_missing=missing(patched, keys))
        if client:
            installed = yaml.load(dvpl.read(Path(client)/'Data'/relative), Loader=client_ui._StringsLoader)
            row['installed_missing'] = missing(installed, installed_keys)
        result['locales'][locale] = row
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True, help='Stock game directory containing Data/')
    parser.add_argument('--client', type=Path, help='Also check a prepared client directory containing Data/')
    args = parser.parse_args()
    result = audit(args.game, args.client)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(any(row['patched_missing'] or row.get('installed_missing') for row in result['locales'].values()))


if __name__ == '__main__':
    raise SystemExit(main())
