"""Administrative pages and form-to-JSON adapters."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..client import FormError, call, collection, segment
from .accounts import credentials

admin = Blueprint("admin", __name__, url_prefix="/settings")
REPORTS_PER_PAGE = 25


@admin.before_request
def require_admin():
    # The API authorizes and audits reads. Reject unauthorized form posts
    # before parsing the admin-only fields as well.
    if request.method == "POST" and not g.admin:
        abort(403)


def saved(endpoint, message):
    flash(message)
    return redirect(url_for("admin." + endpoint))


def category_options(policy=None):
    policy = policy or call("/admin/signups")
    groups = collection("/admin/categories")
    permissions = {k: (item["label"], item["description"]) for k, item in groups["permissions"].items()}
    return {"permissions": permissions, "policy": {**policy, "custom_css": groups["custom_css"]},
            "categories": [item | item["permissions"] for item in groups["items"]]}


def signup_page(error=None, code=None, invite_id=None):
    policy = call("/admin/signups")
    modes = {key: (item["name"], item["description"], item["icon"]) for key, item in policy["modes"].items()}
    invites = collection("/admin/invites")["items"]
    count = call("/admin/requests", params={"limit": 1})["total"]
    return render_template("signups.html", modes=modes, invites=invites, request_count=count,
                           code=code, invite_id=invite_id, error=error, **category_options(policy))


@admin.route("/signups", methods=["GET", "POST"])
def signups():
    if request.method == "POST":
        data = {"signup": request.form.get("signup"), "default_category": request.form.get("category", type=int)}
        try:
            call("/admin/signups", method="PUT", data=data)
        except FormError as exc:
            return signup_page(error=str(exc))
        return saved("signups", "Signup settings saved.")
    return signup_page()


@admin.post("/invites")
def invite():
    result = call("/admin/invites", method="POST")
    return signup_page(code=result["code"], invite_id=result["id"])


@admin.post("/invites/<int:invite_id>/revoke")
def revoke(invite_id):
    call(f"/admin/invites/{invite_id}", method="DELETE")
    return saved("signups", "Invite revoked.")


@admin.get("/users")
def users():
    members = collection("/admin/users")["items"]
    for member in members:
        member["custom"] = any(v != "inherit" for v in member["overrides"].values())
    return render_template("users.html", members=members, pending=collection("/admin/requests")["items"],
                           policy=call("/admin/signups"))


@admin.post("/requests/<int:request_id>")
def review(request_id):
    decision = request.form.get("decision")
    call(f"/admin/requests/{request_id}", method="POST", data={"decision": decision})
    return saved("users", "Account created." if decision == "approve" else "Request rejected.")


@admin.route("/users/new", methods=["GET", "POST"])
def new_user():
    error = None
    if request.method == "POST":
        data = credentials("confirm") | {"category_id": request.form.get("category", type=int)}
        try:
            call("/admin/users", method="POST", data=data)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("users", "Account created.")
    return render_template("user.html", error=error, **category_options())


@admin.route("/users/<int:user_id>", methods=["GET", "POST"])
def edit_user(user_id):
    if user_id == 1:
        abort(403)
    path = f"/admin/users/{user_id}"
    member = call(path)
    error = None
    if request.method == "POST":
        overrides = {key: request.form[key] for key in member["overrides"] if key in request.form}
        if member["overrides"].keys() - {"custom_css"} - overrides.keys():
            abort(400)
        try:
            call(path, method="PATCH", data={"category_id": request.form.get("category", type=int),
                                             "overrides": overrides})
        except FormError as exc:
            error = str(exc)
        else:
            return saved("users", "User permissions saved.")
    return render_template("user.html", member=member, error=error, **category_options())


@admin.get("/categories")
def categories():
    return render_template("categories.html", **category_options())


@admin.post("/categories/custom-css")
def css_policy():
    enabled = request.form.get("enabled")
    if enabled not in ("0", "1"):
        abort(400)
    call("/admin/custom-css", method="PUT", data={"enabled": enabled == "1"})
    return saved("categories", "Custom CSS enabled." if enabled == "1" else "Custom CSS disabled for everyone.")


@admin.route("/categories/new", methods=["GET", "POST"])
@admin.route("/categories/<int:category>", methods=["GET", "POST"])
def edit_category(category=None):
    options = category_options()
    current = None
    if category is not None:
        current = next((row for row in options["categories"] if row["id"] == category), None)
        if not current:
            abort(404)
    error = None
    if request.method == "POST":
        data = {"name": request.form.get("name", ""),
                "permissions": {key: key in request.form for key in options["permissions"]}}
        try:
            if current:
                call(f"/admin/categories/{category}", method="PUT", data=data)
            else:
                call("/admin/categories", method="POST", data=data)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("categories", "Category saved.")
    return render_template("category.html", category=current, error=error, **options)


@admin.post("/categories/<int:category>/delete")
def delete_category(category):
    try:
        call(f"/admin/categories/{category}", method="DELETE")
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.categories"))
    return saved("categories", "Category deleted.")


@admin.get("/logs")
def logs():
    actor = request.args.get("actor", type=int)
    before = request.args.get("before", type=int)
    params = {key: value for key, value in (("actor", actor), ("before", before)) if value is not None}
    if "filter" in request.args:
        params["kind"] = request.args.getlist("kind")
    result = call("/admin/logs", params=params)
    selected = params.get("kind", result["kinds"].keys())
    users = sorted(collection("/admin/users")["items"], key=lambda row: row["username"])
    older = url_for("admin.logs", filter=1, kind=sorted(selected), actor=actor,
                    before=result["before"]) if selected and result["before"] else None
    return render_template("logs.html", events=result["items"] if selected else [], kinds=result["kinds"],
                           selected=selected, users=users, actor=actor, older=older)


@admin.route("/storage", methods=["GET", "POST"])
def storage():
    error = None
    if request.method == "POST":
        form = request.form
        action = form.get("action")
        try:
            if action == "add":
                call("/admin/storage", method="POST", data={"label": form.get("label", ""), "path": form.get("path", "")})
            elif action == "remove":
                call("/admin/storage/" + segment(form["id"]), method="DELETE")
            elif action == "assign":
                call("/admin/storage/rules", method="PUT", data={"id": form.get("id", type=int),
                     "purpose": form.get("purpose", ""), "topic": form.get("topic", "")})
            else:
                abort(400)
        except FormError as exc:
            error = str(exc)
        else:
            return saved("storage", "Storage settings saved.")
    return render_template("storage.html", error=error, **call("/admin/storage"))


@admin.route("/limits", methods=["GET", "POST"])
def limits():
    error = None
    groups = collection("/admin/limits", target="category")
    if request.method == "POST":
        form = request.form
        try:
            values = {key: int(form[key]) if form.get(key) else None for key in groups["windows"]}
            for key in ("user_id", "category_id"):
                if key in form:
                    values[key] = form.get(key, type=int)
            call("/admin/limits", method="PUT", data=values)
        except FormError as exc:
            error = str(exc)
        except ValueError:
            error = "Use whole numbers between 0 and 1 billion, or leave the limit blank."
        else:
            return saved("limits", "Download limits saved.")
    return render_template("limits.html", error=error, groups=groups["items"], windows=groups["windows"],
                           users=collection("/admin/limits", target="user")["items"])


@admin.route("/sources", methods=["GET", "POST"])
def sources():
    if request.method == "POST":
        call("/admin/sources", method="PUT", data={"provider": request.form.get("provider")})
        return saved("sources", "Preferred metadata provider saved.")
    result = call("/admin/sources")
    return render_template("sources.html", providers=result["providers"], preferred=result["provider"])


@admin.route("/downloader", methods=["GET", "POST"])
def downloader():
    kind = request.form.get("config") if request.method == "POST" else request.args.get("config", "video")
    configs = call("/admin/downloader")["configs"]
    if kind not in configs:
        abort(400)
    profile = configs[kind]
    error = None
    values = profile["values"]
    if request.method == "POST":
        changes = {key: value for key, value in request.form.items() if key not in ("config", "csrf")}
        if not changes or any(len(request.form.getlist(key)) != 1 for key in request.form):
            abort(400)
        try:
            call("/admin/downloader/" + segment(kind), method="PATCH", data={k: v or None for k, v in changes.items()})
        except FormError as exc:
            error = str(exc)
            values.update(changes)
        else:
            flash(f"{profile['label']} settings saved.")
            return redirect(url_for("admin.downloader", config=kind))
    return render_template("downloader.html", configs=configs, kind=kind, profile=profile, values=values,
                           inherited=profile["inherited"], error=error)


@admin.post("/youniverse")
def youniverse():
    dataset = request.form.get("dataset")
    try:
        result = call("/admin/youniverse", method="POST", data={"dataset": dataset, "limit": request.form.get("limit", type=int),
                      "entire": request.form.get("entire") == "yes"})
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.sources"))
    flash(f"YouNiverse {dataset} import queued as job #{result['id']}.")
    return redirect(url_for("admin.sources"))


@admin.get("/duplicates")
def duplicates():
    page = request.args.get("page", 1, type=int)
    offset = (page - 1) * REPORTS_PER_PAGE
    if not 0 <= offset <= 10_000_000:
        abort(400)
    result = call("/admin/duplicates", params={"limit": REPORTS_PER_PAGE, "offset": offset})
    return render_template("duplicates.html", reports=result["items"], page=page, more=result["pagination"]["more"])


@admin.post("/duplicates/channels/<int:report_id>")
def review_channel(report_id):
    return review_duplicate(report_id, kind="channel")


@admin.post("/duplicates/<int:report_id>")
def review_duplicate(report_id, kind="video"):
    data = {key: request.form[key] for key in ("decision", "keep") if key in request.form}
    try:
        message = call(f"/admin/duplicates/{kind}/{report_id}", method="POST", data=data)["message"]
    except FormError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.duplicates"))
    return saved("duplicates", message)
