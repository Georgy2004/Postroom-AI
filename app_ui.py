"""Run with python app_ui.py. One local web app, private MCP, one SQLite store."""

import asyncio
import base64
import binascii
import json
import logging
import os
import re
import secrets
import sqlite3
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager, suppress
from threading import Lock
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

import chat
import github_mcp as gh
import linkedin_agent as writer
import linkedin_api as li
import linkedin_mcp as plugin
import recruiting
import storage as s
from storage import Notice

COOKIE = "postroom_session"
TTL = 7 * 24 * 3600
passwords = PasswordHasher()
locks = [Lock() for _ in range(128)]
attempts = defaultdict(deque)
rate_lock = Lock()
# OAuth and upload URLs can include sensitive values. Avoid logging request URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app):
    s.init()
    task = asyncio.create_task(plugin.monitor())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=s.ROOT / "static"), name="static")
app.include_router(recruiting.router)


def fail(message, code=400):
    return JSONResponse({"error": message}, status_code=code)


@app.middleware("http")
async def security(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method != "GET":
        if (
            request.headers.get("x-postroom") != "1"
            or request.headers.get("origin", li.ORIGIN) != li.ORIGIN
        ):
            return fail("Open the app at its configured address and try again.", 403)
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return fail("Use a JSON request.", 415)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; "
            "base-uri 'none'; object-src 'none'; form-action 'self'",
        }
    )
    return response


@app.exception_handler(Notice)
async def user_error(request, exc):
    return fail(str(exc))


@app.exception_handler(RequestValidationError)
async def bad_input(request, exc):
    return fail("Check the length and format of the fields and try again.", 422)


@app.exception_handler(Exception)
async def generic_error(request, exc):
    return fail("The action could not be completed. Check your current status before trying again.", 500)


@app.get("/")
def home():
    return FileResponse(s.ROOT / "static" / "index.html")


def sid(request: Request):
    return s.digest(request.cookies.get(COOKIE, ""))


def account(request: Request):
    row = s.one("SELECT uid FROM sessions WHERE key=? AND expires>?", sid(request), s.now())
    if not row:
        raise HTTPException(401)
    return row["uid"]


@contextmanager
def exclusive(uid):
    lock = locks[hash(uid) % len(locks)]
    if not lock.acquire(blocking=False):
        raise Notice("An action is already running. Wait for it to finish.")
    try:
        yield
    finally:
        lock.release()


class Login(BaseModel):
    name: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=10, max_length=256)
    create_account: bool = Field(False, alias="register")


@app.post("/api/login")
def login(payload: Login, request: Request, response: Response):
    name = payload.name.strip()
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,40}", name):
        raise Notice("Use 3–40 letters, numbers, dots, hyphens or underscores.")
    with rate_lock:
        q = attempts[request.client.host if request.client else "local"]
        while q and q[0] < s.now() - 60:
            q.popleft()
        if len(q) >= 15:
            raise Notice("Too many sign-in attempts. Wait a minute.")
        q.append(s.now())
    if payload.create_account:
        uid = s.key()
        try:
            s.run("INSERT INTO users VALUES(?,?,?)", uid, name, passwords.hash(payload.password))
        except sqlite3.IntegrityError:
            raise Notice("That username is taken. Sign in or use a different name.") from None
        s.new_chat(uid)
    else:
        row = s.one("SELECT * FROM users WHERE name=?", name)
        try:
            if not row or not passwords.verify(row["password"], payload.password):
                raise Notice("Check your username and password.")
        except VerificationError:
            raise Notice("Check your username and password.") from None
        uid = row["id"]
    token = secrets.token_urlsafe(32)
    s.run("DELETE FROM sessions WHERE key=? OR expires<?", sid(request), s.now())
    s.run("INSERT INTO sessions(key,uid,expires) VALUES(?,?,?)", s.digest(token), uid, s.now() + TTL)
    response.set_cookie(
        COOKIE,
        token,
        max_age=TTL,
        secure=li.ORIGIN.startswith("https://"),
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    s.run("DELETE FROM sessions WHERE key=?", sid(request))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/state")
def state(uid=Depends(account)):
    return {
        "name": s.one("SELECT name FROM users WHERE id=?", uid)["name"],
        "uid": uid,
        "chats": s.many("SELECT id,title FROM chats WHERE uid=? ORDER BY updated DESC,rowid DESC", uid),
        "notes": s.notes(uid),
        "account": li.account(uid),
        "github": gh.account(uid),
        "posts": plugin.tracked(uid),
        "totals": plugin.totals(uid),
        "jobs": recruiting.job_counts(uid),
        "minutes": li.POLL_MINUTES,
        "features": {
            "writing": writer.llm is not None,
            "linkedin": li.configured(),
            "image": writer.img_model is not None,
            "search": bool(os.getenv("TAVILY_API_KEY")),
        },
        "post_types": list(writer.POST_TYPES),
    }


@app.post("/api/chats")
def new_chat(uid=Depends(account)):
    return {"id": s.new_chat(uid)}


@app.get("/api/chats/{cid}")
def get_chat(cid: str, uid=Depends(account)):
    return s.conversation(uid, cid)


@app.delete("/api/chats/{cid}")
def delete_chat(cid: str, uid=Depends(account)):
    with exclusive(uid):
        s.run("DELETE FROM chats WHERE uid=? AND id=?", uid, cid)
        if not s.one("SELECT 1 FROM chats WHERE uid=?", uid):
            s.new_chat(uid)
    return {"ok": True}


@app.post("/api/github/connect")
def github_connect(payload: gh.Credentials, uid=Depends(account)):
    with exclusive(uid):
        return gh.connect(uid, payload.token.get_secret_value())


@app.post("/api/github/disconnect")
def github_disconnect(uid=Depends(account)):
    with exclusive(uid):
        gh.disconnect(uid)
    return {"ok": True}


@app.get("/api/github/repos")
def github_repos(uid=Depends(account)):
    return gh.repositories(uid)


class Repository(BaseModel):
    repo: str = Field(min_length=1, max_length=250)


@app.post("/api/github/preview")
def github_preview(payload: Repository, uid=Depends(account)):
    gh.guard(payload.repo)
    with exclusive(uid):
        return gh.preview(uid, payload.repo)


class Options(BaseModel):
    full: bool = False
    web: bool = False
    image: bool = False
    ask: bool = True
    post_type: str = Field(default="", max_length=40)
    style: str = Field(default="", max_length=350)


class Message(BaseModel):
    edit_mid: int | None = None
    image_data: str = Field(default="", max_length=7000000)
    image_mime: str = Field(default="", max_length=30)
    github: gh.Selection | None = None
    text: str = Field(min_length=1, max_length=8500)
    options: Options = Field(default_factory=Options)
    filename: str = Field(default="", max_length=255)
    source: str = Field(default="", max_length=600000)


@app.post("/api/chats/{cid}/messages")
def send(cid: str, payload: Message, uid=Depends(account)):
    text = payload.text.strip()
    gh.guard(
        "\n".join(
            (text, payload.options.style, payload.options.post_type, payload.source, payload.filename)
        )
    )
    if payload.github and payload.source:
        raise Notice("Choose a GitHub project or an attachment for this draft.")
    source = ""
    if payload.source:
        if not payload.filename.lower().endswith((".txt", ".md", ".ipynb")):
            raise Notice("Attach a text, Markdown or notebook file.")
        try:
            source = writer.read_source(payload.filename, payload.source)
        except (KeyError, ValueError, TypeError, AttributeError):
            raise Notice("This notebook could not be read.") from None
    image_bytes = None
    if payload.image_data:
        if payload.source or payload.github:
            raise Notice("Choose one attachment at a time.")
        try:
            image_bytes = base64.b64decode(payload.image_data, validate=True)
        except (ValueError, binascii.Error):
            raise Notice("Invalid image.") from None
        signatures = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF"}
        if payload.image_mime not in signatures or not image_bytes.startswith(signatures[payload.image_mime]) or len(image_bytes)>5*1024*1024 or (payload.image_mime=="image/webp" and image_bytes[8:12]!=b"WEBP"):
            raise Notice("Choose a valid PNG, JPEG or WebP under 5 MB.")
    with exclusive(uid):
        branch_id = None
        try:
            s.chat(uid, cid)
            if payload.edit_mid is not None:
                branch_id = s.branch(uid,cid,payload.edit_mid)
                cid = branch_id
            if image_bytes is not None:
                chat.image_turn(uid,cid,text,payload.image_mime,image_bytes)
                chat.update_title(uid,cid)
                return {"ok":True,"cid":cid}
            if (
                not payload.github
                and not branch_id
                and not payload.source
                and not text.lower().startswith(
                    ("/text ", "/revise ", "/remember ", "remember ", "forget ")
                )
            ):
                request = gh.parse_prompt(text)
                if request is not None:
                    if request["repo"]:
                        request.update(gh.preview(uid, request["repo"]))
                    return {"github_preview": request}
            if not payload.github and payload.options.web and not os.getenv("TAVILY_API_KEY"):
                raise Notice("Web search is not configured.")
            chat.handle(uid, cid, text, payload.options.model_dump(), source, payload.github)
            chat.update_title(uid,cid)
        except Notice:
            if branch_id: s.run("DELETE FROM chats WHERE id=? AND uid=?",branch_id,uid)
            raise
        except Exception as exc:
            if branch_id: s.run("DELETE FROM chats WHERE id=? AND uid=?",branch_id,uid)
            # Never serialize upstream error bodies, credentials or model metadata.
            if getattr(exc, "status_code", None) == 429:
                response = getattr(exc, "response", None)
                headers = getattr(response, "headers", {}) or {}
                retry = headers.get("retry-after", "")
                wait = f" Retry in {retry} seconds." if re.fullmatch(r"[0-9]{1,6}", retry) else " Wait for the provider limit to reset."
                logging.getLogger(__name__).warning("Writing rate limit reached; retry-after=%s", retry if retry.isdigit() else "unknown")
                raise Notice("Writing limit reached." + wait + " Quick draft uses fewer requests.") from None
            if payload.github:
                raise Notice("Project writing could not finish. Check the writing service or retry with fewer files.") from None
            logging.getLogger(__name__).warning("Writing step failed (%s)", type(exc).__name__)
            raise Notice(
                "The request could not finish. Check the server terminal for the error type and verify your AI service configuration."
            ) from None
    return {"ok": True, "cid": cid}


@app.get("/api/attachments/{mid}")
def user_attachment(mid: int, uid=Depends(account)):
    row = s.one("SELECT i.mime,i.data FROM message_images i JOIN messages m ON m.id=i.mid JOIN chats c ON c.id=m.cid WHERE i.mid=? AND c.uid=?",mid,uid)
    if not row:
        raise HTTPException(404)
    return Response(row["data"],media_type=row["mime"])


class Edit(BaseModel):
    draft_id: str
    text: str = Field(min_length=1, max_length=3000)


@app.post("/api/chats/{cid}/edit")
def edit(cid: str, payload: Edit, uid=Depends(account)):
    gh.guard(payload.text)
    with exclusive(uid):
        current = s.chat(uid, cid)
        if current["active"] != payload.draft_id:
            raise Notice("This draft changed. Reload the chat.")
        row = s.draft(uid, payload.draft_id)
        if not payload.text.strip() or row["status"] != "draft":
            raise Notice("Select a current, unpublished draft and provide some text.")
        if payload.text.strip() == row["body"]:
            return {"ok": True}
        proposal = {
            "body": payload.text.strip(),
            "image": row["image"],
            "details": {
                "mode": "Edited",
                "warnings": ["Review any edited facts and the image before publishing."],
            },
        }
        details = json.loads(row["details"])
        if details.get("github"):
            project = details["github"].copy()
            link = "https://github.com/" + project["repo"]
            if project["private"] and project["repo"].lower() in payload.text.lower():
                raise Notice("Remove the private repository path from your post.")
            project["include_link"] = not project["private"] and link in payload.text
            proposal["details"].update(github=project, facts=details["facts"])
        s.save_turn(uid, cid, None, "Saved your edits.", proposal=proposal)
    return {"ok": True}


@app.get("/api/images/{did}")
def image(did: str, uid=Depends(account)):
    raw = s.draft(uid, did)["image"]
    if not raw:
        raise HTTPException(404)
    return Response(raw, media_type="image/png" if raw.startswith(b"\x89PNG") else "image/jpeg")


class Confirmation(BaseModel):
    draft_id: str
    binding: str
    with_image: StrictBool
    confirm_public: StrictBool


@app.post("/api/chats/{cid}/publish")
def publish(cid: str, payload: Confirmation, uid=Depends(account)):
    with exclusive(uid):
        current = s.chat(uid, cid)
        if not payload.confirm_public or payload.draft_id != current["active"]:
            raise Notice("Confirm the current preview before publishing.")
        grant = plugin.Approval(payload.draft_id, payload.binding, payload.with_image)
        result = plugin.call(uid, "publish_post", approval=grant)
        s.save_turn(
            uid, cid, None, "Published on LinkedIn. The post is now listed in Activity.", "activity"
        )
        return result


class Note(BaseModel):
    note: str = Field(min_length=1, max_length=300)


@app.post("/api/notes")
def save_note(payload: Note, uid=Depends(account)):
    gh.guard(payload.note)
    if chat.private_request(payload.note) or chat.sensitive_output(payload.note):
        raise Notice(chat.PRIVATE)
    s.save_note(uid, payload.note)
    return {"ok": True}


@app.delete("/api/notes/{nid}")
def delete_note(nid: int, uid=Depends(account)):
    s.run("DELETE FROM memories WHERE uid=? AND id=?", uid, nid)
    return {"ok": True}


@app.post("/api/linkedin/connect")
def begin(request: Request, uid=Depends(account)):
    return {"url": li.authorization_url(sid(request))}


@app.get("/oauth/linkedin/callback")
def callback(request: Request, state: str = "", code: str = ""):
    try:
        li.connect(sid(request), state, code)
        status = "connected"
    except Exception:
        status = "failed"
    return RedirectResponse("/?linkedin=" + status, status_code=303)


@app.post("/api/linkedin/disconnect")
def disconnect(uid=Depends(account)):
    with exclusive(uid):
        s.run("DELETE FROM connections WHERE uid=?", uid)
        s.run("UPDATE sessions SET state=NULL,state_until=NULL WHERE uid=?", uid)
    return {"ok": True}


class Monitor(BaseModel):
    enabled: bool


@app.post("/api/linkedin/monitor")
def monitor(payload: Monitor, uid=Depends(account)):
    if payload.enabled:
        conn = li.connection(uid)
        if not {li.SOCIAL, li.ANALYTICS} & conn["scopes"]:
            raise Notice(li.NO_STATS)
    s.run("UPDATE connections SET monitoring=?,next_poll=0 WHERE uid=?", int(payload.enabled), uid)
    return {"ok": True}


@app.post("/api/linkedin/refresh")
def refresh(uid=Depends(account)):
    return plugin.call(uid, "refresh_posts")


@app.delete("/api/linkedin/posts/{urn}")
def untrack(urn: str, uid=Depends(account)):
    s.run(
        "DELETE FROM tracked WHERE uid=? AND member=(SELECT member FROM connections WHERE uid=?) AND urn=?",
        uid,
        uid,
        urn,
    )
    return {"ok": True}


if __name__ == "__main__":
    import sys

    import uvicorn

    if "--open" in sys.argv:
        import webbrowser
        from threading import Timer

        Timer(1.5, webbrowser.open, args=(li.ORIGIN,)).start()
    print("Open " + li.ORIGIN)
    uvicorn.run(app, host="127.0.0.1", port=urlsplit(li.ORIGIN).port or 8000, access_log=False)
