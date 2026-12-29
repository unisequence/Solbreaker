"""Loopback-only HTTP service. Only a fixed UI and explicitly referenced textures are exposed."""
from __future__ import annotations

from collections import OrderedDict
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
from pathlib import Path
import secrets
import threading
from urllib.parse import parse_qsl, urlsplit
import webbrowser
from zipfile import ZipFile

from . import builder, extractor
from .custom_mesh import CustomStore, MAX_IMPORT_BYTES, encode_webp, is_custom, preview_payload
from .recipe import MAX_RECIPE, PARTS, STATS, TRANSFORMS, export_recipe, fields, normalize, parse_json

STATIC = Path(__file__).with_name('static')
FILES = {'index.html': 'text/html', 'workshop.css': 'text/css',
         'editor.js': 'text/javascript', 'viewer.js': 'text/javascript'}
MAX_BODY = 6 << 20
MAX_IMPORT_BODY = (MAX_IMPORT_BYTES * 4 // 3) + 65536
LOG = logging.getLogger(__name__)


class WorkshopServer(ThreadingHTTPServer):
    """State is local to one launcher window. A build cannot race a second ID allocation."""
    allow_reuse_address = True

    def __init__(self, game_dir, packs_dir, *, port=18190, lab=None, language='ru'):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError('Port must be 0 … 65535')
        self.game_dir = extractor.game_root(game_dir)
        self.packs_dir = Path(packs_dir).expanduser().resolve()
        self.lab = builder.prepared_lab(lab)
        self.language = language
        self.token = secrets.token_urlsafe(32)
        self.textures = set()
        self.pending = {}
        self.meshes = OrderedDict()
        self.custom_meshes = CustomStore()
        self.assets = threading.Lock()
        self.build_lock = threading.Lock()
        self.closing = threading.Event()
        super().__init__(('127.0.0.1', port), WorkshopHandler)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server_port}/'

    def mesh(self, tank, role, variant):
        with self.assets:
            key = tank, role, variant
            if key not in self.meshes:
                item = extractor.part_mesh(self.game_dir, *key)
                for chunk in item['submeshes']:
                    for name in ('texture', 'normalMap', 'roughMap'):
                        if chunk.get(name):
                            self.textures.add(chunk[name])
                self.meshes[key] = json.dumps(item, separators=(',', ':'), allow_nan=False).encode()
                if len(self.meshes) > 16:
                    self.meshes.popitem(last=False)
            self.meshes.move_to_end(key)
            return self.meshes[key]

    def server_close(self):
        self.closing.set()
        super().server_close()
        # A concurrent pack install must finish its transactional publish before the app exits.
        with self.build_lock:
            self.pending.clear()


class WorkshopHandler(BaseHTTPRequestHandler):
    server: WorkshopServer
    server_version = 'Solbreaker'
    sys_version = ''
    timeout = 15

    def log_message(self, fmt, *args):
        LOG.debug(fmt, *args)

    def send_data(self, data, mime, status=200, **headers):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data: blob:; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for k, v in headers.items():
            self.send_header(k.replace('_', '-'), v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, data, status=200):
        self.send_data(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(),
                       'application/json; charset=utf-8', status)

    def fail(self, status, message):
        self.send_json({'error': message}, status)

    def _local(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get_all('Host') != [host]:
            return False
        origins = self.headers.get_all('Origin', [])
        return (origins in ([], ['http://' + host])
                and self.headers.get('Sec-Fetch-Site', 'none') in ('none', 'same-origin'))

    def _handle(self, post):
        try:
            if not self._local():
                return self.fail(403, 'Use the local workshop URL')
            if self.server.closing.is_set():
                return self.fail(503, 'Workshop closing')
            route = urlsplit(self.path)
            if route.scheme or route.netloc or route.fragment or len(self.path) > 1024:
                return self.fail(400, 'Invalid request path')
            query = parse_qsl(route.query, keep_blank_values=True, strict_parsing=True,
                              errors='strict', max_num_fields=4)
            if len(dict(query)) != len(query):
                raise ValueError('Duplicate query field')
            if post:
                if query or route.path not in ('/api/build', '/api/recipe', '/api/import_mesh'):
                    return self.fail(404, 'Unknown endpoint')
                return self._post(route.path)
            self._get(route.path, dict(query))
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (FileNotFoundError, NotADirectoryError):
            self.fail(404, 'Resource missing from the selected client')
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
            message = str(error) if isinstance(error, ValueError) else 'Invalid data or unsupported donor'
            self.fail(400, message[:230])
        except PermissionError:
            self.fail(403, 'No permission to use this directory')
        except Exception:
            LOG.exception('Workshop operation failed')
            self.fail(500, 'Build failed. Check the launcher log and the selected client.')

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)

    def _get(self, path, query):
        app = self.server
        name = 'index.html' if path == '/' else path[1:]
        if not query and name in FILES:
            return self.send_data((STATIC / name).read_bytes(), FILES[name] + '; charset=utf-8')
        if not query and path == '/api/session':
            return self.send_json(dict(token=app.token, language=app.language, install=app.lab is not None,
                                       stats=STATS, transforms=TRANSFORMS))
        if not query and path == '/api/tanks':
            tanks = extractor.list_tanks(app.game_dir)
            return self.send_json({'count': len(tanks), 'tanks': tanks})
        if path == '/api/texture':
            rel = query.get('path', '')
            if set(query) != {'path'}:
                return self.fail(400, 'Unknown texture reference')
            if is_custom(rel):
                cm = app.custom_meshes.get(rel)
                if cm is None:
                    return self.fail(400, 'Unknown custom texture')
                return self.send_data(encode_webp(cm), 'image/webp')
            if rel not in app.textures:
                return self.fail(400, 'Unknown texture reference')
            return self.send_data(extractor.decode_texture_webp(app.game_dir, rel), 'image/webp')
        if path in ('/api/stats', '/api/mesh', '/api/portrait'):
            tank = query.get('tank')
            if is_custom(tank):
                cm = app.custom_meshes.get(tank)
                if cm is None:
                    return self.fail(400, 'Unknown custom model')
                if path == '/api/portrait':
                    fields(query, {'tank'}, 'query')
                    return self.send_data(encode_webp(cm), 'image/webp')
                if path == '/api/mesh':
                    fields(query, {'tank', 'part', 'variant'}, 'query')
                    return self.send_json(preview_payload(cm))
                return self.fail(400, 'Unknown tank')
            if not any(row['id'] == tank for row in extractor.list_tanks(app.game_dir)):
                return self.fail(400, 'Unknown tank')
            if path == '/api/portrait':
                fields(query, {'tank'}, 'query')
                return self.send_data(extractor.portrait(app.game_dir, tank), 'image/webp')
            if path == '/api/stats':
                fields(query, {'tank'}, 'query')
                return self.send_json(extractor.get_tank_stats(app.game_dir, *tank.split('/')))
            fields(query, {'tank', 'part', 'variant'}, 'query')
            role, variant = query.get('part'), query.get('variant', '0')
            if role not in PARTS or not variant.isascii() or not variant.isdecimal() or len(variant) > 2:
                return self.fail(400, 'Invalid part or variant')
            return self.send_data(app.mesh(tank, role, int(variant)), 'application/json; charset=utf-8')
        self.fail(404, 'Not found')

    def _post(self, path):
        app = self.server
        if self.headers.get_all('X-Workshop-Token') != [app.token]:
            return self.fail(403, 'Reload the workshop page')
        if self.headers.get_content_type() != 'application/json':
            return self.fail(415, 'Expected application/json')
        lengths = self.headers.get_all('Content-Length', [])
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                or len(lengths[0]) > 9 or 'Transfer-Encoding' in self.headers):
            return self.fail(400, 'Invalid body length')
        size = int(lengths[0])
        limit = MAX_RECIPE if path == '/api/recipe' else (MAX_IMPORT_BODY if path == '/api/import_mesh' else MAX_BODY)
        if size > limit:
            return self.fail(413, 'Request too large')
        raw = self.rfile.read(size)
        if len(raw) != size:
            return self.fail(400, 'Incomplete request')
        body = parse_json(raw)
        if path == '/api/import_mesh':
            fields(body, {'name', 'data'}, 'import_mesh')
            name = body.get('name')
            data_b64 = body.get('data')
            if not isinstance(name, str) or not isinstance(data_b64, str):
                raise ValueError('Expected name and base64 data')
            try:
                raw_model = base64.b64decode(data_b64, validate=True)
            except ValueError as exc:
                raise ValueError('Invalid base64 model data') from exc
            cm = app.custom_meshes.put(raw_model, name)
            return self.send_json({'id': cm.key, 'name': cm.name, 'mesh': preview_payload(cm)})
        if path == '/api/recipe':
            validated = normalize(body)
            builder.validate_donors(app.game_dir, validated, custom_meshes=app.custom_meshes.snapshot())
            for role in PARTS:
                spec = validated[role]
                extractor.choose(app.game_dir, spec['tank'], role, spec['variant'])
            for spec in validated['extras']:
                if not is_custom(spec['tank']):
                    extractor.choose(app.game_dir, spec['tank'], spec['part'], spec['variant'])
            return self.send_data(export_recipe(validated), 'application/json; charset=utf-8')
        fields(body, {'recipe', 'icon', 'hudIcon', 'install'}, 'build')
        if type(body.get('install', False)) is not bool:
            raise ValueError('install must be boolean')
        for name in ('icon', 'hudIcon'):
            if name in body and not isinstance(body[name], str):
                raise ValueError('Expected PNG data URL')
        document = normalize(body.get('recipe'))
        if not app.build_lock.acquire(blocking=False):
            return self.fail(409, 'Another build is running')
        try:
            if app.closing.is_set():
                return self.fail(503, 'Workshop closing')
            args = dict(icon=body.get('icon'), hud_icon=body.get('hudIcon'),
                        pending=app.pending.values(), custom_meshes=app.custom_meshes.snapshot())
            if body.get('install'):
                target = builder.publish(app.game_dir, app.packs_dir, document, lab=app.lab, **args)
                return self.send_json(dict(file=target.name, installed=app.lab is not None))
            filename, data = builder.build_sbpack(app.game_dir, document, packs_dir=app.packs_dir,
                                                   installed=app.lab / 'client' if app.lab else None, **args)
            with ZipFile(io.BytesIO(data)) as archive:
                manifest = json.loads(archive.read('manifest.json'))
                app.pending[filename] = {k: manifest[k] for k in ('id', 'xml_patches', 'tech_tree')}
        finally:
            app.build_lock.release()
        self.send_data(data, 'application/octet-stream',
                       Content_Disposition=f'attachment; filename="{filename}"')


def locations(settings, *, game=None, packs=None, lab=None):
    """Explicit CLI locations never install into an unrelated configured client."""
    if lab is None and game is None and settings.client.strip():
        candidate = Path(settings.client).expanduser()
        if (candidate / 'manifest.json').is_file():
            lab = candidate
    if lab is not None:
        lab = builder.prepared_lab(lab)
    if game is None:
        source = Path(settings.game).expanduser() if settings.game.strip() else None
        if source and (source / extractor.VEHICLES).is_dir():
            game = source
        elif lab:
            game = lab / 'client'
        else:
            raise ValueError('Select a Blitz client with --game or in launcher settings')
    if packs is None:
        packs = settings.workshop_packs.strip() or (lab or Path(settings.client).expanduser()).parent / 'packs'
    return extractor.game_root(game), Path(packs).expanduser().resolve(), lab


class Workshop:
    """One HTTP listener for the life of a launcher workspace."""

    def __init__(self, game, packs, lab=None, *, language='ru', port=0):
        self.server = WorkshopServer(game, packs, lab=lab, language=language, port=port)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.1,),
                                       name='Solbreaker workshop', daemon=True)
        try:
            self.thread.start()
        except BaseException:
            self.server.server_close()
            raise

    def close(self):
        if not self.server.closing.is_set():
            self.server.closing.set()
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()

    @property
    def url(self):
        return self.server.url

    @property
    def paths(self):
        return self.server.game_dir, self.server.packs_dir, self.server.lab


def run(args):
    from ..management import Settings

    settings = Settings.load(args.config)
    paths = locations(settings, game=args.game, packs=args.packs, lab=args.lab)
    workshop = Workshop(*paths, language=settings.gui_language, port=args.port)
    try:
        print(f'Solbreaker 3D workshop  {workshop.url}\nPacks  {paths[1]}', flush=True)
        if not args.no_browser:
            webbrowser.open(workshop.url)
        while workshop.thread.is_alive():
            workshop.thread.join(.5)
    finally:
        workshop.close()
