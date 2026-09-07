# rssdigest

Build a compact Markdown digest from RSS and Atom feeds. The tool keeps a local SQLite ledger so repeated runs do not repeat items.

## Quick start

```sh
python -m rssdigest feeds.txt --since 24h --out digest.md
```

`feeds.txt` is one URL per line. Blank lines and lines starting with `#` are ignored.

A digest looks like this:

```markdown
# Feed digest (24h)

- [A practical guide to feed parsing](https://feed.test/guide)
  https://feed.test/rss | 2024-06-01 09:15 UTC
- [Release notes for parser 2.1](https://feed.test/releases/2.1)
  https://feed.test/notes | 2024-06-01 07:40 UTC
```

## Input file

Keep the feed list under version control and let the ledger stay local.

```text
# feeds.txt
https://feed.test/rss
https://feed.test/atom.xml
```

The CLI skips blank lines and comments. A missing or empty file exits with status 2.

## How it works

1. Read the feed list.
2. Fetch each URL with a short timeout.
3. Parse RSS 2.0 items and Atom entries with the standard library.
4. Drop entries older than the `--since` window when a date is available.
5. Store every accepted item key in SQLite and skip keys seen on earlier runs.
6. Sort the new items by publish time and write Markdown.

Failed feeds are reported on stderr and do not stop the remaining feeds.

## Options

| Flag | Default | Purpose |
| --- | --- | --- |
| `--since` | `24h` | Accepts `30m`, `24h`, or `7d`; must be positive. |
| `--db` | `.rssdigest.sqlite3` | SQLite ledger used for deduplication. |
| `--out` | `-` | Output path; `-` writes the digest to stdout. |
| `--timeout` | `15` | Per-feed network timeout in seconds. |

## Output format

Each accepted item becomes one Markdown list item and one metadata line:

```markdown
- [Title](https://feed.test/item)
  https://feed.test/rss | 2024-06-01 09:15 UTC
```

Entries without a date are included because feed date support varies. The final line records when the digest was generated.

## Development

Run the test suite with the standard library:

```sh
python -m unittest discover -s tests -v
```

The implementation uses only `argparse`, `pathlib`, `sqlite3`, `urllib`, `xml.etree`, and `unittest`.

## Limits

The parser handles common RSS 2.0 and Atom 1.0 feeds, not every extension. The ledger stores hashes, titles, links, sources, and timestamps; delete it to force a full re-read.

License: MIT.
