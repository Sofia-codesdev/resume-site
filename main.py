import csv
import hashlib
import os
import shutil
import time
import uuid
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI()

os.makedirs("static/avatars", exist_ok=True)
os.makedirs("static/uploads", exist_ok=True)
os.makedirs("templates", exist_ok=True)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

USERS_FILE = "users.csv"
DATA_FILE = "data.csv"
LOGS_FILE = "logs"
SESSION_TIMEOUT = 300  # 5 минут
SESSION_COOKIE = "resume_session"  # новое имя, чтобы старые cookie браузера не мешали

ALLOWED_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

SESSIONS = {}


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def save_image(upload: Optional[UploadFile], folder: str, prefix: str) -> str:
    """Сохраняет картинку и возвращает путь для браузера. Пустая строка, если файла нет или формат не картинка."""
    if not upload or not upload.filename:
        return ""
    ext = os.path.splitext(upload.filename)[1].lower()
    if ext not in ALLOWED_IMAGE_EXT:
        return ""
    filename = f"{prefix}_{uuid.uuid4().hex[:6]}{ext}"
    file_location = f"{folder}/{filename}"
    with open(file_location, "wb") as buffer:
        shutil.copyfileobj(upload.file, buffer)
    return f"/{file_location}"


def log_action(username: str, action: str, path: str):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOGS_FILE, mode="a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] User: {username} | Path: {path} | Action: {action}\n")


def init_files():
    if not os.path.exists(USERS_FILE):
        with open(USERS_FILE, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["username", "password_hash", "avatar", "role"])
            # ИЗМЕНЕНИЕ: Пароль теперь "1"
            writer.writerow(["admin", hash_password("1"), "/static/avatars/default.png", "admin"])

    if not os.path.exists(DATA_FILE):
        with open(DATA_FILE, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "type", "title", "content", "image", "author", "created_at"])
            writer.writerow([
                str(uuid.uuid4()), "bio", "Иван Иванов — Python & FastAPI Разработчик",
                "Создаю надёжные веб-приложения и самые неудобные формы авторизации в мире.",
                "", "admin", datetime.now().strftime("%Y-%m-%d %H:%M")
            ])
            writer.writerow([
                str(uuid.uuid4()), "project", "Портфолио на чистом CSV",
                "Уникальный проект без использования баз данных. Всё хранится в текстовых файлах.",
                "", "admin", datetime.now().strftime("%Y-%m-%d %H:%M")
            ])


init_files()


def get_users():
    users = {}
    with open(USERS_FILE, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            users[row["username"]] = row
    return users


def save_user(username: str, password_hash: str, avatar: str, role: str = "reader"):
    with open(USERS_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([username, password_hash, avatar, role])


def update_user_avatar(username: str, new_avatar: str):
    users = list(get_users().values())
    for u in users:
        if u["username"] == username:
            u["avatar"] = new_avatar
    with open(USERS_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["username", "password_hash", "avatar", "role"])
        writer.writeheader()
        writer.writerows(users)


def get_data():
    items = []
    with open(DATA_FILE, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            items.append(row)
    return items


def add_data_item(item_type: str, title: str, content: str, image: str, author: str):
    with open(DATA_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            str(uuid.uuid4()), item_type, title, content, image, author,
            datetime.now().strftime("%Y-%m-%d %H:%M")
        ])


def update_bio(title: str, content: str, image: str):
    items = get_data()
    for item in items:
        if item["type"] == "bio":
            item["title"] = title
            item["content"] = content
            if image:
                item["image"] = image
    with open(DATA_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "type", "title", "content", "image", "author", "created_at"])
        writer.writeheader()
        writer.writerows(items)


def delete_data_item(item_id: str):
    items = [item for item in get_data() if item["id"] != item_id]
    with open(DATA_FILE, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "type", "title", "content", "image", "author", "created_at"])
        writer.writeheader()
        writer.writerows(items)


def get_current_user(request: Request) -> Optional[dict]:
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id or session_id not in SESSIONS:
        return None

    session = SESSIONS[session_id]
    if time.time() - session["last_active"] > SESSION_TIMEOUT:
        log_action(session["username"], "Session expired (5 min timeout)", request.url.path)
        del SESSIONS[session_id]
        return None

    session["last_active"] = time.time()
    users = get_users()
    return users.get(session["username"])


@app.middleware("http")
async def log_requests_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/static"):
        session_id = request.cookies.get(SESSION_COOKIE)
        username = SESSIONS[session_id]["username"] if session_id in SESSIONS else "Anonymous"
        log_action(username, f"Visited page ({request.method})", path)
    response = await call_next(request)
    return response


@app.exception_handler(404)
async def custom_404_handler(request: Request, exc):
    user = get_current_user(request)
    return templates.TemplateResponse(request=request, name="404.html", context={"user": user}, status_code=404)


@app.exception_handler(403)
async def custom_403_handler(request: Request, exc):
    user = get_current_user(request)
    detail = getattr(exc, "detail", "")
    message = detail if detail and detail != "Forbidden" else ""
    return templates.TemplateResponse(
        request=request, name="403.html", context={"user": user, "message": message}, status_code=403
    )


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    all_data = get_data()
    bio = next((x for x in all_data if x["type"] == "bio"), {"title": "", "content": "", "image": ""})
    projects = [x for x in all_data if x["type"] == "project"]
    comments = [x for x in all_data if x["type"] == "comment"]

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"user": user, "bio": bio, "projects": projects, "comments": comments}
    )


@app.post("/comment")
async def post_comment(request: Request, content: str = Form(...)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] != "admin":
        log_action(user["username"], "Attempted to post comment without permission", "/comment")
        raise HTTPException(status_code=403, detail="Читатели не могут оставлять комментарии")

    add_data_item("comment", "Комментарий", content, "", user["username"])
    log_action(user["username"], "Added a comment", "/comment")
    return RedirectResponse(url="/", status_code=303)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": error})


@app.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    users = get_users()
    user = users.get(username)

    if not user or user["password_hash"] != hash_password(password):
        log_action(username, "Failed login attempt", "/login")
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Неверный логин или неверно собранный пароль!"}
        )

    session_id = str(uuid.uuid4())
    SESSIONS[session_id] = {
        "username": username,
        "role": user["role"],
        "last_active": time.time()
    }
    log_action(username, "Successfully logged in", "/login")

    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(key=SESSION_COOKIE, value=session_id, httponly=True, samesite="lax")
    return response


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, error: str = ""):
    return templates.TemplateResponse(request=request, name="register.html", context={"error": error})


@app.post("/register")
async def register_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    avatar: Optional[UploadFile] = File(None)
):
    users = get_users()
    if username in users:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "Пользователь с таким логином уже существует!"}
        )

    avatar_path = save_image(avatar, "static/avatars", "user") or "/static/avatars/default.png"

    save_user(username, hash_password(password), avatar_path, role="reader")
    log_action(username, "Registered new account (role: reader)", "/register")

    return RedirectResponse(url="/login", status_code=303)


@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    return templates.TemplateResponse(request=request, name="profile.html", context={"user": user})


@app.post("/profile/avatar")
async def change_avatar(request: Request, avatar: UploadFile = File(...)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    new_path = save_image(avatar, "static/avatars", "user")
    if new_path:
        update_user_avatar(user["username"], new_path)
        log_action(user["username"], "Updated profile avatar", "/profile/avatar")

    return RedirectResponse(url="/profile", status_code=303)


@app.get("/edit", response_class=HTMLResponse)
async def edit_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if user["role"] != "admin":
        log_action(user["username"], "Unauthorized access attempt to /edit", "/edit")
        raise HTTPException(status_code=403, detail="Страница редактирования доступна только администратору.")

    all_data = get_data()
    bio = next((x for x in all_data if x["type"] == "bio"), {"title": "", "content": "", "image": ""})
    projects = [x for x in all_data if x["type"] == "project"]
    comments = [x for x in all_data if x["type"] == "comment"]

    return templates.TemplateResponse(
        request=request,
        name="edit.html",
        context={"user": user, "bio": bio, "projects": projects, "comments": comments}
    )


@app.post("/edit/bio")
async def edit_bio_submit(
    request: Request,
    title: str = Form(...),
    content: str = Form(...),
    image: Optional[UploadFile] = File(None)
):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403)

    img_path = save_image(image, "static/uploads", "bio")

    update_bio(title, content, img_path)
    log_action(user["username"], "Updated resume bio", "/edit/bio")
    return RedirectResponse(url="/edit", status_code=303)


@app.post("/edit/project")
async def add_project_submit(
    request: Request,
    title: str = Form(...),
    content: str = Form(...),
    image: Optional[UploadFile] = File(None)
):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403)

    img_path = save_image(image, "static/uploads", "proj")

    add_data_item("project", title, content, img_path, user["username"])
    log_action(user["username"], f"Added project: {title}", "/edit/project")
    return RedirectResponse(url="/edit", status_code=303)


@app.post("/edit/delete/{item_id}")
async def delete_item_submit(request: Request, item_id: str):
    user = get_current_user(request)
    if not user or user["role"] != "admin":
        raise HTTPException(status_code=403)

    delete_data_item(item_id)
    log_action(user["username"], f"Deleted item ID: {item_id}", f"/edit/delete/{item_id}")
    return RedirectResponse(url="/edit", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    session_id = request.cookies.get(SESSION_COOKIE)
    if session_id and session_id in SESSIONS:
        username = SESSIONS[session_id]["username"]
        log_action(username, "Logged out", "/logout")
        del SESSIONS[session_id]

    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


# Блок для удобного запуска
if __name__ == "__main__":
    import uvicorn

    print("Запуск сервера... Откройте http://127.0.0.1:8000 в браузере.")
    print("Логин: admin | Пароль для сборки в игре: 1")
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
