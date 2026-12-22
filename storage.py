"""SQLite is the source of truth. IDs from the browser never establish ownership."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
DATA = Path(os.getenv("CHAT_DATA_DIR") or ROOT / "data").resolve()
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, name TEXT COLLATE NOCASE UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
 key TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
 expires INTEGER NOT NULL, state TEXT, state_until INTEGER);
CREATE TABLE IF NOT EXISTS chats(
 id TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
 title TEXT NOT NULL, updated INTEGER NOT NULL, pending TEXT, active TEXT);
CREATE INDEX IF NOT EXISTS chats_by_user ON chats(uid, updated);
CREATE TABLE IF NOT EXISTS messages(
 id INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
 role TEXT NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL, draft_id TEXT, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ordered_messages ON messages(cid,id);
CREATE TABLE IF NOT EXISTS message_images(
 mid INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 mime TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS memories(
 id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
 note TEXT COLLATE NOCASE NOT NULL, UNIQUE(uid,note));
CREATE TABLE IF NOT EXISTS drafts(
 id TEXT PRIMARY KEY, cid TEXT NOT NULL REFERENCES chats ON DELETE CASCADE,
 body TEXT NOT NULL, details TEXT NOT NULL, image BLOB,
 status TEXT NOT NULL DEFAULT 'draft', urn TEXT);
CREATE TABLE IF NOT EXISTS github_connections(
 uid TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,
 login TEXT NOT NULL, token BLOB NOT NULL, binding TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS connections(
 uid TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE, binding TEXT UNIQUE NOT NULL,
 member TEXT NOT NULL, name TEXT NOT NULL, token BLOB NOT NULL, expires INTEGER NOT NULL,
 scopes TEXT NOT NULL, monitoring INTEGER NOT NULL DEFAULT 0, next_poll INTEGER NOT NULL DEFAULT 0,
 last_poll INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS tracked(
 uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE, member TEXT NOT NULL,
 urn TEXT NOT NULL, title TEXT NOT NULL, created INTEGER NOT NULL, checked INTEGER,
 metrics TEXT, previous TEXT, error TEXT, PRIMARY KEY(uid,member,urn));
CREATE TABLE IF NOT EXISTS member_totals(
 uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE, member TEXT NOT NULL,
 metrics TEXT NOT NULL, previous TEXT, checked INTEGER NOT NULL, PRIMARY KEY(uid,member));
CREATE TABLE IF NOT EXISTS applications(
 child TEXT NOT NULL, job TEXT NOT NULL, receipt TEXT NOT NULL, received INTEGER NOT NULL,
 PRIMARY KEY(child,job,receipt));
"""
CONTEXT_MESSAGES = 12


class Notice(Exception):
    """Only intentionally public, fixed messages belong in these exceptions."""


def now():
    return int(time.time())


def key():
    return secrets.token_hex(16)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def db():
    conn = sqlite3.connect(DATA / "chat.sqlite3", timeout=12)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        conn.execute("DELETE FROM sessions WHERE expires<=?", (now(),))
    cipher()
    receipt_key()


def receipt_key():
    path = DATA / "receipts.key"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(secrets.token_bytes(32))
    return path.read_bytes()


def cipher():
    secret = os.getenv("TOKEN_KEY")
    path = DATA / "token.key"
    if not secret:
        if not path.exists():
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(Fernet.generate_key())
        secret = path.read_bytes()
    return Fernet(secret)


def one(sql, *args):
    with db() as c:
        row = c.execute(sql, args).fetchone()
        return dict(row) if row else None


def many(sql, *args):
    with db() as c:
        return [dict(r) for r in c.execute(sql, args)]


def run(sql, *args):
    with db() as c:
        return c.execute(sql, args).rowcount


def new_chat(uid):
    cid = key()
    run("INSERT INTO chats(id,uid,title,updated) VALUES(?,?,?,?)", cid, uid, "New chat", now())
    return cid


def chat(uid, cid):
    row = one("SELECT * FROM chats WHERE uid=? AND id=?", uid, cid)
    if not row:
        raise Notice("This chat is unavailable.")
    return row



def recent(uid, cid):
    return many(
        """SELECT role, text
           FROM messages m
           JOIN chats c ON c.id = m.cid
           WHERE c.uid = ?
           AND cid = ?
           AND (kind IN ('chat', 'draft', 'activity') OR (kind='private' AND role='assistant' AND text LIKE 'Saved for future chats%'))
           ORDER BY m.id DESC
           LIMIT ?""",
        uid,
        cid,
        CONTEXT_MESSAGES,
    )[::-1]



def notes(uid):
    return many("SELECT id,note FROM memories WHERE uid=? ORDER BY id", uid)


def save_note(uid, note):
    note = note.strip()
    if not 1 <= len(note) <= 300:
        raise Notice("Save a note between 1 and 300 characters.")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM memories WHERE uid=?", (uid,)).fetchone()[0] >= 30:
            raise Notice("You have 30 saved notes. Remove one first.")
        c.execute("INSERT OR IGNORE INTO memories(uid,note) VALUES(?,?)", (uid, note))


def save_fact(uid, category, value):
    """Replace a named fact without changing the existing database schema."""
    prefixes = {"name": "My name is ", "learning": "I am learning ",
                "role": "My occupation is ", "style": "My writing preference is "}
    prefix = prefixes[category]
    note = prefix + value.strip()
    if len(note) > 300 or not value.strip():
        raise Notice("Invalid memory length.")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute("SELECT id,note FROM memories WHERE uid=?", (uid,)).fetchall()
        old = [r for r in rows if r['note'].casefold().startswith(prefix.casefold())
               or (category == 'name' and re.match(r'^my name is\s+', r['note'], re.I))]
        if not old and len(rows) >= 30:
            raise Notice("You have 30 saved notes. Remove one first.")
        if len(old) == 1 and old[0]['note'] == note:
            return
        for row in old:
            c.execute("DELETE FROM memories WHERE uid=? AND id=?", (uid,row['id']))
        c.execute("INSERT OR IGNORE INTO memories(uid,note) VALUES(?,?)", (uid,note))


def draft(uid, did):
    row = one(
        """SELECT d.* FROM drafts d JOIN chats c ON c.id=d.cid
              WHERE c.uid=? AND d.id=?""",
        uid,
        did,
    )
    if not row:
        raise Notice("This draft is unavailable.")
    return row


def save_turn(uid, cid, request, answer, kind="chat", proposal=None, pending=None, clear=False):
    """Atomically append a turn, optionally replacing the active draft/intake."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT * FROM chats WHERE uid=? AND id=?", (uid, cid)).fetchone()
        if not row:
            raise Notice("This chat is unavailable.")
        did = None
        if proposal:
            did = key()
            c.execute(
                "INSERT INTO drafts(id,cid,body,details,image) VALUES(?,?,?,?,?)",
                (
                    did,
                    cid,
                    proposal["body"],
                    json.dumps(proposal.get("details", {})),
                    proposal.get("image"),
                ),
            )
            c.execute("UPDATE chats SET active=?,pending=NULL WHERE id=?", (did, cid))
            kind = "draft"
        elif pending or clear:
            c.execute(
                "UPDATE chats SET pending=? WHERE id=?", (json.dumps(pending) if pending else None, cid)
            )
        title = row["title"]
        if title == "New chat" and request:
            title = " ".join(request.split())[:48] if kind != "private" else "Preferences"
            project = (proposal or {}).get("details", {}).get("github")
            if project:
                title = "Private GitHub project" if project["private"] else project["repo"][:48]
        c.execute("UPDATE chats SET title=?,updated=? WHERE id=?", (title, now(), cid))
        if request:
            c.execute(
                "INSERT INTO messages(cid,role,text,kind,created) VALUES(?,?,?,?,?)",
                (cid, "user", request, "chat" if kind == "draft" else kind, now()),
            )
        c.execute(
            "INSERT INTO messages(cid,role,text,kind,draft_id,created) VALUES(?,?,?,?,?,?)",
            (cid, "assistant", answer, kind, did, now()),
        )


def conversation(uid, cid):
    current = chat(uid, cid)
    rows = many(
        """SELECT m.id,m.role,m.text,m.kind,m.draft_id,m.created,d.body,d.details,
          d.image IS NOT NULL AS has_image,d.status,d.urn, EXISTS(SELECT 1 FROM message_images i WHERE i.mid=m.id) AS has_attachment FROM messages m
          LEFT JOIN drafts d ON d.id=m.draft_id WHERE m.cid=? ORDER BY m.id""",
        cid,
    )
    for r in rows:
        if r["details"]:
            r["details"] = json.loads(r["details"])
    return {"messages": rows, "active": current["active"], "pending": bool(current["pending"])}


def branch(uid, cid, mid):
    """Preserve original conversation and external actions; copy only preceding turns."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM messages m JOIN chats h ON h.id=m.cid WHERE h.uid=? AND m.cid=? AND m.id=? AND m.role='user'", (uid,cid,mid)).fetchone():
            raise Notice("This message is unavailable.")
        new = key()
        c.execute("INSERT INTO chats(id,uid,title,updated) VALUES(?,?,?,?)", (new,uid,"New chat",now()))
        active = None
        for row in c.execute("SELECT * FROM messages WHERE cid=? AND id<? ORDER BY id", (cid,mid)).fetchall():
            did = None
            if row['draft_id']:
                d = c.execute("SELECT * FROM drafts WHERE id=?", (row['draft_id'],)).fetchone()
                if d:
                    did = key()
                    c.execute("INSERT INTO drafts(id,cid,body,details,image,status,urn) VALUES(?,?,?,?,?,?,?)", (did,new,d['body'],d['details'],d['image'],d['status'],d['urn']))
                    active = did
            m = c.execute("INSERT INTO messages(cid,role,text,kind,draft_id,created) VALUES(?,?,?,?,?,?)", (new,row['role'],row['text'],row['kind'],did,row['created'])).lastrowid
            c.execute("INSERT INTO message_images(mid,mime,data) SELECT ?,mime,data FROM message_images WHERE mid=?", (m,row['id']))
        c.execute("UPDATE chats SET active=? WHERE id=?", (active,new))
    return new
