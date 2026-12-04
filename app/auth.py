from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request

from .db import database
from .forms import page, read_fields, redirect, submitted

router = APIRouter()
hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe())


def digest(token):
    return sha256(token.encode()).hexdigest()


def signed_in(request: Request, db=Depends(database)):
    token = request.cookies.get("session", "")
    user = db.execute(
        """
        SELECT u.id, u.display_name,
               u.can_start_project OR EXISTS (
                   SELECT 1 FROM project_members m
                   WHERE m.user_id = u.id AND m.role = 'Тимлид'
               ) AS can_create_project
        FROM users u JOIN sessions s ON s.user_id = u.id
        WHERE s.token_hash = %s AND s.expires_at > now()
    """,
        (digest(token),),
    ).fetchone()
    if not user:
        raise HTTPException(303, headers={"Location": "/login"})
    return user


@router.get("/login")
@router.get("/register")
def auth_page(request: Request):
    return page(request, "auth", register=request.url.path == "/register")


@router.post("/login")
@router.post("/register")
def authenticate(request: Request, form=Depends(submitted), db=Depends(database)):
    register = request.url.path == "/register"
    fields = ("email", "display_name") if register else ("email",)
    values, errors = read_fields(form, fields)
    try:
        email = validate_email(values["email"], check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        errors["email"] = "Введите корректный адрес почты."
    password = form.get("password", "")
    if not isinstance(password, str) or not 1 <= len(password) <= 256:
        errors["password"] = "Введите пароль длиной до 256 символов."
    elif register and len(password) < 8:
        errors["password"] = "Используйте минимум 8 символов."
    with db.transaction():
        if not errors and register:
            account = db.execute(
                """
                INSERT INTO users (email, display_name, password_hash) VALUES (%s,%s,%s)
                ON CONFLICT (email) DO NOTHING RETURNING id
            """,
                (email, values["display_name"], hasher.hash(password)),
            ).fetchone()
            if not account:
                errors["email"] = "Этот адрес уже зарегистрирован."
        elif not errors:
            account = db.execute(
                "SELECT id, password_hash FROM users WHERE email=%s", (email,)
            ).fetchone()
            try:
                hasher.verify(account["password_hash"] if account else dummy_hash, password)
            except VerifyMismatchError:
                errors["password"] = "Неверная почта или пароль."
        if errors:
            return page(request, "auth", code=422, register=register, values=values, errors=errors)
        token = token_urlsafe(32)
        db.execute(
            "DELETE FROM sessions WHERE expires_at <= now() OR token_hash=%s",
            (digest(request.cookies.get("session", "")),),
        )
        db.execute(
            "INSERT INTO sessions (token_hash,user_id) VALUES (%s,%s)",
            (digest(token), account["id"]),
        )
    response = redirect("/")
    response.set_cookie(
        "session",
        token,
        httponly=True,
        samesite="lax",
        max_age=604800,
        secure=request.url.scheme == "https",
    )
    return response


@router.post("/logout")
def logout(request: Request, form=Depends(submitted), db=Depends(database)):
    db.execute(
        "DELETE FROM sessions WHERE token_hash=%s", (digest(request.cookies.get("session", "")),)
    )
    response = redirect("/login")
    response.delete_cookie("session")
    return response
