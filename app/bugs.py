from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from .auth import signed_in
from .db import database
from .forms import page, read_fields, redirect, submitted
from .projects import accessible_project, projects_for, lock_project
from .workflow import (
    ACTIONS,
    PRIORITIES,
    STATUSES,
    available_actions,
    current_plan,
    record_event,
    save_transition,
    uploads,
)

router = APIRouter()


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
        SELECT b.*, p.name AS project_name, COALESCE(fp.priority,b.priority) AS effective_priority,
               fp.deadline, u.display_name AS assignee, fp.assignee_id,
               (fp.deadline < CURRENT_DATE AND b.status NOT IN ('Закрыт','Отклонён')) AS overdue
        FROM bugs b JOIN projects p ON p.id=b.project_id
        LEFT JOIN fix_plans fp ON fp.bug_id=b.id LEFT JOIN users u ON u.id=fp.assignee_id
        JOIN project_members m ON m.project_id=p.id WHERE m.active AND m.user_id=%s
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
        statuses=STATUSES,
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
    files = uploads(form, errors)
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
        lock_project(db, project["id"])
        reporting_project(project["id"], user, db)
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
        record_event(
            db, bug["id"], project["id"], user["id"], "Регистрация", "", initial_values, files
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
    return render_bug(request, db, project, number, user)


def render_bug(request, db, project, number, user, **form_state):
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
        "SELECT id, event_id, filename FROM attachments WHERE bug_id=%s ORDER BY id", (bug["id"],)
    ).fetchall()
    history = db.execute(
        """
        SELECT h.*, u.display_name FROM bug_history h JOIN users u ON u.id=h.author_id
        WHERE h.bug_id=%s ORDER BY h.id
    """,
        (bug["id"],),
    ).fetchall()
    plan = current_plan(db, bug["id"])
    actions = available_actions(bug, project["role"], user["id"], plan)
    developers = (
        db.execute(
            """
        SELECT u.id, u.display_name, u.email FROM users u JOIN project_members m ON m.user_id=u.id
        WHERE m.project_id=%s AND m.active AND m.role='Разработчик' ORDER BY u.display_name,u.email
    """,
            (project["id"],),
        ).fetchall()
        if "plan" in actions or "replan" in actions
        else []
    )
    attempts = db.execute(
        """
        SELECT f.*, u.display_name AS developer, v.version, v.result, v.passed, t.display_name AS tester
        FROM fix_attempts f JOIN users u ON u.id=f.developer_id
        LEFT JOIN verifications v ON v.attempt_id=f.id LEFT JOIN users t ON t.id=v.tester_id
        WHERE f.bug_id=%s ORDER BY f.id DESC
    """,
        (bug["id"],),
    ).fetchall()
    defaults = {"priority": bug["priority"]}
    if plan:
        defaults.update(
            priority=plan["priority"],
            assignee=str(plan["assignee_id"]),
            start_date=plan["start_date"],
            deadline=plan["deadline"],
            rationale=plan["rationale"],
        )
    if attempts:
        defaults["version"] = attempts[0]["release"]
    defaults.update(form_state.pop("values", {}))
    return page(
        request,
        "bug_detail",
        user=user,
        project=project,
        bug=bug,
        files=files,
        history=history,
        plan=plan,
        actions=actions,
        developers=developers,
        attempts=attempts,
        priorities=PRIORITIES,
        values=defaults,
        **form_state,
    )


@router.post("/projects/{project_id}/bugs/{number}/{action}")
def transition(
    request: Request,
    number: int,
    action: str,
    project=Depends(accessible_project),
    user=Depends(signed_in),
    form=Depends(submitted),
    db=Depends(database),
):
    if action not in ACTIONS:
        raise HTTPException(404, "Действие не найдено")
    pid = project["id"]
    with db.transaction():
        lock_project(db, pid)
        project = accessible_project(pid, user, db)
        bug = db.execute(
            "SELECT * FROM bugs WHERE project_id=%s AND number=%s FOR UPDATE", (pid, number)
        ).fetchone()
        if not bug:
            raise HTTPException(404, "Баг не найден")
        revision = form.get("revision")
        if revision != str(bug["revision"]) and not (
            revision is None and action == "clarification" and bug["revision"] == 0
        ):
            return render_bug(
                request,
                db,
                project,
                number,
                user,
                code=409,
                notice="Карточка изменилась. Проверьте текущий статус и план.",
            )
        plan = current_plan(db, bug["id"])
        if action not in available_actions(bug, project["role"], user["id"], plan):
            raise HTTPException(403, "Действие недоступно для вашей роли или статуса бага")
        values, errors = save_transition(db, pid, user, bug, plan, action, form)
        if errors:
            return render_bug(
                request,
                db,
                project,
                number,
                user,
                code=422,
                values=values,
                errors=errors,
                selected_action=action,
            )
    return redirect(f"/projects/{pid}/bugs/{number}")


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
