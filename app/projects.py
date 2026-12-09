from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from .auth import signed_in
from .db import database
from .forms import page, read_fields, redirect, submitted

router = APIRouter()
MEMBER_ROLES = ("Разработчик", "Тестировщик")


def projects_for(db, user):
    return db.execute(
        """
        SELECT p.*, m.role, count(b.id) AS total,
               count(b.id) FILTER (WHERE b.status NOT IN ('Закрыт','Отклонён')) AS open_count
        FROM projects p JOIN project_members m ON m.project_id=p.id
        LEFT JOIN bugs b ON b.project_id=p.id WHERE m.active AND m.user_id=%s
        GROUP BY p.id, m.role ORDER BY p.id DESC
    """,
        (user["id"],),
    ).fetchall()


def accessible_project(project_id: int, user=Depends(signed_in), db=Depends(database)):
    project = db.execute(
        """
        SELECT p.*, m.role FROM projects p JOIN project_members m ON m.project_id=p.id
        WHERE p.id=%s AND m.active AND m.user_id=%s
    """,
        (project_id, user["id"]),
    ).fetchone()
    if not project:
        raise HTTPException(404, "Проект не найден")
    return project


@router.get("/")
def projects(request: Request, user=Depends(signed_in), db=Depends(database)):
    return page(request, "projects", user=user, projects=projects_for(db, user))


def account_directory(db):
    return db.execute(
        "SELECT id, display_name, email FROM users ORDER BY lower(display_name), email"
    ).fetchall()


@router.get("/projects/new")
def project_form(request: Request, user=Depends(signed_in), db=Depends(database)):
    return page(
        request,
        "project_form",
        user=user,
        accounts=account_directory(db),
        selected={},
        roles=MEMBER_ROLES,
    )


@router.post("/projects/new")
def create_project(
    request: Request, user=Depends(signed_in), form=Depends(submitted), db=Depends(database)
):
    values, errors = read_fields(
        form, ("name", "current_version"), ("description", "repository_url")
    )
    if values["repository_url"]:
        try:
            url = urlsplit(values["repository_url"])
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValueError()
        except ValueError:
            errors["repository_url"] = "Введите ссылку с http:// или https://."
    accounts = account_directory(db)
    available = {str(a["id"]): a["id"] for a in accounts}
    members = {user["id"]: "Тимлид"}
    for key in form.getlist("member_id"):
        member_id = available.get(key)
        role = form.get(f"role_{key}")
        if member_id is None or member_id in members or role not in MEMBER_ROLES:
            errors["members"] = "Проверьте выбранных участников и их роли."
            continue
        members[member_id] = role
    if errors:
        return page(
            request,
            "project_form",
            code=422,
            user=user,
            values=values,
            errors=errors,
            accounts=accounts,
            selected=members,
            roles=MEMBER_ROLES,
        )
    with db.transaction():
        project = db.execute(
            """
            INSERT INTO projects (name,current_version,description,repository_url)
            VALUES (%(name)s,%(current_version)s,%(description)s,%(repository_url)s) RETURNING id
        """,
            values,
        ).fetchone()
        with db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO project_members (project_id,user_id,role) VALUES (%s,%s,%s)",
                [(project["id"], member_id, role) for member_id, role in members.items()],
            )
    return redirect("/")


def lock_project(db, project_id):
    db.execute("SELECT id FROM projects WHERE id=%s FOR UPDATE", (project_id,))


def team_page(request, db, project, user, error="", code=200):
    members = db.execute(
        """
        SELECT u.id, u.email, u.display_name, m.role FROM project_members m
        JOIN users u ON u.id=m.user_id WHERE m.project_id=%s AND m.active
        ORDER BY u.display_name, u.email
    """,
        (project["id"],),
    ).fetchall()
    active = {m["id"] for m in members}
    candidates = (
        [u for u in account_directory(db) if u["id"] not in active]
        if project["role"] == "Тимлид"
        else []
    )
    return page(
        request,
        "team",
        project=project,
        user=user,
        members=members,
        candidates=candidates,
        roles=MEMBER_ROLES,
        error=error,
        code=code,
    )


@router.get("/projects/{project_id}/team")
def team(
    request: Request,
    project=Depends(accessible_project),
    user=Depends(signed_in),
    db=Depends(database),
):
    return team_page(request, db, project, user)


@router.post("/projects/{project_id}/team")
def edit_team(
    request: Request,
    project=Depends(accessible_project),
    user=Depends(signed_in),
    db=Depends(database),
    form=Depends(submitted),
):
    project_id = project["id"]
    with db.transaction():
        lock_project(db, project_id)
        if accessible_project(project_id, user, db)["role"] != "Тимлид":
            raise HTTPException(403, "Командой управляет тимлид")
        action, role = form.get("action"), form.get("role")
        target = db.execute(
            "SELECT id FROM users WHERE id::text=%s", (form.get("member", ""),)
        ).fetchone()
        if (
            not target
            or action not in ("add", "role", "remove")
            or (action != "remove" and role not in MEMBER_ROLES)
        ):
            return team_page(request, db, project, user, "Проверьте участника и роль.", 422)
        member_id = target["id"]
        member = db.execute(
            "SELECT role, active FROM project_members WHERE project_id=%s AND user_id=%s",
            (project_id, member_id),
        ).fetchone()
        active = member and member["active"]
        if (
            (action == "add" and active)
            or (action != "add" and not active)
            or (active and member["role"] == "Тимлид")
        ):
            return team_page(
                request, db, project, user, "Состав команды изменился или выбран тимлид.", 409
            )
        if action != "add":
            pending = db.execute(
                """
                SELECT b.number FROM bugs b LEFT JOIN fix_plans p ON p.bug_id=b.id
                WHERE b.project_id=%s AND b.status NOT IN ('Закрыт','Отклонён') AND
                ((p.assignee_id=%s AND (%s OR %s <> 'Разработчик')) OR
                 (b.reporter_id=%s AND %s)) LIMIT 1
            """,
                (project_id, member_id, action == "remove", role or "", member_id, action == "remove"),
            ).fetchone()
            if pending:
                return team_page(
                    request,
                    db,
                    project,
                    user,
                    f"Участник нужен для открытого бага #{pending['number']}.",
                    409,
                )
        if action == "remove":
            db.execute(
                "UPDATE project_members SET active=false WHERE project_id=%s AND user_id=%s",
                (project_id, member_id),
            )
        else:
            db.execute(
                """
                INSERT INTO project_members (project_id,user_id,role) VALUES (%s,%s,%s)
                ON CONFLICT (project_id,user_id) DO UPDATE SET role=excluded.role, active=true
            """,
                (project_id, member_id, role),
            )
    return redirect(f"/projects/{project_id}/team")
