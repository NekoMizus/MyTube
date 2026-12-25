"""Bounded streaming import of the YouNiverse English-language dataset."""

from contextlib import ExitStack, closing
import csv
from datetime import datetime, timezone
import gzip
from itertools import islice
import json
from pathlib import Path
import random
import re
from time import monotonic, sleep

import click
from flask import abort, current_app, g
import requests

from .accounts import FormError, database, transaction
from .catalog import CHANNEL_ID, number, text
from .downloader import check_response, pace_request
from .events import record
from .jobs import report_progress
from .links import watch_link
from .sources import YOUTUBE_ID, remote_thumbnail

ZENODO = "https://zenodo.org/records/4650046/files/"
FILES = {"channels": "df_channels_en.tsv.gz", "videos": "yt_metadata_en.jsonl.gz"}
BATCH = 1000
PAGE = 240


def request_import(dataset, limit, entire, queue):
    if (not isinstance(dataset, str) or dataset not in FILES or type(limit) is not int
            or not 0 <= limit <= 100_000_000 or not isinstance(entire, bool)):
        abort(400)
    if limit == 0 and not entire:
        raise FormError("Confirm the full dataset import or set a positive row limit.")
    return queue("youniverse", dataset=dataset, limit=limit)


def init_youniverse(app):
    with app.app_context():
        db = database()
        # FTS5 is optional in SQLite distributions.
        app.extensions["seed_fts"] = bool(db.execute(
            "SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0])
        with transaction() as db:
            # A database can move between SQLite builds. The versioned trigger
            # marks an index that includes rows imported before FTS was available.
            db.execute("DROP TRIGGER IF EXISTS index_seed")
            if not app.extensions["seed_fts"]:
                db.execute("DROP TRIGGER IF EXISTS index_seed_v2")
            elif db.execute("""
                SELECT count(*) FROM sqlite_master WHERE (type = 'trigger' AND name = 'index_seed_v2')
                    OR (type = 'table' AND name = 'seed_search')
            """).fetchone()[0] != 2:
                db.execute("DROP TRIGGER IF EXISTS index_seed_v2")
                db.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS seed_search USING fts5(title, topic, content='seed_videos')
                """)
                db.execute("INSERT INTO seed_search(seed_search) VALUES ('rebuild')")
                db.execute("""
                    CREATE TRIGGER index_seed_v2 AFTER INSERT ON seed_videos BEGIN
                        INSERT INTO seed_search(rowid, title, topic) VALUES (new.rowid, new.title, new.topic);
                    END
                """)

    @app.cli.command("import-youniverse")
    @click.argument("dataset", type=click.Choice(list(FILES)))
    @click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option("--limit", type=click.IntRange(min=0), default=0, help="Maximum input rows, zero for all.")
    def local(dataset, path, limit):
        """Import local YouNiverse channel TSV or video JSONL, optionally gzipped."""
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as stream:
            click.echo(json.dumps(import_rows(dataset, stream, limit)))


def lines(stream):
    while line := stream.readline(1_048_577):
        if len(line) > 1_048_576:
            raise ValueError("YouNiverse line exceeds 1 MiB")
        yield line.decode("utf-8-sig")


def channel_row(row):
    key = row.get("channel") or ""
    if CHANNEL_ID.fullmatch(key) and row.get("name_cc"):
        subscribers = row.get("subscribers_cc", "")
        return key, row["name_cc"], number(int(subscribers)) if subscribers.isdecimal() else None


def video_row(line):
    data = json.loads(line)
    if not isinstance(data, dict):
        return None
    key = text(data.get("display_id")) or ""
    channel = text(data.get("channel_id")) or ""
    if not YOUTUBE_ID.fullmatch(key) or not CHANNEL_ID.fullmatch(channel) or not text(data.get("title")):
        return None
    date = text(data.get("upload_date")) or ""
    try:
        timestamp = int(datetime.fromisoformat(date[:10]).replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        timestamp = None
    tags = [tag.strip() for tag in (text(data.get("tags")) or "").split(",") if tag.strip()]
    return (key, channel, data["title"], text(data.get("categories")), number(data.get("duration")),
            timestamp, number(data.get("view_count")), number(data.get("like_count")),
            json.dumps(tags, ensure_ascii=False), text(data.get("description")))


def import_rows(dataset, stream, limit=0):
    """Commit independent chunks. Replaying a partial import leaves existing records intact."""
    if dataset == "channels":
        rows = csv.DictReader(lines(stream), delimiter="\t")
        convert = channel_row
        insert = "INSERT OR IGNORE INTO seed_channels (id, name, subscribers) VALUES (?, ?, ?)"
    elif dataset == "videos":
        rows = lines(stream)
        convert = video_row
        insert = """
            INSERT OR IGNORE INTO seed_videos
                (id, channel_id, title, topic, duration, timestamp, view_count, like_count, tags, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
    else:
        raise ValueError("Unknown dataset")
    processed = inserted = invalid = 0
    bounded = islice(rows, limit or None)
    while batch := list(islice(bounded, BATCH)):
        valid = []
        for row in batch:
            try:
                record_data = convert(row)
            except (ValueError, OverflowError, RecursionError):
                record_data = None
            if record_data:
                valid.append(record_data)
        if valid:
            with transaction() as db:
                inserted += db.executemany(insert, valid).rowcount
        processed += len(batch)
        invalid += len(batch) - len(valid)
        report_progress("Importing rows", completed=processed, total=limit or None)
        if processed % 100000 == 0:
            record("download", f"YouNiverse {dataset}", detail=f"{processed:,} rows processed")
    if processed and processed == invalid:
        raise ValueError("No valid YouNiverse records")
    result = {"processed": processed, "inserted": inserted, "invalid": invalid}
    record("download", f"YouNiverse {dataset} import", detail=f"{inserted:,} added · {invalid:,} invalid")
    return result


class Archive:
    """Read consecutive byte ranges as one stream. Capped imports can stop after a small prefix."""

    def __init__(self, url, limit):
        self.url = url
        self.offset = 0
        self.response = None
        self.total = self.end = None
        self.stack = ExitStack()
        self.size = min(32 << 20, max(64 << 10, limit * 512)) if limit else 0
        self.rate = g.get("queue_options", {}).get("limit_rate", 0) * 1024
        self.next_read = 0

    def close(self):
        self.stack.close()

    def open(self):
        headers = {"Accept-Encoding": "identity"}
        if self.size:
            headers["Range"] = f"bytes={self.offset}-{self.offset + self.size - 1}"
        pace_request()
        self.response = self.stack.enter_context(requests.get(
            self.url, headers=headers, stream=True, timeout=(10, 90), allow_redirects=False))
        check_response(self.response)
        if self.response.status_code == 200 and not self.offset:
            return  # The server may send a single stream even when ranges were requested.
        if self.response.status_code != 206:
            raise OSError("Dataset unavailable")
        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", self.response.headers.get("Content-Range", ""))
        if not match:
            raise OSError("Missing dataset range")
        start, end, total = map(int, match.groups())
        if start != self.offset or not start <= end < total or self.total not in (None, total):
            raise OSError("Unexpected dataset range")
        self.total, self.end = total, end + 1

    def read(self, size=-1):
        if size == 0:
            return b""
        if self.response is None:
            self.open()
        while True:
            remaining = self.next_read - monotonic()
            if remaining > 0:
                sleep(remaining)
            started = monotonic()
            block = self.response.raw.read(size)
            if block:
                if self.rate:
                    self.next_read = started + len(block) / self.rate
                self.offset += len(block)
                return block
            if self.end is None:
                return b""
            if self.offset != self.end:
                raise OSError("Truncated dataset range")
            if self.offset == self.total:
                return b""
            self.close()
            self.open()


def remote_import(dataset, limit):
    with closing(Archive(ZENODO + FILES[dataset], limit)) as archive, gzip.GzipFile(fileobj=archive) as stream:
        # Some HTTP intermediaries wrap the .gz file in a second gzip stream.
        if stream.peek(2).startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=stream) as inner:
                return import_rows(dataset, inner, limit)
        return import_rows(dataset, stream, limit)


def title_matches(query):
    """An indexed stream of YouNiverse title and topic matches, or a portable scan."""
    words = re.findall(r"\w+", query)
    if current_app.extensions["seed_fts"] and words:
        expression = " AND ".join(f'"{word}"*' for word in words[:12])
        return "SELECT rowid FROM seed_search WHERE seed_search MATCH ?", (expression,)
    if not query.isascii():
        return "SELECT rowid FROM seed_videos WHERE matches_query(title, topic, NULL, NULL, NULL)", ()
    # Keep mixed creator matches in the creator group regardless of word order.
    terms = ["%" + word + "%" for word in query.split()]
    where = " AND ".join("(title LIKE ? OR topic LIKE ?)" for _ in terms)
    return "SELECT rowid FROM seed_videos WHERE " + where, tuple(term for term in terms for _ in range(2))


def seed_rows(channel, ids):
    db = database()
    sql = """
        SELECT s.id, s.title, s.topic, s.timestamp, s.duration, s.view_count, s.like_count, s.tags,
               s.channel_id, coalesce(c.name, sc.name, s.channel_id) AS channel,
               coalesce(c.subscribers, sc.subscribers) AS channel_follower_count, m.source_id AS merged
        FROM seed_videos s LEFT JOIN seed_channels sc ON sc.id = s.channel_id
        LEFT JOIN channels c ON c.id = s.channel_id
        LEFT JOIN video_merges m ON m.source_id = s.id
    """
    if ids is not None:
        yield from db.execute(sql + " WHERE s.id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))
    elif channel:
        yield from db.execute(sql + " WHERE s.channel_id = ? LIMIT ?", (channel, PAGE))
    else:
        last = db.execute("SELECT max(rowid) FROM seed_videos").fetchone()[0]
        if not last:
            return
        # Adjacent rows in the archive often share a channel. Sample indexed IDs
        # across the corpus without sorting or loading millions of records.
        positions = random.sample(range(1, last + 1), min(PAGE, last))
        marks = ",".join("?" for _ in positions)
        yield from db.execute(sql + f" WHERE s.rowid IN ({marks}) ORDER BY s.rowid", positions)


def seed_card(row):
    item = {key: value for key, value in dict(row).items() if value is not None}
    key = item["id"]
    item.update(url=watch_link(key), local=False, tags=json.loads(item["tags"]),
                thumbnail=remote_thumbnail(key))
    return item


def seed_cards(channel=None, *, ids=None):
    return (seed_card(row) for row in seed_rows(channel, ids) if not row["merged"])


def seeded_listing(key):
    row = database().execute("""
        SELECT s.*, sc.name AS channel FROM seed_videos s
        LEFT JOIN seed_channels sc ON sc.id = s.channel_id WHERE s.id = ?
    """, (key,)).fetchone()
    return {**row, "tags": json.loads(row["tags"])} if row else None
