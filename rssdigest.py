'''Build compact Markdown digests from RSS and Atom feeds.'''
from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree

ATOM_NS = '{http://www.w3.org/2005/Atom}'
DURATION_RE = re.compile(r'^(\d+)([mhd])$')


@dataclass(frozen=True)
class Item:
    key: str
    title: str
    link: str
    source: str
    published: datetime | None


def parse_duration(value: str) -> timedelta:
    match = DURATION_RE.match(value.strip().lower())
    if not match:
        raise ValueError('duration must look like 30m, 24h, or 7d')
    amount = int(match.group(1))
    unit = match.group(2)
    if amount <= 0:
        raise ValueError('duration must be positive')
    seconds = {'m': 60, 'h': 3600, 'd': 86400}[unit]
    return timedelta(seconds=amount * seconds)


def load_feed_urls(path: Path) -> list[str]:
    urls = []
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if line and not line.startswith('#'):
            urls.append(line)
    return urls


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def text_of(node: ElementTree.Element, path: str) -> str:
    found = node.find(path)
    return (found.text or '').strip() if found is not None else ''


def atom_link(entry: ElementTree.Element) -> str:
    fallback = ''
    for link in entry.findall(f'{ATOM_NS}link'):
        href = link.attrib.get('href', '').strip()
        if not href:
            continue
        if link.attrib.get('rel', 'alternate') == 'alternate':
            return href
        fallback = fallback or href
    return fallback


def item_key(source: str, title: str, link: str, published: datetime | None, guid: str = '') -> str:
    stamp = published.isoformat() if published else ''
    raw = guid or link or '|'.join((source, title, stamp))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def iter_entries(data: bytes, source: str):
    root = ElementTree.fromstring(data)
    if root.tag == f'{ATOM_NS}feed':
        for entry in root.findall(f'{ATOM_NS}entry'):
            title = text_of(entry, f'{ATOM_NS}title') or '(untitled)'
            link = atom_link(entry)
            guid = text_of(entry, f'{ATOM_NS}id')
            published = parse_date(text_of(entry, f'{ATOM_NS}published') or text_of(entry, f'{ATOM_NS}updated'))
            yield Item(item_key(source, title, link, published, guid), title, link, source, published)
        return
    channel = root.find('channel')
    if channel is None:
        raise ValueError('feed has no channel')
    for entry in channel.findall('item'):
        title = text_of(entry, 'title') or '(untitled)'
        link = text_of(entry, 'link')
        guid = text_of(entry, 'guid')
        published = parse_date(text_of(entry, 'pubDate'))
        yield Item(item_key(source, title, link, published, guid), title, link, source, published)


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute(
        'CREATE TABLE IF NOT EXISTS seen ('
        'key TEXT PRIMARY KEY, title TEXT NOT NULL, link TEXT NOT NULL, '
        'source TEXT NOT NULL, published TEXT, first_seen TEXT NOT NULL)'
    )
    return conn


def remember(conn: sqlite3.Connection, item: Item) -> bool:
    cursor = conn.execute(
        'INSERT OR IGNORE INTO seen(key, title, link, source, published, first_seen) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (
            item.key,
            item.title,
            item.link,
            item.source,
            item.published.isoformat() if item.published else None,
            datetime.now(timezone.utc).isoformat(timespec='seconds'),
        ),
    )
    return cursor.rowcount == 1


def fetch(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': 'rssdigest/0.1'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def render_digest(items: list[Item], window: str, generated: datetime) -> str:
    generated_stamp = generated.strftime('%Y-%m-%d %H:%M UTC')
    lines = [f'# Feed digest ({window})', '']
    if not items:
        lines.append('No new items.')
        lines.append('')
        lines.append(f'Generated {generated_stamp}.')
        return '\n'.join(lines) + '\n'
    floor = datetime.min.replace(tzinfo=timezone.utc)
    for item in sorted(items, key=lambda entry: (entry.published or floor, entry.title), reverse=True):
        stamp = item.published.strftime('%Y-%m-%d %H:%M UTC') if item.published else 'undated'
        lines.append(f'- [{item.title}]({item.link})')
        lines.append(f'  {item.source} | {stamp}')
    lines.append('')
    lines.append(f'Generated {generated_stamp}.')
    return '\n'.join(lines) + '\n'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='rssdigest', description='Build a Markdown digest from RSS and Atom feeds.')
    parser.add_argument('feeds', type=Path, help='file with one feed URL per line')
    parser.add_argument('--since', default='24h', help='time window such as 90m, 24h, or 7d')
    parser.add_argument('--db', default='.rssdigest.sqlite3', help='SQLite ledger path')
    parser.add_argument('--out', default='-', help='Markdown output path, or - for stdout')
    parser.add_argument('--timeout', type=float, default=15.0, help='network timeout in seconds')
    args = parser.parse_args(argv)
    try:
        window = parse_duration(args.since)
    except ValueError as exc:
        parser.error(str(exc))
    since = datetime.now(timezone.utc) - window
    try:
        urls = load_feed_urls(args.feeds)
    except OSError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    if not urls:
        print('error: feeds file is empty', file=sys.stderr)
        return 2
    conn = open_db(args.db)
    found: list[Item] = []
    try:
        for url in urls:
            try:
                data = fetch(url, args.timeout)
            except Exception as exc:
                print(f'warn: {url}: {exc}', file=sys.stderr)
                continue
            try:
                entries = list(iter_entries(data, url))
            except (ElementTree.ParseError, ValueError) as exc:
                print(f'warn: {url}: {exc}', file=sys.stderr)
                continue
            for item in entries:
                if item.published is not None and item.published < since:
                    continue
                if remember(conn, item):
                    found.append(item)
        conn.commit()
    finally:
        conn.close()
    digest = render_digest(found, args.since, datetime.now(timezone.utc))
    if args.out == '-':
        sys.stdout.write(digest)
    else:
        Path(args.out).write_text(digest, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
