"""Bounded streaming import of the YouNiverse English-language dataset."""

from contextlib import closing
import csv
from datetime import datetime, timezone
import gzip
from itertools import islice
import json
from pathlib import Path
import random
import re

import click
from flask import current_app, url_for
import requests

from .accounts import database, transaction
from .catalog import CHANNEL_ID, number, text
from .events import record
from .sources import YOUTUBE_ID

ZENODO = "https://zenodo.org/records/4650046/files/"
FILES = {"channels": "df_channels_en.tsv.gz", "videos": "yt_metadata_en.jsonl.gz"}
BATCH = 1000
PAGE = 240


def init_youniverse(app):
    with app.app_context():
        db = database()
        # FTS5 is optional in SQLite distributions. The catalog still supports ID lookup without it.
        app.extensions["seed_fts"] = bool(db.execute(
            "SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0])
        if app.extensions["seed_fts"]:
            db.executescript("""
                CREATE VIRTUAL TABLE IF NOT EXISTS seed_search USING fts5(title, topic, content='seed_videos');
                CREATE TRIGGER IF NOT EXISTS index_seed AFTER INSERT ON seed_videos BEGIN
                    INSERT INTO seed_search(rowid, title, topic) VALUES (new.rowid, new.title, new.topic);
                END;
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
        if processed % 100000 == 0:
            record("download", f"YouNiverse {dataset}", detail=f"{processed:,} rows processed")
    if processed and processed == invalid:
        raise ValueError("No valid YouNiverse records")
    result = {"processed": processed, "inserted": inserted, "invalid": invalid}
    record("download", f"YouNiverse {dataset} import", detail=f"{inserted:,} added · {invalid:,} invalid")
    return result


def remote_import(dataset, limit):
    with requests.get(ZENODO + FILES[dataset], stream=True, timeout=(10, 90), allow_redirects=False) as response:
        if response.status_code != 200:
            raise OSError("Dataset unavailable")
        with closing(gzip.GzipFile(fileobj=response.raw)) as stream:
            return import_rows(dataset, stream, limit)


def seed_rows(channel, query):
    db = database()
    last = db.execute("SELECT max(rowid) FROM seed_videos").fetchone()[0]
    if not last:
        return
    sql = """
        SELECT s.id, s.title, s.topic, s.timestamp, s.duration, s.view_count, s.like_count, s.tags,
               s.channel_id, coalesce(c.name, sc.name, s.channel_id) AS channel,
               coalesce(c.subscribers, sc.subscribers) AS channel_follower_count
        FROM seed_videos s LEFT JOIN seed_channels sc ON sc.id = s.channel_id
        LEFT JOIN channels c ON c.id = s.channel_id
    """
    if query:
        query = query.strip()[:200]
        if YOUTUBE_ID.fullmatch(query):
            row = db.execute(sql + " WHERE s.id = ?", (query,)).fetchone()
            if row:
                yield row
        words = re.findall(r"\w+", query)
        if current_app.extensions["seed_fts"] and words:
            expression = " AND ".join(f'"{word}"*' for word in words[:12])
            yield from db.execute(sql + """
                WHERE s.rowid IN (SELECT rowid FROM seed_search WHERE seed_search MATCH ? LIMIT ?)
            """, (expression, PAGE))
        else:
            yield from db.execute(sql + " WHERE s.title LIKE ? LIMIT ?", ("%" + query + "%", PAGE))
        yield from db.execute(sql + """
            WHERE s.channel_id IN (SELECT id FROM seed_channels WHERE name LIKE ? LIMIT 10) LIMIT ?
        """, ("%" + query + "%", PAGE))
    elif channel:
        yield from db.execute(sql + " WHERE s.channel_id = ? LIMIT ?", (channel, PAGE))
    else:
        start = random.randint(1, max(1, last - PAGE + 1))
        yield from db.execute(sql + " WHERE s.rowid >= ? ORDER BY s.rowid LIMIT ?", (start, PAGE))


def seed_cards(channel, query):
    for row in seed_rows(channel, query):
        item = {key: value for key, value in dict(row).items() if value is not None}
        key = item["id"]
        item.update(url=url_for("watch", v=key), local=False, tags=json.loads(item["tags"]),
                    thumbnail=f"https://i.ytimg.com/vi/{key}/mqdefault.jpg")
        yield item


def seeded_listing(key):
    row = database().execute("""
        SELECT s.*, sc.name AS channel FROM seed_videos s
        LEFT JOIN seed_channels sc ON sc.id = s.channel_id WHERE s.id = ?
    """, (key,)).fetchone()
    return {**row, "tags": json.loads(row["tags"])} if row else None
