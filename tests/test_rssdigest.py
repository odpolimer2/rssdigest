import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import rssdigest

RSS = b'''<?xml version='1.0'?>
<rss version='2.0'>
  <channel>
    <title>Example Feed</title>
    <item>
      <title>First post</title>
      <link>https://feed.test/first</link>
      <guid>post-1</guid>
      <pubDate>Sat, 01 Jun 2024 09:15:00 GMT</pubDate>
    </item>
  </channel>
</rss>
'''

ATOM = b'''<?xml version='1.0'?>
<feed xmlns='http://www.w3.org/2005/Atom'>
  <title>Atom Feed</title>
  <entry>
    <title>Atom post</title>
    <id>atom-1</id>
    <link href='https://feed.test/atom-post' rel='alternate'/>
    <updated>2024-06-01T08:00:00Z</updated>
  </entry>
</feed>
'''


class DurationTest(unittest.TestCase):
    def test_hours(self):
        self.assertEqual(rssdigest.parse_duration('24h'), timedelta(hours=24))

    def test_rejects_bad_unit(self):
        with self.assertRaises(ValueError):
            rssdigest.parse_duration('24')


class FeedParsingTest(unittest.TestCase):
    def test_rss_item(self):
        items = list(rssdigest.iter_entries(RSS, 'https://feed.test/rss'))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, 'First post')
        self.assertEqual(items[0].link, 'https://feed.test/first')
        self.assertEqual(items[0].published, datetime(2024, 6, 1, 9, 15, tzinfo=timezone.utc))

    def test_atom_entry(self):
        items = list(rssdigest.iter_entries(ATOM, 'https://feed.test/atom'))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, 'Atom post')
        self.assertEqual(items[0].link, 'https://feed.test/atom-post')


class LedgerTest(unittest.TestCase):
    def test_duplicate_key_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = rssdigest.open_db(str(Path(tmp) / 'seen.sqlite3'))
            item = rssdigest.Item('abc', 'Title', 'https://feed.test/1', 'https://feed.test/rss', None)
            self.assertTrue(rssdigest.remember(conn, item))
            self.assertFalse(rssdigest.remember(conn, item))
            conn.close()


class RenderTest(unittest.TestCase):
    def test_empty_digest(self):
        digest = rssdigest.render_digest([], '24h', datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc))
        self.assertIn('No new items.', digest)
        self.assertIn('Generated 2024-06-01 12:00 UTC.', digest)
