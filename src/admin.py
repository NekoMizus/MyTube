"""Admin-only signup policy, requests, invitations and permissions."""

import secrets
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .accounts import (PERMISSIONS, FormError, category_id, create_account, database,
                       digest, settings, transaction)
from .rules import pause_unavailable

admin = Blueprint("admin", __name__, url_prefix="/settings")
MODES = {
    "open": ("Open signups", "Anyone can create an account and sign in immediately.", "globe"),
    "approval": ("Closed signups", "Anyone can apply. You approve each request before an account is created.", "users"),
    "invite": ("Invite only", "A single-use invite code is required to sign up.", "ticket"),
    "closed": ("Closed", "Only you can create accounts from the Users page.", "lock"),
}


@admin.before_request
def require_admin():
    if not g.admin:
        abort(403)


@admin.context_processor
def admin_context():
    return {"permissions": PERMISSIONS, "policy": settings(),
            "request_count": database().execute("SELECT count(*) FROM requests").fetchone()[0],
            "categories": database().execute("""
                SELECT c.*, count(u.id) AS members FROM categories c
                LEFT JOIN users u ON u.category_id = c.id GROUP BY c.id ORDER BY c.name
            """).fetchall()}


def saved(endpoint, message):
    flash(message)
    return redirect(url_for("admin." + endpoint))


def signup_page(error=None, code=None, invite_id=None):
    invites = database().execute("""
        SELECT id, expires FROM invites WHERE expires > CURRENT_TIMESTAMP ORDER BY id DESC
    """).fetchall()
    return render_template("signups.html", modes=MODES, invites=invites, code=code, invite_id=invite_id, error=error)


@admin.route("/signups", methods=["GET", "POST"])
def signups():
    if request.method == "POST":
        mode = request.form.get("signup")
        if mode not in MODES:
            abort(400)
        try:
            with transaction() as db:
                category = category_id(request.form.get("category"))
                db.execute("UPDATE settings SET signup = ?, default_category = ?", (mode, category))
        except FormError as exc:
            return signup_page(error=str(exc))
        return saved("signups", "Signup settings saved.")
    return signup_page()


@admin.post("/invites")
def invite():
    code = secrets.token_urlsafe(18)
    with transaction() as db:
        if settings()["signup"] != "invite":
            abort(403)
        db.execute("DELETE FROM invites WHERE expires <= CURRENT_TIMESTAMP")
        invite_id = db.execute("INSERT INTO invites (digest) VALUES (?)", (digest(code),)).lastrowid
    return signup_page(code=code, invite_id=invite_id)


@admin.post("/invites/<int:invite_id>/revoke")
def revoke(invite_id):
    with database() as db:
        if not db.execute("DELETE FROM invites WHERE id = ?", (invite_id,)).rowcount:
            abort(404)
    return saved("signups", "Invite revoked.")


@admin.get("/users")
def users():
    db = database()
    members = db.execute("""
        SELECT u.id, u.username, c.name AS category,
               u.watch IS NOT NULL OR u.download IS NOT NULL OR u.comments IS NOT NULL
                   OR u.custom_css IS NOT NULL AS custom
        FROM users u LEFT JOIN categories c ON u.category_id = c.id ORDER BY u.id != 1, u.username
    """).fetchall()
    pending = db.execute("SELECT id, username, created FROM requests ORDER BY id").fetchall()
    return render_template("users.html", members=members, pending=pending)


@admin.post("/requests/<int:request_id>")
def review(request_id):
    decision = request.form.get("decision")
    if decision not in ("approve", "reject"):
        abort(400)
    with transaction() as db:
        if decision == "approve":
            policy = settings()
            if policy["signup"] != "approval":
                abort(403)
            db.execute("""
                INSERT INTO users (username, password_hash, category_id)
                SELECT username, password_hash, ? FROM requests WHERE id = ?
            """, (policy["default_category"], request_id))
        if not db.execute("DELETE FROM requests WHERE id = ?", (request_id,)).rowcount:
            abort(404)
    return saved("users", "Account created." if decision == "approve" else "Request rejected.")


@admin.route("/users/new", methods=["GET", "POST"])
def new_user():
    error = None
    if request.method == "POST":
        try:
            create_account(request.form, by_admin=True)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("users", "Account created.")
    return render_template("user.html", error=error)


@admin.route("/users/<int:user_id>", methods=["GET", "POST"])
def edit_user(user_id):
    if user_id == 1:
        abort(403)
    member = database().execute("""
        SELECT username, category_id, watch, download, comments, custom_css FROM users WHERE id = ?
    """, (user_id,)).fetchone()
    if not member:
        abort(404)
    error = None
    if request.method == "POST":
        choices = {"inherit": None, "allow": 1, "deny": 0}
        try:
            overrides = {key: choices[request.form[key]] for key in PERMISSIONS if key in request.form}
            # Forms opened before the CSS permission was added omit its selector.
            overrides.setdefault("custom_css", member["custom_css"])
            if overrides.keys() != PERMISSIONS.keys():
                abort(400)
            with transaction() as db:
                overrides.update(category=category_id(request.form.get("category")), user_id=user_id)
                db.execute("""
                    UPDATE users SET category_id = :category, watch = :watch, download = :download,
                        comments = :comments, custom_css = :custom_css
                    WHERE id = :user_id AND id != 1
                """, overrides)
                pause_unavailable(db)
        except KeyError:
            abort(400)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("users", "User permissions saved.")
    return render_template("user.html", member=member, error=error)


@admin.get("/categories")
def categories():
    return render_template("categories.html")


@admin.post("/categories/custom-css")
def css_policy():
    enabled = request.form.get("enabled")
    if enabled not in ("0", "1"):
        abort(400)
    with database() as db:
        db.execute("UPDATE settings SET custom_css = ? WHERE id = 1", (int(enabled),))
    return saved("categories", "Custom CSS enabled." if enabled == "1" else "Custom CSS disabled for everyone.")


@admin.route("/categories/new", methods=["GET", "POST"])
@admin.route("/categories/<int:category>", methods=["GET", "POST"])
def edit_category(category=None):
    db = database()
    current = None
    if category is not None:
        current = db.execute("SELECT * FROM categories WHERE id = ?", (category,)).fetchone()
        if not current:
            abort(404)
    error = None
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        values = {key: key in request.form for key in PERMISSIONS}
        values.update(name=name, category=category)
        if not 1 <= len(name) <= 40:
            error = "Use 1 to 40 characters for the category name."
        elif name.casefold() == "admin":
            error = "Admin is reserved for the first account."
        else:
            try:
                with db:
                    if current:
                        changed = db.execute("""
                            UPDATE categories SET name = :name, watch = :watch, download = :download,
                                comments = :comments, custom_css = :custom_css WHERE id = :category
                        """, values)
                        if not changed.rowcount:
                            abort(404)
                        pause_unavailable(db)
                    else:
                        db.execute("""
                            INSERT INTO categories (name, watch, download, comments, custom_css)
                            VALUES (:name, :watch, :download, :comments, :custom_css)
                        """, values)
            except sqlite3.IntegrityError:
                error = "That category name is already in use."
            else:
                return saved("categories", "Category saved.")
    return render_template("category.html", category=current, error=error)


@admin.post("/categories/<int:category>/delete")
def delete_category(category):
    try:
        with database() as db:
            if not db.execute("DELETE FROM categories WHERE id = ?", (category,)).rowcount:
                abort(404)
    except sqlite3.IntegrityError:
        flash("Reassign users and change the default before deleting a category in use.", "error")
        return redirect(url_for("admin.categories"))
    return saved("categories", "Category deleted.")


@admin.get("/logs")
def logs():
    from .events import KINDS

    selected = set(request.args.getlist("kind")) & KINDS.keys() if "filter" in request.args else set(KINDS)
    before = request.args.get("before", type=int)
    actor = request.args.get("actor", type=int)
    if any(value is not None and not 0 < value < 2**63 for value in (before, actor)):
        abort(400)
    db = database()
    users = db.execute("SELECT id, username FROM users ORDER BY username").fetchall()
    marks = ",".join("?" for _ in selected)
    events = db.execute(f"""
        SELECT e.id, created, kind, username, action, status, detail
        FROM events e LEFT JOIN users u ON u.id = e.user_id
        WHERE kind IN ({marks}) AND (? IS NULL OR e.user_id = ?)
              AND (? IS NULL OR e.id < ?)
        ORDER BY e.id DESC LIMIT 101
    """, (*selected, actor, actor, before, before)).fetchall() if selected else []
    older = url_for("admin.logs", filter=1, kind=sorted(selected), actor=actor,
                    before=events[99]["id"]) if len(events) > 100 else None
    return render_template("logs.html", events=events[:100], kinds=KINDS, selected=selected,
                           users=users, actor=actor, older=older)


@admin.route("/storage", methods=["GET", "POST"])
def storage():
    from .storage import PURPOSES, validate_location

    error = None
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "add":
                label = request.form.get("label", "").strip()
                path = validate_location(label, request.form.get("path", "").strip())
                with database() as db:
                    db.execute("INSERT INTO storage (label, path) VALUES (?, ?)", (label, path))
            elif action == "remove":
                with database() as db:
                    if not db.execute("DELETE FROM storage WHERE id = ?", (request.form.get("id"),)).rowcount:
                        abort(404)
            elif action == "assign":
                purpose = request.form.get("purpose", "")
                topic = request.form.get("topic", "").strip().casefold()
                if purpose == "topic" and topic and len(topic) <= 100:
                    purpose += ":" + topic
                elif purpose not in PURPOSES:
                    raise FormError("Choose a purpose or enter a topic.")
                with transaction() as db:
                    db.execute("DELETE FROM storage_rules WHERE purpose = ?", (purpose,))
                    if request.form.get("id") != "0":
                        db.execute("INSERT INTO storage_rules VALUES (?, ?)", (purpose, request.form.get("id")))
            else:
                abort(400)
        except FormError as exc:
            error = str(exc)
        except sqlite3.IntegrityError:
            error = ("Use a unique label and directory. You can only remove unused locations."
                     if action != "assign" else "Choose an available directory.")
        else:
            return saved("storage", "Storage settings saved.")
    db = database()
    locations = db.execute("""
        SELECT s.*, count(l.video_id) AS total FROM storage s
        LEFT JOIN video_locations l ON l.storage_id = s.id GROUP BY s.id ORDER BY label
    """).fetchall()
    rules = dict(db.execute("SELECT purpose, storage_id FROM storage_rules"))
    return render_template("storage.html", error=error, locations=locations, rules=rules, purposes=PURPOSES)


@admin.route("/limits", methods=["GET", "POST"])
def limits():
    from .jobs import WINDOWS

    error = None
    if request.method == "POST":
        user_id = request.form.get("user_id", type=int)
        category = request.form.get("category_id", type=int)
        if (user_id is None) == (category is None) or user_id == 1 or not 0 < (user_id or category or 0) < 2**63:
            abort(400)
        try:
            values = [int(request.form[key]) if request.form.get(key) else None for key in WINDOWS]
            if any(v is not None and not 0 <= v <= 10**9 for v in values):
                raise ValueError
            with transaction() as db:
                db.execute("DELETE FROM download_limits WHERE user_id = ? OR category_id = ?", (user_id, category))
                db.execute("""
                    INSERT INTO download_limits (user_id, category_id, hourly, daily, weekly, monthly)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (user_id, category, *values))
        except ValueError:
            error = "Use whole numbers between 0 and 1 billion, or leave the limit blank."
        except sqlite3.IntegrityError:
            abort(404)
        else:
            return saved("limits", "Download limits saved.")
    db = database()
    groups = db.execute("""
        SELECT c.id AS target, c.name, l.* FROM categories c
        LEFT JOIN download_limits l ON l.category_id = c.id ORDER BY c.name
    """).fetchall()
    users = db.execute("""
        SELECT u.id AS target, u.username AS name, l.* FROM users u
        LEFT JOIN download_limits l ON l.user_id = u.id WHERE u.id != 1 ORDER BY u.username
    """).fetchall()
    return render_template("limits.html", error=error, groups=groups, users=users, windows=WINDOWS)


@admin.route("/sources", methods=["GET", "POST"])
def sources():
    from .providers import PROVIDERS, preferred

    if request.method == "POST":
        provider = request.form.get("provider")
        if provider not in PROVIDERS:
            abort(400)
        with database() as db:
            db.execute("UPDATE download_preferences SET provider = ? WHERE id = 1", (provider,))
        return saved("sources", "Preferred metadata provider saved.")
    return render_template("sources.html", providers=PROVIDERS, preferred=preferred())


@admin.route("/downloader", methods=["GET", "POST"])
def downloader():
    from .downloader import CONFIGS, overrides, save_options

    kind = request.form.get("config") if request.method == "POST" else request.args.get("config", "video")
    if kind not in CONFIGS:
        abort(400)
    profile = CONFIGS[kind]
    error = None
    values, inherited = overrides(kind)
    if request.method == "POST":
        changes = {key: value for key, value in request.form.items() if key not in ("config", "csrf")}
        if (not changes or changes.keys() - profile.options.keys()
                or any(len(request.form.getlist(key)) != 1 for key in request.form)):
            abort(400)
        try:
            save_options(kind, changes)
        except FormError as exc:
            error = str(exc)
            values.update(changes)
        else:
            flash(f"{profile.label} settings saved.")
            return redirect(url_for("admin.downloader", config=kind))
    return render_template("downloader.html", configs=CONFIGS, kind=kind, profile=profile, values=values,
                           inherited=inherited, error=error)


@admin.post("/youniverse")
def youniverse():
    from .jobs import submit
    from .youniverse import FILES

    dataset = request.form.get("dataset")
    limit = request.form.get("limit", type=int)
    if dataset not in FILES or limit is None or not 0 <= limit <= 100_000_000:
        abort(400)
    if not limit and request.form.get("entire") != "yes":
        flash("Confirm the full dataset import or set a positive row limit.", "error")
        return redirect(url_for("admin.sources"))
    result, status, _ = submit("youniverse", dataset=dataset, limit=limit)
    if status != 202:
        abort(status)
    flash(f"YouNiverse {dataset} import queued as job #{result['id']}.")
    return redirect(url_for("admin.sources"))
