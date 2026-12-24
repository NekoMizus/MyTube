"""Admin-only signup policy, requests, invitations and permissions."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import administration as manage
from .accounts import PERMISSIONS, FormError, create_account, database, settings

admin = Blueprint("admin", __name__, url_prefix="/settings")


@admin.before_request
def require_admin():
    if not g.admin:
        abort(403)


@admin.context_processor
def admin_context():
    return {"permissions": PERMISSIONS, "policy": settings(),
            "request_count": database().execute("SELECT count(*) FROM requests").fetchone()[0],
            "categories": manage.categories().fetchall()}


def saved(endpoint, message):
    flash(message)
    return redirect(url_for("admin." + endpoint))


def signup_page(error=None, code=None, invite_id=None):
    invites = manage.active_invites().fetchall()
    return render_template("signups.html", modes=manage.MODES, invites=invites, code=code, invite_id=invite_id, error=error)


@admin.route("/signups", methods=["GET", "POST"])
def signups():
    if request.method == "POST":
        try:
            manage.save_signups(request.form.get("signup"), request.form.get("category"))
        except FormError as exc:
            return signup_page(error=str(exc))
        return saved("signups", "Signup settings saved.")
    return signup_page()


@admin.post("/invites")
def invite():
    result = manage.create_invite()
    return signup_page(code=result["code"], invite_id=result["id"])


@admin.post("/invites/<int:invite_id>/revoke")
def revoke(invite_id):
    manage.revoke_invite(invite_id)
    return saved("signups", "Invite revoked.")


@admin.get("/users")
def users():
    members = manage.members().fetchall()
    pending = manage.pending_requests().fetchall()
    return render_template("users.html", members=members, pending=pending)


@admin.post("/requests/<int:request_id>")
def review(request_id):
    decision = request.form.get("decision")
    manage.decide_request(request_id, decision)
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
    member = manage.member(user_id)
    error = None
    if request.method == "POST":
        try:
            overrides = {key: request.form[key] for key in PERMISSIONS if key in request.form}
            # Old forms may omit the CSS override.
            if PERMISSIONS.keys() - {"custom_css"} - overrides.keys():
                abort(400)
            manage.update_member(user_id, request.form.get("category", ""), overrides)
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
    manage.save_css_policy(int(enabled))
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
        try:
            manage.save_category(category, request.form.get("name", ""), {k: k in request.form for k in PERMISSIONS})
        except FormError as exc:
            error = str(exc)
        else:
            return saved("categories", "Category saved.")
    return render_template("category.html", category=current, error=error)


@admin.post("/categories/<int:category>/delete")
def delete_category(category):
    try:
        manage.delete_category(category)
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.categories"))
    return saved("categories", "Category deleted.")


@admin.get("/logs")
def logs():
    from .events import KINDS

    selected = set(request.args.getlist("kind")) & KINDS.keys() if "filter" in request.args else set(KINDS)
    before = request.args.get("before", type=int)
    actor = request.args.get("actor", type=int)
    users = database().execute("SELECT id, username FROM users ORDER BY username").fetchall()
    events = manage.activity(selected, actor, before, 100)
    older = url_for("admin.logs", filter=1, kind=sorted(selected), actor=actor,
                    before=events[99]["id"]) if len(events) > 100 else None
    return render_template("logs.html", events=events[:100], kinds=KINDS, selected=selected,
                           users=users, actor=actor, older=older)


@admin.route("/storage", methods=["GET", "POST"])
def storage():
    from .storage import PURPOSES, add_location, assign_location, remove_location, storage_settings

    error = None
    if request.method == "POST":
        form = request.form
        action = form.get("action")
        try:
            if action == "add":
                add_location(form.get("label", ""), form.get("path", ""))
            elif action == "remove":
                remove_location(form.get("id", type=int))
            elif action == "assign":
                assign_location(form.get("id", type=int), form.get("purpose", ""), form.get("topic", ""))
            else:
                abort(400)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("storage", "Storage settings saved.")
    locations, rules = storage_settings()
    return render_template("storage.html", error=error, locations=locations, rules=rules, purposes=PURPOSES)


@admin.route("/limits", methods=["GET", "POST"])
def limits():
    from .jobs import WINDOWS, limit_targets, set_limits

    error = None
    if request.method == "POST":
        form = request.form
        try:
            values = {key: int(form[key]) if form.get(key) else None for key in WINDOWS}
            set_limits(form.get("user_id", type=int), form.get("category_id", type=int), values)
        except FormError as exc:
            error = str(exc)
        except ValueError:
            error = "Use whole numbers between 0 and 1 billion, or leave the limit blank."
        else:
            return saved("limits", "Download limits saved.")
    return render_template("limits.html", error=error, groups=limit_targets("category").fetchall(),
                           users=limit_targets("user").fetchall(), windows=WINDOWS)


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
