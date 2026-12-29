"""Allocate native identifiers in national namespaces, including not-yet-installed packs."""
from __future__ import annotations

from collections import defaultdict
import hashlib
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .. import dvpl, packs
from . import extractor as ex


def _occupied(node):
    if node.tag == 'ids':
        return {child.tag: int(child.text) for child in node}
    return {child.tag: int(child.findtext('id')) for child in node if child.findtext('id')}


def _free(used, seed, start, end):
    width = end - start
    for i in range(width):
        ident = start + (seed + i) % width
        if ident not in used:
            return ident
    raise ValueError('No free native IDs in this nation')


def archives(directory):
    if directory is not None and Path(directory).is_dir():
        for path in sorted(Path(directory).glob('*.sbpack')):
            if path.is_file() and not path.is_symlink():
                yield packs.inspect_pack(path)


class Registry:
    def __init__(self, game, nation, recipe_bytes, *, pending=(), installed=None):
        self.game = game
        self.nation = nation
        self.clients = {game}
        if installed is not None:
            self.clients.add(installed)
        digest = hashlib.sha256(recipe_bytes).hexdigest()
        self.tag = 'SW_' + digest[:12]
        self.pack_id = 'workshop-' + digest[:12]
        self.root = f'{ex.VEHICLES}/{nation}'
        self.seed = int(digest[12:22], 16)
        self.patches = []
        self.rows = set()
        self.ids = {}
        self.reserved = defaultdict(list)
        self.owners = {}
        for manifest in pending:
            for patch in manifest.get('xml_patches', ()):
                rel = patch['target']
                if not rel.startswith(self.root + '/') or patch.get('parent', '.') not in ('.', 'ids'):
                    continue
                node = ET.fromstring(patch['xml'])
                ident = node.text if patch.get('parent') == 'ids' else node.findtext('id')
                if patch['tag'] != node.tag:
                    raise packs.PackError('Pending pack has an inconsistent XML tag')
                if ident and ident.strip().isdecimal():
                    self.reserved[rel].append((node.tag, int(ident), manifest['id']))
            for cell in manifest.get('tech_tree', ()):
                if cell['nation'] == nation and cell['tag'] != self.tag:
                    self.rows.add((cell['tier'], cell['row']))

    def tree_cell(self, tier):
        for game in self.clients:
            rel = f'Data/Configs/TechTree/{self.nation}_tree.yaml.dvpl'
            data = dvpl.read(ex.resource(game, rel)).decode('utf-8')
            for tag, level, row in re.findall(
                    r'(?m)^    ([\w-]+):\s+position:\s*\[\s*(\d+)\s*,\s*(\d+)\s*]', data):
                if tag != self.tag:
                    self.rows.add((int(level), int(row)))
        row = next(i for i in range(1, len(self.rows) + 2) if (tier, i) not in self.rows)
        return dict(nation=self.nation, tag=self.tag, tier=tier, row=row)

    def target(self, kind):
        tail = 'list' if kind == 'list' else 'components/' + kind
        return f'{self.root}/{tail}.xml.dvpl'

    def _installed_here(self, game):
        if game not in self.owners:
            # Only a previously installed copy of this assembly may own its native tag.
            path = f'{self.root}/{self.tag}.xml.dvpl'
            self.owners[game] = any(
                p['id'] == self.pack_id and path in p['created_files'] for p in packs.list_packs(game))
        return self.owners[game]

    def allocate(self, kind, tag):
        if kind not in self.ids:
            rel = self.target(kind)
            entries = list(self.reserved[rel])
            for game in self.clients:
                root = ET.fromstring(dvpl.read(ex.resource(game, rel)))
                occupied = _occupied(root if kind in ('list', 'shells') else root.find('ids'))
                entries.extend((name, value, game) for name, value in occupied.items())
            self.ids[kind] = entries
        entries = self.ids[kind]
        bounds = (1, 255) if kind == 'list' else (3000, 16000)
        matches = set()
        used = set()
        for name, ident, owner in entries:
            if name != tag:
                used.add(ident)
            elif owner == self.pack_id or isinstance(owner, Path) and self._installed_here(owner):
                matches.add(ident)
            else:
                raise packs.PackError(f'Native tag already in use: {tag}')
        if matches:
            if len(matches) > 1 or matches & used or not bounds[0] <= min(matches) < bounds[1]:
                raise packs.PackError(f'ID collision for {tag}')
            return matches.pop()
        ident = _free(used, self.seed, *bounds)
        entries.append((tag, ident, self.pack_id))
        return ident

    def add(self, kind, node, parent='.'):
        self.patches.append(dict(target=self.target(kind), tag=node.tag, parent=parent,
                                 xml=ET.tostring(node, encoding='unicode')))

    def component(self, kind, name):
        node = ET.Element(name)
        node.text = str(self.allocate(kind, name))
        self.add(kind, node, 'ids')
        return name
