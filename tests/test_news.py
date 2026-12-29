"""Unit tests for solbreaker.news (remote JSON feed, offline cache, Blitz RSS XML)."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from solbreaker.build_info import LEGACY_SERVER_NAME
from solbreaker.news import NewsFeed, configure_news, render_rss, sanitize_feed


SAMPLE_FEED = {
    'format': 1,
    'items': [
        {
            'id': 'solbreaker-0.9.0',
            'pub_date': '2026-12-28T10:00:00Z',
            'expires_at': '2027-02-01T00:00:00Z',
            'popup': True,
            'show_times': 2,
            'link': 'https://solbreaker.dev',
            'image': 'https://solbreaker.dev/assets/shot-launcher.webp',
            'category': 'release',
            'title': {'ru': 'Solbreaker 0.9.0', 'en': 'Solbreaker 0.9.0 EN'},
            'description': {'ru': 'Магазин и Хранилище', 'en': 'Shop and Storage'},
        },
        {
            'id': 'solbreaker-news-only',
            'pub_date': '2026-12-27T10:00:00Z',
            'popup': False,
            'link': 'https://solbreaker.dev/#faq',
            'title': {'ru': 'Только в новостях', 'en': 'News only'},
            'description': {'ru': 'Подробности', 'en': 'Details'},
        },
        {
            'id': 'expired-promo',
            'pub_date': '2025-01-01T00:00:00Z',
            'expires_at': '2025-02-01T00:00:00Z',
            'popup': True,
            'title': {'ru': 'Просрочено', 'en': 'Expired'},
            'description': {'ru': 'Не должно попадать', 'en': 'Should be filtered'},
        },
    ],
}


class NewsTests(unittest.TestCase):
    def test_configure_news_routes_both_rss_endpoints(self):
        cfg = {'Regions': {LEGACY_SERVER_NAME: {}}}
        configure_news(cfg, 'http://127.0.0.1:18080')
        region = cfg['Regions'][LEGACY_SERVER_NAME]
        self.assertEqual(region['news'], 'http://127.0.0.1:18080/news/%s/')
        self.assertEqual(region['popupNews'], 'http://127.0.0.1:18080/popup-news/%s/')
        self.assertEqual(region['wotBlitzPortal'], 'http://127.0.0.1:18080/portal')

    def test_sanitize_strips_unsafe_urls_and_duplicates(self):
        items = sanitize_feed({
            'format': 1,
            'items': [
                {'id': 'a', 'title': 'Ok', 'link': 'javascript:alert(1)', 'image': 'file:///etc/passwd', 'show_times': 999},
                {'id': 'a', 'title': 'Duplicate'},
                {'id': '', 'title': 'No id'},
            ],
        })
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['link'], '')
        self.assertEqual(items[0]['image'], '')
        self.assertEqual(items[0]['show_times'], 20)

    def test_render_rss_separates_news_and_popup_and_skips_expired(self):
        items = sanitize_feed(SAMPLE_FEED)
        now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)

        news_xml = render_rss(items, 'ru', popup_only=False, now=now)
        root = ET.fromstring(news_xml)
        guids = [el.findtext('guid') for el in root.findall('./channel/item')]
        self.assertEqual(guids, ['solbreaker-0.9.0', 'solbreaker-news-only'])
        self.assertEqual(root.findtext('./channel/item/title'), 'Solbreaker 0.9.0')
        self.assertEqual(root.findtext('./channel/item/description'), 'Магазин и Хранилище')

        popup_xml = render_rss(items, 'en', popup_only=True, now=now)
        proot = ET.fromstring(popup_xml)
        pitems = proot.findall('./channel/item')
        self.assertEqual(len(pitems), 1)
        self.assertEqual(pitems[0].findtext('guid'), 'solbreaker-0.9.0')
        self.assertEqual(pitems[0].findtext('title'), 'Solbreaker 0.9.0 EN')
        self.assertEqual(pitems[0].findtext('showTimes'), '2')
        self.assertEqual(pitems[0].findtext('link'), 'wotblitz://portal/%25s/solbreaker-0.9.0')
        self.assertIn('+0000', pitems[0].findtext('pubDate'))
        self.assertIn('+0000', pitems[0].findtext('expirationDate'))
        self.assertEqual(pitems[0].findtext('source/icon'), 'https://solbreaker.dev/assets/shot-launcher.webp')
        self.assertEqual(proot.findtext('./channel/language'), 'en')

    def test_feed_caches_to_disk_and_survives_offline_restart(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / 'private' / 'news-cache.json'
            calls = []

            def ok_fetcher(url, timeout):
                calls.append(url)
                return SAMPLE_FEED

            feed = NewsFeed(cache, url='https://solbreaker.dev/feed/news.json', fetcher=ok_fetcher)
            status, body, mime = feed.handle_http('GET', '/news/ru/')
            self.assertEqual(status, 200)
            self.assertIn('rss+xml', mime)
            self.assertIn('Solbreaker 0.9.0', body.decode('utf-8'))
            self.assertTrue(cache.is_file())
            self.assertEqual(len(calls), 1)

            # Second instance offline (fetcher returns None / disabled URL) still serves disk cache
            offline = NewsFeed(cache, url='', fetcher=None)
            status2, body2, mime2 = offline.handle_http('GET', '/api/news')
            self.assertEqual(status2, 200)
            self.assertIn('application/json', mime2)
            parsed = json.loads(body2.decode('utf-8'))
            self.assertEqual(len(parsed['items']), 3)
            self.assertEqual(
                offline.resolve_portal_redirect('GET', '/portal/ru/solbreaker-0.9.0'),
                'https://solbreaker.dev',
            )
            self.assertEqual(
                offline.resolve_portal_redirect('GET', '/portal/ru/unknown-id'),
                'https://solbreaker.dev',
            )

    def test_render_rss_hides_future_pub_date_until_scheduled_time(self):
        items = sanitize_feed({
            'format': 1,
            'items': [{
                'id': 'scheduled-post',
                'pub_date': '2026-12-29T06:00:00Z',
                'popup': True,
                'title': {'ru': 'Утренний анонс'},
                'description': {'ru': 'Появится утром'},
            }],
        })
        before = datetime(2026, 12, 28, 23, 59, tzinfo=timezone.utc)
        after = datetime(2026, 12, 29, 6, 1, tzinfo=timezone.utc)
        self.assertEqual(ET.fromstring(render_rss(items, 'ru', now=before)).findall('./channel/item'), [])
        self.assertEqual(ET.fromstring(render_rss(items, 'ru', popup_only=True, now=before)).findall('./channel/item'), [])
        self.assertEqual(len(ET.fromstring(render_rss(items, 'ru', now=after)).findall('./channel/item')), 1)
        self.assertEqual(len(ET.fromstring(render_rss(items, 'ru', popup_only=True, now=after)).findall('./channel/item')), 1)


if __name__ == '__main__':
    unittest.main()
