from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from starlette.datastructures import UploadFile

from .forms import read_fields


NEW = "Новый"
INFO = "Требует уточнения"
PLANNED = "Запланирован"
WORK = "В работе"
REVIEW = "На проверке"
CLOSED = "Закрыт"
REJECTED = "Отклонён"
STATUSES = (NEW, INFO, PLANNED, WORK, REVIEW, CLOSED, REJECTED)
PRIORITIES = ("Низкий", "Средний", "Высокий", "Критический")

# Кнопка, новый статус и обязательные поля формы.
ACTIONS = {
    "clarification": ("Запрос уточнения", INFO, ("question",)),
    "reply": ("Ответ автора", NEW, ("answer",)),
    "reject": ("Отклонение заявки", REJECTED, ("reason",)),
    "plan": (
        "Планирование",
        PLANNED,
        ("priority", "assignee", "start_date", "deadline", "rationale"),
    ),
    "replan": (
        "Изменение плана",
        None,
        ("priority", "assignee", "start_date", "deadline", "rationale", "reason"),
    ),
    "start": ("Начало работы", WORK, ()),
    "submit": ("Исправление передано на проверку", REVIEW, ("summary", "release", "commit_url")),
    "return": ("Возврат на доработку", WORK, ("version", "result")),
    "close": ("Исправление подтверждено", CLOSED, ("version", "result")),
}


def available_actions(bug, role, user_id, plan):
    status = bug["status"]
    if status == NEW and role == "Тимлид":
        return ("plan", "clarification", "reject")
    if status == INFO and user_id == bug["reporter_id"]:
        return ("reply",)
    if status in (PLANNED, WORK) and plan:
        if role == "Тимлид":
            return ("replan",)
        if role == "Разработчик" and user_id == plan["assignee_id"]:
            return ("start",) if status == PLANNED else ("submit",)
    if status == REVIEW and role == "Тестировщик":
        return ("close", "return")
    return ()


def uploads(form, errors):
    files = [f for f in form.getlist("files") if isinstance(f, UploadFile) and f.filename]
    if len(files) > 5 or any(f.size > 5 * 1024**2 for f in files):
        errors["files"] = "Можно приложить до пяти файлов размером до 5 МиБ каждый."
    return files


def record_event(db, bug_id, project_id, user_id, action, reason, changes, files=()):
    event = db.execute(
        """
        INSERT INTO bug_history (bug_id, project_id, author_id, action, reason, initial_values)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
    """,
        (bug_id, project_id, user_id, action, reason, Jsonb(changes)),
    ).fetchone()
    for f in files:
        db.execute(
            "INSERT INTO attachments (bug_id,event_id,filename,content) VALUES (%s,%s,%s,%s)",
            (bug_id, event["id"], Path(f.filename).name, f.file.read()),
        )


def current_plan(db, bug_id):
    return db.execute(
        """
        SELECT p.*, u.display_name AS assignee FROM fix_plans p
        JOIN users u ON u.id=p.assignee_id WHERE bug_id=%s
    """,
        (bug_id,),
    ).fetchone()


def validate_plan(db, project_id, values, errors):
    if values["priority"] not in PRIORITIES:
        errors["priority"] = "Выберите приоритет."
    developer = db.execute(
        """
        SELECT user_id FROM project_members WHERE project_id=%s AND user_id::text=%s
        AND active AND role='Разработчик'
    """,
        (project_id, values["assignee"]),
    ).fetchone()
    if not developer:
        errors["assignee"] = "Выберите разработчика этого проекта."
    dates = {}
    for key in ("start_date", "deadline"):
        try:
            dates[key] = date.fromisoformat(values[key])
        except ValueError:
            errors[key] = "Укажите дату."
    if len(dates) == 2 and dates["deadline"] < dates["start_date"]:
        errors["deadline"] = "Дедлайн должен быть не раньше начала."


def save_plan(db, project_id, bug_id, plan, values):
    db.execute(
        """
        INSERT INTO fix_plans (bug_id,project_id,assignee_id,priority,start_date,deadline,rationale)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (bug_id) DO UPDATE SET
        assignee_id=excluded.assignee_id, priority=excluded.priority, start_date=excluded.start_date,
        deadline=excluded.deadline, rationale=excluded.rationale
    """,
        (
            bug_id,
            project_id,
            values["assignee"],
            values["priority"],
            values["start_date"],
            values["deadline"],
            values["rationale"],
        ),
    )
    changes = {}
    updated = current_plan(db, bug_id)
    for key, label in (
        ("assignee", "Ответственный"),
        ("assignee_id", "ID исполнителя"),
        ("priority", "Приоритет"),
        ("start_date", "Начало"),
        ("deadline", "Дедлайн"),
        ("rationale", "Основание"),
    ):
        before = str(plan[key]) if plan else ""
        after = str(updated[key])
        if before != after:
            changes[label] = [before, after]
    return changes


def submit_fix(db, project_id, bug_id, user_id, values):
    db.execute(
        """
        INSERT INTO fix_attempts (bug_id,project_id,developer_id,summary,release,commit_url,comment)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
    """,
        (
            bug_id,
            project_id,
            user_id,
            values["summary"],
            values["release"],
            values["commit_url"],
            values["comment"],
        ),
    )


def verify_fix(db, project_id, bug_id, user_id, values, passed):
    attempt = db.execute(
        "SELECT id FROM fix_attempts WHERE bug_id=%s ORDER BY id DESC LIMIT 1", (bug_id,)
    ).fetchone()
    if not attempt:
        raise HTTPException(409, "Нет переданного исправления")
    db.execute(
        """
        INSERT INTO verifications (attempt_id,project_id,tester_id,version,result,passed)
        VALUES (%s,%s,%s,%s,%s,%s)
    """,
        (
            attempt["id"],
            project_id,
            user_id,
            values["version"],
            values["result"],
            passed,
        ),
    )


def save_transition(db, project_id, user, bug, plan, action, form):
    title, target, required = ACTIONS[action]
    optional = ("comment",) if action == "submit" else ()
    values, errors = read_fields(form, required, optional)
    files = uploads(form, errors) if action in ("reply", "close", "return") else []
    if action in ("plan", "replan"):
        validate_plan(db, project_id, values, errors)
    if action == "submit":
        try:
            url = urlsplit(values["commit_url"])
            if (
                url.scheme not in ("https", "http")
                or not url.hostname
                or any(c.isspace() for c in values["commit_url"])
            ):
                raise ValueError()
        except ValueError:
            errors["commit_url"] = "Введите полную HTTP(S)-ссылку на коммит или MR."
    if errors:
        return values, errors

    bug_id = bug["id"]
    user_id = user["id"]
    new_status = target or bug["status"]
    changes = {"Статус": [bug["status"], new_status]}
    reason = ""
    for field in ("reason", "question", "answer", "rationale", "result", "summary"):
        if field in values:
            reason = values[field]
            break

    if action in ("plan", "replan"):
        changes.update(save_plan(db, project_id, bug_id, plan, values))
    elif action == "submit":
        submit_fix(db, project_id, bug_id, user_id, values)
        changes["Релиз"] = ["", values["release"]]
        changes["Коммит / MR"] = ["", values["commit_url"]]
    elif action in ("close", "return"):
        verify_fix(db, project_id, bug_id, user_id, values, passed=action == "close")
        changes["Проверенная версия"] = ["", values["version"]]

    db.execute(
        "UPDATE bugs SET status=%s, revision=revision+1 WHERE id=%s",
        (new_status, bug_id),
    )
    record_event(db, bug_id, project_id, user_id, title, reason, changes, files)
    return values, {}
