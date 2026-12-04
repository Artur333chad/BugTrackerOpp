from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from .auth import signed_in
from .db import database
from .forms import page, read_fields, redirect, submitted

router = APIRouter()
ROLES = ("Тимлид", "Разработчик", "Тестировщик")


def projects_for(db, user):
    return db.execute(
        """
        SELECT p.*, m.role, count(b.id) AS total,
               count(b.id) FILTER (WHERE b.status <> 'Закрыт') AS open_count
        FROM projects p JOIN project_members m ON m.project_id=p.id
        LEFT JOIN bugs b ON b.project_id=p.id WHERE m.user_id=%s
        GROUP BY p.id, m.role ORDER BY p.id DESC
    """,
        (user["id"],),
    ).fetchall()


def accessible_project(project_id: int, user=Depends(signed_in), db=Depends(database)):
    project = db.execute(
        """
        SELECT p.*, m.role FROM projects p JOIN project_members m ON m.project_id=p.id
        WHERE p.id=%s AND m.user_id=%s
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


def team_lead(user=Depends(signed_in)):
    if not user["can_create_project"]:
        raise HTTPException(403, "Создавать проекты может только тимлид")
    return user


@router.get("/projects/new")
def project_form(request: Request, user=Depends(team_lead), db=Depends(database)):
    return page(
        request, "project_form", user=user, accounts=account_directory(db), selected={}, roles=ROLES
    )


@router.post("/projects/new")
def create_project(
    request: Request, user=Depends(team_lead), form=Depends(submitted), db=Depends(database)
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
        uid = available.get(key)
        role = form.get(f"role_{key}")
        if uid is None or uid in members or role not in ROLES:
            errors["members"] = "Проверьте выбранных участников и их роли."
            continue
        members[uid] = role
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
            roles=ROLES,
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
                "INSERT INTO project_members VALUES (%s,%s,%s)",
                [(project["id"], uid, role) for uid, role in members.items()],
            )
    return redirect("/")
