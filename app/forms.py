from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from .db import ROOT

templates = Jinja2Templates(directory=ROOT / "templates")


async def submitted(request: Request):
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Недопустимый источник формы")
    async with request.form(max_files=6, max_fields=32) as form:
        yield form


def page(request, template, *, code=200, **data):
    context = {"values": {}, "errors": {}, **data}
    return templates.TemplateResponse(
        request,
        template + ".html",
        context,
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


def read_fields(form, required, optional=()):
    values, errors = {}, {}
    for name in (*required, *optional):
        raw = form.get(name, "")
        value = raw.strip() if isinstance(raw, str) else ""
        values[name] = value
        if not value and name in required:
            errors[name] = "Заполните поле."
        elif len(value) > 8000 or "\x00" in value:
            errors[name] = "Введите текст длиной до 8000 символов без нулевого байта."
    return values, errors


def redirect(path):
    return RedirectResponse(path, status_code=303)
