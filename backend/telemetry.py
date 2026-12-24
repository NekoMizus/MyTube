"""Opt-in recommendation samples and per-account scores, independent for each rule."""

from collections import Counter, defaultdict
import json
import re
from statistics import mean

from flask import abort, g

from .accounts import database, transaction
from .rules import TELEMETRY, effective

LIMIT = 300
BUCKETS = {"time": 6, "weekday": 7, "season": 4}
PROGRESS = {"completion", "fatigue", "emerging", "audience"}
SENTIMENT = {
    "positive": "love loved like liked good great nice excellent amazing awesome beautiful perfect helpful wonderful happy best fantastic fun brilliant thanks thank recommend cool interesting enjoy enjoyed favorite 最高 好き 素晴らしい 面白い ありがとう ❤ 👍 😍 😊".split(),
    "negative": "hate hated dislike disliked bad worse worst terrible awful boring horrible disappointed annoying useless garbage poor sad trash misleading wrong sucks 最悪 嫌い つまらない 👎 😡 🤮".split(),
    "negation": "no not never don't didn't isn't wasn't hardly".split(),
}


def save_sample(db, uid, rule, sample, video, value, playlist):
    """A play has one row per active rule. Later progress replaces earlier progress."""
    if rule == "sentiment" and value is None:
        db.execute("""
            DELETE FROM signal_samples WHERE user_id = ? AND rule = ? AND sample = ? AND video_id = ?
        """, (uid, rule, sample, video))
        return
    if type(value) is not int:
        abort(400)
    if rule in BUCKETS:
        valid = 0 <= value < BUCKETS[rule]
    elif rule in PROGRESS:
        valid = 0 <= value <= 100
    elif rule == "sentiment":
        valid = -100 <= value <= 100
    else:
        valid = value == 1
    if not valid:
        abort(400)
    if rule == "playlist_frequency":
        if not isinstance(playlist, str) or not db.execute("""
            SELECT 1 FROM playlist_items WHERE playlist_id = ? AND video_id = ?
        """, (playlist, video)).fetchone():
            abort(400)
    else:
        playlist = None
    db.execute("""
        INSERT INTO signal_samples (user_id, rule, sample, video_id, value, playlist_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, rule, sample) DO UPDATE SET
            value = CASE WHEN rule = 'sentiment' THEN excluded.value ELSE max(value, excluded.value) END
        WHERE video_id = excluded.video_id
    """, (uid, rule, sample, video, value, playlist))
    db.execute("""
        DELETE FROM signal_samples WHERE user_id = ? AND rule = ? AND id <= (
            SELECT id FROM signal_samples WHERE user_id = ? AND rule = ? ORDER BY id DESC LIMIT 1 OFFSET ?
        )
    """, (uid, rule, uid, rule, LIMIT))


def collect(payload):
    if not isinstance(payload, dict):
        abort(400)
    video, sample, signals = (payload.get(key) for key in ("video", "sample", "signals"))
    if not isinstance(video, str) or not isinstance(sample, str) or not re.fullmatch(r"[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", sample):
        abort(400)
    if not isinstance(signals, dict) or not signals or signals.keys() - TELEMETRY.keys():
        abort(400)
    with transaction() as db:
        # Check consent under the same write lock as the update, including after clearing data.
        rules = effective()
        if not db.execute("SELECT 1 FROM videos WHERE id = ? AND original IS NOT NULL", (video,)).fetchone():
            abort(404)
        for key, signal in signals.items():
            revision = rules[key].get("tracking")
            if not revision or not isinstance(signal, dict) or signal.get("revision") != revision:
                abort(403)
            save_sample(db, g.user["id"], key, sample, video, signal.get("value"), payload.get("playlist"))


def subjects(item):
    creator = item.get("channel_id") or item.get("uploader_id") or item.get("channel")
    result = {"creator:" + creator} if creator and not item.get("unknown_channel") else set()
    for tag in [item.get("topic"), *item.get("tags", [])]:
        if tag:
            result.add("tag:" + tag.strip().casefold())
    return result


def keywords(item):
    return {"word:" + word for word in re.findall(r"\w{3,}", (item.get("title") or "").casefold())}


def opinion(text):
    score = total = 0
    negative = False
    for word in re.findall(r"[\w']+|[^\w\s]", text.casefold().replace("’", "'")):
        value = int(word in SENTIMENT["positive"]) - int(word in SENTIMENT["negative"])
        score += -value if negative else value
        total += abs(value)
        negative = word in SENTIMENT["negation"]
    return score / max(total, 1)


def reactions(ids):
    """Compute audience scores only when the viewer uses this rule and can read comments."""
    totals = defaultdict(list)
    keys = list(ids)
    for start in range(0, len(keys), 500):
        batch = keys[start:start + 500]
        marks = ",".join("?" for _ in batch)
        for key, text in database().execute(f"""
            SELECT video_id, substr(text, 1, 500) FROM comments
            WHERE video_id IN ({marks}) AND position < 50 AND text IS NOT NULL
        """, batch):
            score = opinion(text)
            if score:
                totals[key].append(score)
    return {key: mean(values) for key, values in totals.items()}


def profile(rows, weight):
    totals = Counter()
    for row in rows:
        value = weight(row)
        for subject in row["subjects"]:
            totals[subject] += value
    return totals


def affinity(totals, topics, scale):
    if not totals or not topics or not scale:
        return 0
    values = [totals[key] / scale for key in topics]
    return max(-1, min(1, mean(values)))


def score_rule(key, rows, items, topics):
    """Yield a fraction of the chosen points for each candidate, by local time bucket if needed."""
    if key == "resumes":
        counts = Counter(row["video_id"] for row in rows)
        return {vid: min(1, counts[vid] / 3) for vid in items}
    if key == "playlist_frequency":
        counts = Counter(row["playlist_id"] for row in rows)
        peak = max(counts.values())
        return {vid: max((counts[p] for p in item.get("playlists", [])), default=0) / peak
                for vid, item in items.items()}
    if key in BUCKETS:
        groups = [Counter() for _ in range(BUCKETS[key])]
        for row in rows:
            groups[row["value"]].update(row["subjects"])
        scales = [max(group.values(), default=1) for group in groups]
        return {vid: [affinity(group, terms, scale) for group, scale in zip(groups, scales)]
                for vid, terms in topics.items()}
    if key == "audience":
        audience = reactions(items.keys() | {row["video_id"] for row in rows})
        # Positive alignment means the user finishes videos with positive audience reactions.
        observed = [(row["value"] / 50 - 1) * audience[row["video_id"]] for row in rows if row["video_id"] in audience]
        alignment = mean(observed) if observed else 0
        return {vid: alignment * audience.get(vid, 0) for vid in items}
    if key in ("emerging", "fatigue"):
        split = min(20, len(rows) // 2)
        if not split:
            return {}
        recent = profile(rows[:split], lambda row: row["value"] / (100 * split))
        prior = profile(rows[split:], lambda row: row["value"] / (100 * (len(rows) - split)))
        delta = recent - prior if key == "emerging" else prior - recent
        return {vid: affinity(delta, terms, 1) * (1 if key == "emerging" else -1) for vid, terms in topics.items()}
    if key == "completion":
        baseline = mean(row["value"] for row in rows)
        totals = profile(rows, lambda row: max(0, row["value"] - baseline) / max(1, 100 - baseline))
    elif key == "sentiment":
        totals = profile(rows, lambda row: row["value"] / 100)
    elif key == "conversion":
        totals = Counter()
        for row in rows:
            totals.update(row["subjects"] | keywords(row))
        topics = {vid: terms | keywords(items[vid]) for vid, terms in topics.items()}
    scale = max(1, max(map(abs, totals.values()), default=0))
    return {vid: affinity(totals, terms, scale) for vid, terms in topics.items()}


def apply_signals(items, rules):
    active = [key for key in TELEMETRY if rules[key]["points"]]
    if not active:
        return
    marks = ",".join("?" for _ in active)
    groups = defaultdict(list)
    cached = {}
    for row in database().execute(f"""
        SELECT s.rule, s.video_id, s.value, s.playlist_id, v.title, v.channel_id,
               v.uploader_id, v.channel, v.topic, d.tags
        FROM signal_samples s JOIN videos v ON v.id = s.video_id
        LEFT JOIN video_details d ON d.video_id = s.video_id
        WHERE s.user_id = ? AND s.rule IN ({marks}) AND v.original IS NOT NULL ORDER BY s.id DESC
    """, (g.user["id"], *active)):
        vid = row["video_id"]
        if vid not in cached:
            cached[vid] = subjects({**row, "tags": json.loads(row["tags"] or "[]")})
        groups[row["rule"]].append({**row, "subjects": cached[vid]})
    topics = {vid: subjects(item) for vid, item in items.items()}
    for key, rows in groups.items():
        for vid, score in score_rule(key, rows, items, topics).items():
            if score and (not isinstance(score, list) or any(score)):
                items[vid].setdefault("signals", {})[key] = score
