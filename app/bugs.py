from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb
from starlette.datastructures import UploadFile

from .auth import signed_in
from .db import database
from .forms import page, read_fields, redirect, submitted
from .projects import accessible_project, projects_for

router = APIRouter()


PRIORITIES = ("Низкий", "Средний", "Высокий", "Критический")
ENVIRONMENTS = (
    "Windows 11, Chrome",
    "Windows 11, Firefox",
    "macOS, Safari",
    "Linux, Firefox",
    "Android, Chrome",
    "iOS, Safari",
)
REPORTER_ROLES = {"Разработчик", "Тестировщик"}


@router.get("/bugs")
@router.get("/projects/{project_id}/bugs")
def bugs(
    request: Request, project_id: int | None = None, user=Depends(signed_in), db=Depends(database)
):
    project = accessible_project(project_id, user, db) if project_id is not None else None
    rows = db.execute(
        """
        SELECT b.*, p.name AS project_name FROM bugs b JOIN projects p ON p.id=b.project_id
        JOIN project_members m ON m.project_id=p.id WHERE m.user_id=%s
        AND (%s::int IS NULL OR p.id=%s) ORDER BY b.id DESC
    """,
        (user["id"], project_id, project_id),
    ).fetchall()
    return page(
        request,
        "bugs",
        project=project,
        user=user,
        bugs=rows,
        priorities=PRIORITIES,
        can_report=bool(project and project["role"] in REPORTER_ROLES),
    )


def reporting_project(project_id: int, user=Depends(signed_in), db=Depends(database)):
    project = accessible_project(project_id, user, db)
    if project["role"] not in REPORTER_ROLES:
        raise HTTPException(403, "Регистрировать баги могут разработчик и тестировщик проекта")
    return project


def reporting_projects(db, user):
    return [p for p in projects_for(db, user) if p["role"] in REPORTER_ROLES]


@router.get("/projects/{project_id}/bugs/new")
def bug_form(
    request: Request,
    project=Depends(reporting_project),
    user=Depends(signed_in),
    db=Depends(database),
):
    return page(
        request,
        "bug_form",
        priorities=PRIORITIES,
        environments=ENVIRONMENTS,
        project=project,
        projects=reporting_projects(db, user),
        user=user,
        values={"version": project["current_version"]},
    )


@router.post("/projects/{project_id}/bugs/new")
def create_bug(
    request: Request,
    project=Depends(reporting_project),
    user=Depends(signed_in),
    form=Depends(submitted),
    db=Depends(database),
):
    selected = form.get("selected_project", str(project["id"]))
    if (
        not isinstance(selected, str)
        or not selected.isascii()
        or not selected.isdecimal()
        or len(selected) > 10
    ):
        raise HTTPException(422, "Выберите проект из списка")
    if int(selected) != project["id"]:
        project = reporting_project(int(selected), user, db)
    values, errors = read_fields(
        form,
        ("title", "description", "steps", "expected", "actual", "version"),
        ("priority", "environment"),
    )
    if values["priority"] and values["priority"] not in PRIORITIES:
        errors["priority"] = "Выберите приоритет из списка."
    if values["environment"] and values["environment"] not in ENVIRONMENTS:
        errors["environment"] = "Выберите окружение из списка."
    files = []
    for item in form.getlist("files"):
        if not isinstance(item, UploadFile) or not item.filename:
            continue
        if len(files) == 5 or item.size > 5 * 1024**2:
            errors["files"] = "Можно добавить до пяти файлов размером до 5 МиБ каждый."
            break
        files.append(item)
    if errors:
        return page(
            request,
            "bug_form",
            priorities=PRIORITIES,
            environments=ENVIRONMENTS,
            code=422,
            project=project,
            user=user,
            projects=reporting_projects(db, user),
            values=values,
            errors=errors,
        )
    with db.transaction():
        counter = db.execute(
            "UPDATE projects SET next_number=next_number+1 WHERE id=%s RETURNING next_number-1 AS n",
            (project["id"],),
        ).fetchone()
        bug = db.execute(
            """
            INSERT INTO bugs (project_id,reporter_id,number,title,description,steps,expected,actual,version,priority,environment)
            VALUES (%(project)s,%(reporter)s,%(number)s,%(title)s,%(description)s,%(steps)s,%(expected)s,
                    %(actual)s,%(version)s,%(priority)s,%(environment)s) RETURNING id, number
        """,
            dict(values, project=project["id"], reporter=user["id"], number=counter["n"]),
        ).fetchone()
        initial_values = dict(
            values, number=bug["number"], status="Новый", project_id=project["id"]
        )
        db.execute(
            """
            INSERT INTO bug_history (bug_id, author_id, action, initial_values)
            VALUES (%s, %s, 'Регистрация', %s)
        """,
            (bug["id"], user["id"], Jsonb(initial_values)),
        )
        for item in files:
            db.execute(
                "INSERT INTO attachments (bug_id,filename,content) VALUES (%s,%s,%s)",
                (bug["id"], Path(item.filename).name, item.file.read()),
            )
    return redirect(f"/projects/{project['id']}/bugs/{bug['number']}")


@router.get("/projects/{project_id}/bugs/{number}")
def bug_detail(
    request: Request,
    number: int,
    project=Depends(accessible_project),
    user=Depends(signed_in),
    db=Depends(database),
):
    bug = db.execute(
        """
        SELECT b.*, u.display_name FROM bugs b JOIN users u ON u.id=b.reporter_id
        WHERE b.project_id=%s AND b.number=%s
    """,
        (project["id"], number),
    ).fetchone()
    if not bug:
        raise HTTPException(404, "Баг не найден")
    files = db.execute(
        "SELECT id, filename FROM attachments WHERE bug_id=%s ORDER BY id", (bug["id"],)
    ).fetchall()
    return page(request, "bug_detail", user=user, project=project, bug=bug, files=files)


@router.get("/projects/{project_id}/files/{file_id}")
def download(file_id: int, project=Depends(accessible_project), db=Depends(database)):
    item = db.execute(
        """
        SELECT a.* FROM attachments a JOIN bugs b ON b.id=a.bug_id WHERE a.id=%s AND b.project_id=%s
    """,
        (file_id, project["id"]),
    ).fetchone()
    if not item:
        raise HTTPException(404, "Файл не найден")
    return Response(
        bytes(item["content"]),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(item["filename"], safe=""),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
