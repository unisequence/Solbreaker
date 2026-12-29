"""Remote-backed, offline-first News & Welcome Popup RSS feed for Blitz 11.22.

Fetches declarative JSON from https://solbreaker.dev/feed/news.json with a short
timeout and local disk cache, then renders the RSS 2.0 XML expected by Blitz's
native ``newsRssReader`` (``/news/<locale>/``) and ``welcomeScreenRssReader``
(``/popup-news/<locale>/``).
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from .build_info import LEGACY_SERVER_NAME, SERVER_NAME

DEFAULT_FEED_URL = 'https://solbreaker.dev/feed/news.json'
CACHE_TTL_SECONDS = 900.0
FETCH_TIMEOUT_SECONDS = 2.5
MAX_FEED_BYTES = 256 * 1024
MAX_ITEMS = 32

_NEWS_PATH_RE = re.compile(r'^/news/([A-Za-z0-9_-]{2,16})/?$')
_POPUP_PATH_RE = re.compile(r'^/popup-news/([A-Za-z0-9_-]{2,16})/?$')
_PORTAL_PATH_RE = re.compile(r'^/portal/(?:[A-Za-z0-9_-]{2,16}/)?([A-Za-z0-9_.-]{1,80})/?$')
_SAFE_ID_RE = re.compile(r'^[A-Za-z0-9_.-]{1,80}$')
_DISABLED_VALUES = frozenset(('0', 'off', 'false', 'none', 'disabled'))


def configure_news(config: dict, origin: str) -> None:
    """Route Blitz's news, welcome-popup RSS readers, and portal deeplinks to this local server."""
    names = set(config.get('Regions') or ())
    if names not in ({SERVER_NAME}, {LEGACY_SERVER_NAME}):
        raise ValueError('Expected the isolated Solbreaker region')
    region = config['Regions'][next(iter(names))]
    base = origin.rstrip('/')
    region['news'] = base + '/news/%s/'
    region['popupNews'] = base + '/popup-news/%s/'
    region['wotBlitzPortal'] = base + '/portal'


def _parse_dt(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    try:
        dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _pick_locale(value: object, locale: str) -> str:
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, dict):
        return ''
    loc = locale.lower().replace('_', '-')
    short = loc.split('-', 1)[0]
    for key in (loc, short, 'ru' if short in ('uk', 'be', 'kk') else 'en', 'en', 'ru'):
        picked = value.get(key)
        if isinstance(picked, str) and picked.strip():
            return picked.strip()
    for picked in value.values():
        if isinstance(picked, str) and picked.strip():
            return picked.strip()
    return ''


def _safe_url(raw: object) -> str:
    if not isinstance(raw, str):
        return ''
    text = raw.strip()
    if any(ch in text for ch in '\r\n'):
        return ''
    if text.startswith(('https://', 'http://', 'wotblitz://')) and len(text) <= 512:
        return text
    return ''


def sanitize_feed(raw_data: object) -> list[dict]:
    """Validate and normalize a declarative news.json payload."""
    if not isinstance(raw_data, dict):
        return []
    raw_items = raw_data.get('items')
    if not isinstance(raw_items, list):
        return []
    clean: list[dict] = []
    seen_ids: set[str] = set()
    for entry in raw_items[:MAX_ITEMS]:
        if not isinstance(entry, dict):
            continue
        item_id = str(entry.get('id') or '').strip()[:80]
        if not item_id or item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        title = entry.get('title')
        desc = entry.get('description')
        if not _pick_locale(title, 'en') and not _pick_locale(title, 'ru'):
            continue
        pub_dt = _parse_dt(entry.get('pub_date'))
        exp_dt = _parse_dt(entry.get('expires_at'))
        show_times = entry.get('show_times', 1)
        try:
            show_times = max(1, min(20, int(show_times)))
        except (TypeError, ValueError):
            show_times = 1
        clean.append({
            'id': item_id,
            'title': title if isinstance(title, (str, dict)) else '',
            'description': desc if isinstance(desc, (str, dict)) else '',
            'link': _safe_url(entry.get('link')),
            'image': _safe_url(entry.get('image')),
            'category': str(entry.get('category') or '').strip()[:64],
            'popup': bool(entry.get('popup', False)),
            'show_times': show_times,
            'pub_date': pub_dt.isoformat() if pub_dt else '',
            'expires_at': exp_dt.isoformat() if exp_dt else '',
        })
    return clean


DEFAULT_POPUP_LINK = 'wotblitz://storage'
DEFAULT_PORTAL_URL = 'https://solbreaker.dev'


def _popup_link(url: str, item_id: str) -> str:
    """Map an item link to a Blitz 11.22 DeepLinkingAgent-valid URL.

    Native ``wotblitz://`` and ``/blitz-client/`` links pass through unchanged.
    External ``http(s)://`` links wrap into ``wotblitz://portal/%25s/<id>``,
    which passes DeepLinkingAgent's ``^(\\S{0,})/(%s)/(\\S+)$`` validator and
    opens our local ``/portal/<locale>/<id>`` 302 redirect in the system browser.
    """
    if url and (url.startswith('wotblitz://') or '/blitz-client/' in url):
        return url
    if url and url.startswith(('https://', 'http://')) and _SAFE_ID_RE.fullmatch(item_id):
        return f'wotblitz://portal/%25s/{item_id}'
    return DEFAULT_POPUP_LINK


def render_rss(items: list[dict], locale: str, *, popup_only: bool = False, now: datetime | None = None) -> bytes:
    """Render normalized items into the exact RSS 2.0 XML expected by Blitz 11.22 RSSReader."""
    current = now or datetime.now(timezone.utc)
    lang = locale.lower().split('-', 1)[0].split('_', 1)[0] or 'en'
    rss = ET.Element('rss', {'version': '2.0'})
    channel = ET.SubElement(rss, 'channel')
    ET.SubElement(channel, 'title').text = (
        'The popup notifications channel' if popup_only else 'Solbreaker News'
    )
    ET.SubElement(channel, 'link').text = '' if popup_only else 'https://solbreaker.dev'
    ET.SubElement(channel, 'description').text = (
        'Pop-up notifications for Solbreaker' if popup_only else 'Solbreaker News'
    )
    ET.SubElement(channel, 'language').text = lang
    ET.SubElement(channel, 'lastBuildDate').text = format_datetime(current, usegmt=False)

    for entry in items:
        if popup_only and not entry.get('popup'):
            continue
        exp_dt = _parse_dt(entry.get('expires_at'))
        if exp_dt is not None and exp_dt <= current:
            continue
        pub_dt = _parse_dt(entry.get('pub_date'))
        if pub_dt is not None and pub_dt > current:
            continue
        title = _pick_locale(entry.get('title'), locale)
        if not title:
            continue
        desc = _pick_locale(entry.get('description'), locale)
        item_el = ET.SubElement(channel, 'item')
        ET.SubElement(item_el, 'title').text = title
        link = entry.get('link') or ''
        if popup_only:
            ET.SubElement(item_el, 'link').text = _popup_link(link, entry['id'])
        elif link:
            ET.SubElement(item_el, 'link').text = link
        ET.SubElement(item_el, 'description').text = desc
        ET.SubElement(item_el, 'guid').text = entry['id']
        ET.SubElement(item_el, 'pubDate').text = format_datetime(pub_dt or current, usegmt=False)
        if exp_dt is not None:
            ET.SubElement(item_el, 'expirationDate').text = format_datetime(exp_dt, usegmt=False)
        if popup_only:
            ET.SubElement(item_el, 'showTimes').text = str(entry.get('show_times', 1))
        if entry.get('category') and not popup_only:
            ET.SubElement(item_el, 'category').text = entry['category']
        if entry.get('image'):
            src_el = ET.SubElement(item_el, 'source')
            ET.SubElement(src_el, 'icon').text = entry['image']

    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(rss, encoding='utf-8')


class NewsFeed:
    """Offline-first cached feed fetcher backed by https://solbreaker.dev/feed/news.json."""

    def __init__(self, cache_path: Path | None = None, *, url: str | None = None,
                 ttl: float = CACHE_TTL_SECONDS, timeout: float = FETCH_TIMEOUT_SECONDS,
                 fetcher=None):
        env_url = os.environ.get('SOLBREAKER_NEWS_URL')
        if url is not None:
            self.url = url.strip()
        elif env_url is not None:
            self.url = '' if env_url.strip().lower() in _DISABLED_VALUES else env_url.strip()
        else:
            self.url = DEFAULT_FEED_URL
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.ttl = float(ttl)
        self.timeout = float(timeout)
        self._fetcher = fetcher
        self._lock = threading.Lock()
        self._items: list[dict] = self._load_disk_cache()
        self._fetched_at: float = 0.0

    def _load_disk_cache(self) -> list[dict]:
        if self.cache_path is None or not self.cache_path.is_file():
            return []
        try:
            raw = json.loads(self.cache_path.read_text(encoding='utf-8'))
            return sanitize_feed(raw)
        except (OSError, ValueError):
            return []

    def _save_disk_cache(self, items: list[dict]) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps({'format': 1, 'items': items}, ensure_ascii=False, indent=2) + '\n'
            tmp = self.cache_path.with_suffix('.tmp')
            tmp.write_text(payload, encoding='utf-8')
            tmp.replace(self.cache_path)
        except OSError:
            pass

    def _fetch_remote(self) -> list[dict] | None:
        if not self.url:
            return None
        if self._fetcher is not None:
            data = self._fetcher(self.url, self.timeout)
            return sanitize_feed(data)
        req = urllib.request.Request(
            self.url,
            headers={'User-Agent': 'Solbreaker-Server', 'Accept': 'application/json'},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read(MAX_FEED_BYTES + 1)
            if len(raw) > MAX_FEED_BYTES:
                return None
            return sanitize_feed(json.loads(raw.decode('utf-8')))
        except (OSError, urllib.error.URLError, ValueError):
            return None

    def items(self, *, force: bool = False) -> list[dict]:
        now = time.monotonic()
        with self._lock:
            if not force and self._fetched_at and (now - self._fetched_at) < self.ttl:
                return list(self._items)
            # Mark attempt timestamp before/after so offline servers don't block every request.
            fetched = self._fetch_remote()
            self._fetched_at = time.monotonic()
            if fetched is not None:
                self._items = fetched
                self._save_disk_cache(fetched)
            return list(self._items)

    def handle_http(self, method: str, path: str) -> tuple[int, bytes, str] | None:
        """Handle /news/<locale>/, /popup-news/<locale>/, and /api/news."""
        if method not in ('GET', 'HEAD'):
            return None
        if path == '/api/news':
            payload = json.dumps({'format': 1, 'items': self.items()}, ensure_ascii=False).encode('utf-8')
            return 200, payload, 'application/json; charset=utf-8'
        m_news = _NEWS_PATH_RE.fullmatch(path)
        if m_news:
            xml = render_rss(self.items(), m_news.group(1), popup_only=False)
            return 200, xml, 'application/rss+xml; charset=utf-8'
        m_popup = _POPUP_PATH_RE.fullmatch(path)
        if m_popup:
            xml = render_rss(self.items(), m_popup.group(1), popup_only=True)
            return 200, xml, 'application/rss+xml; charset=utf-8'
        return None

    def resolve_portal_redirect(self, method: str, path: str) -> str | None:
        """Resolve /portal/<locale>/<id> to the item's external http(s) URL."""
        if method not in ('GET', 'HEAD'):
            return None
        m = _PORTAL_PATH_RE.fullmatch(path)
        if not m:
            return None
        target_id = m.group(1)
        for entry in self.items():
            if entry.get('id') == target_id:
                link = entry.get('link') or ''
                if link.startswith(('https://', 'http://')):
                    return link
        return DEFAULT_PORTAL_URL
