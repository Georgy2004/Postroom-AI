"""Private MCP plugin. Each MCP session is bound to the authenticated app user.

A read session has no publish tool. A confirmation creates a one-call session
bound to an already reviewed immutable draft and LinkedIn connection.
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings
from mcp.shared.memory import create_connected_server_and_client_session

import linkedin_api as li
import recruiting
import storage as s
from storage import Notice

# Resolve the SDK settings' forward reference after FastMCP is imported.
Settings.model_rebuild()


@dataclass(frozen=True)
class Approval:
    draft_id: str
    binding: str
    with_image: bool


def publish_reviewed(uid, approval):
    conn = li.connection(uid)
    if conn["binding"] != approval.binding:
        raise Notice("The connected account changed. Review the post again.")
    did = approval.draft_id
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            """SELECT d.* FROM drafts d JOIN chats t ON d.cid=t.id
            JOIN connections a ON a.uid=t.uid WHERE t.uid=? AND t.active=d.id
            AND d.id=? AND d.status='draft' AND a.binding=?""",
            (uid, did, approval.binding),
        ).fetchone()
        if not row:
            raise Notice("This review is out of date or has already been used.")
        if approval.with_image and not row["image"]:
            raise Notice("This draft has no image. Review the post again.")
        c.execute("UPDATE drafts SET status='sending' WHERE id=?", (did,))
    # The claim commits before any network I/O. A timeout is never silently replayed.
    try:
        urn = li.publish(conn, row["body"], row["image"] if approval.with_image else None)
    except li.Uncertain:
        s.run("UPDATE drafts SET status='unknown' WHERE id=?", did)
        raise
    except Notice:
        s.run("UPDATE drafts SET status='draft' WHERE id=?", did)
        raise
    except Exception:
        s.run("UPDATE drafts SET status='unknown' WHERE id=?", did)
        raise Notice(
            "Delivery could not be verified. Check LinkedIn before creating another copy."
        ) from None
    with s.db() as c:
        c.execute("UPDATE drafts SET status='published',urn=? WHERE id=?", (urn, did))
        c.execute(
            "INSERT OR IGNORE INTO tracked(uid,member,urn,title,created) VALUES(?,?,?,?,?)",
            (uid, conn["member"], urn, row["body"].splitlines()[0][:66], s.now()),
        )
    return {"urn": urn}


def tracked(uid):
    rows = s.many(
        """SELECT t.urn,title,created,checked,metrics,previous,t.error
        FROM tracked t JOIN connections a ON t.uid=a.uid AND t.member=a.member
        WHERE t.uid=? ORDER BY created DESC,t.rowid DESC""",
        uid,
    )
    for row in rows:
        for name in ("metrics", "previous"):
            if row[name]:
                row[name] = json.loads(row[name])
    return rows


def check_one(uid, conn, urn, register=False):
    if not li.URN.fullmatch(urn):
        raise Notice("Use urn:li:share:… or urn:li:ugcPost:… for a LinkedIn post.")
    member = conn["member"]
    if register:
        # The single-member analytics finder limits imports to the authenticated member.
        if li.ANALYTICS not in conn["scopes"]:
            raise Notice("Adding existing posts requires member post analytics permission.")
        metrics = li.metrics({**conn, "scopes": {li.ANALYTICS}}, urn)
        s.run(
            "INSERT OR IGNORE INTO tracked(uid,member,urn,title,created) VALUES(?,?,?,?,?)",
            uid,
            member,
            urn,
            urn,
            s.now(),
        )
    else:
        if not s.one("SELECT 1 FROM tracked WHERE uid=? AND member=? AND urn=?", uid, member, urn):
            raise Notice("Use /track followed by your post URN to add this post first.")
        metrics = li.metrics(conn, urn)
    s.run(
        """UPDATE tracked SET previous=metrics,metrics=?,checked=?,error=NULL
        WHERE uid=? AND member=? AND urn=?""",
        json.dumps(metrics),
        s.now(),
        uid,
        member,
        urn,
    )
    return {"urn": urn, "metrics": metrics}


def totals(uid):
    row = s.one(
        """SELECT t.metrics,t.previous,t.checked FROM member_totals t
        JOIN connections a ON a.uid=t.uid AND a.member=t.member WHERE a.uid=?""",
        uid,
    )
    if row:
        for field in ("metrics", "previous"):
            if row[field]:
                row[field] = json.loads(row[field])
    return row


def read_totals(uid, conn):
    stats = li.metrics(conn)
    s.run(
        """INSERT INTO member_totals(uid,member,metrics,checked) VALUES(?,?,?,?)
        ON CONFLICT(uid,member) DO UPDATE SET previous=member_totals.metrics,
        metrics=excluded.metrics,checked=excluded.checked""",
        uid,
        conn["member"],
        json.dumps(stats),
        s.now(),
    )
    return {"metrics": stats}


def refresh(uid, background=False):
    conn = li.connection(uid)
    if not {li.SOCIAL, li.ANALYTICS} & conn["scopes"]:
        raise Notice(li.NO_STATS)
    posts = tracked(uid)
    if not posts and li.ANALYTICS not in conn["scopes"]:
        raise Notice("No tracked posts yet. Publish here to start tracking.")
    error = None
    if li.ANALYTICS in conn["scopes"]:
        try:
            read_totals(uid, conn)
        except Exception as exc:
            error = str(exc) if isinstance(exc, Notice) else "Member totals are temporarily unavailable."
            if error == li.RECONNECT or "rate limit" in error:
                posts = []
    for p in posts[:10]:
        if not s.one(
            "SELECT 1 FROM connections WHERE uid=? AND binding=? AND (monitoring=1 OR ?=0)",
            uid,
            conn["binding"],
            int(background),
        ):
            break
        try:
            check_one(uid, conn, p["urn"])
        except Exception as exc:
            error = str(exc) if isinstance(exc, Notice) else "LinkedIn is temporarily unavailable."
            s.run(
                "UPDATE tracked SET error=? WHERE uid=? AND member=? AND urn=?",
                error,
                uid,
                conn["member"],
                p["urn"],
            )
            if "rate limit" in error or error == li.RECONNECT or "denied access" in error:
                break
    s.run(
        "UPDATE connections SET last_poll=?,error=? WHERE uid=? AND binding=?",
        s.now(),
        error,
        uid,
        conn["binding"],
    )
    return {"posts": tracked(uid)[:10], "error": error}


def public_result(fn, *args):
    try:
        return {"ok": True, "result": fn(*args)}
    except Notice as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:
        return {"ok": False, "error": "The LinkedIn tool could not finish. Try checking the connection."}


def server_for(uid, approval=None, background=False):
    server = FastMCP("LinkedIn for Postroom", log_level="WARNING")

    if approval is not None:

        @server.tool()
        def publish_post() -> dict:
            """Publish only the draft and account confirmed in this session."""
            return public_result(publish_reviewed, uid, approval)

        return server

    @server.tool()
    def account_status() -> dict:
        """Show the connected member and available features."""
        return public_result(li.account, uid)

    @server.tool()
    def get_connection_count() -> dict:
        """Retrieve the connected member's connection count."""
        return public_result(li.get_connection_count, uid)

    @server.tool()
    def get_post_metrics(urn: str = "") -> dict:
        """Check one tracked post by URN, or aggregate member statistics."""

        def read():
            conn = li.connection(uid)
            if not urn:
                return read_totals(uid, conn)
            return check_one(uid, conn, urn)

        return public_result(read)

    @server.tool()
    def track_post(urn: str) -> dict:
        """Register an existing post belonging to the connected member."""
        return public_result(lambda: check_one(uid, li.connection(uid), urn, True))

    @server.tool()
    def refresh_posts() -> dict:
        """Update member totals when permitted and the latest ten tracked posts."""
        return public_result(refresh, uid, background)

    @server.tool()
    def applicant_counts() -> dict:
        """Read unique received applications for authorized jobs only."""
        return public_result(recruiting.job_counts, uid)

    return server


async def _call(server, name, args):
    # Official MCP SDK transport within the app. No separate network listener.
    async with create_connected_server_and_client_session(
        server, read_timeout_seconds=timedelta(seconds=480)
    ) as session:
        reply = await session.call_tool(name, args)
    if reply.isError:
        raise Notice("LinkedIn could not complete this action.")
    body = reply.structuredContent or json.loads(reply.content[0].text)
    if not body["ok"]:
        raise Notice(body["error"])
    return body["result"]


def call(uid, name, *, approval=None, background=False, **args):
    try:
        return asyncio.run(_call(server_for(uid, approval, background), name, args))
    except Notice:
        raise
    except Exception:
        raise Notice(
            "LinkedIn could not confirm this action. Check its status before retrying."
        ) from None


def poll_due():
    for row in s.many(
        """SELECT uid,binding FROM connections WHERE monitoring=1 AND next_poll<=?
                         ORDER BY next_poll""",
        s.now(),
    ):
        uid, binding = row["uid"], row["binding"]
        claimed = s.run(
            """UPDATE connections SET next_poll=?
            WHERE binding=? AND next_poll<=? AND monitoring=1""",
            s.now() + li.POLL_MINUTES * 60,
            binding,
            s.now(),
        )
        if not claimed:
            continue
        try:
            call(uid, "refresh_posts", background=True)
        except Notice as exc:
            s.run(
                "UPDATE connections SET error=?,last_poll=? WHERE binding=?", str(exc), s.now(), binding
            )


async def monitor():
    while True:
        try:
            await asyncio.to_thread(poll_due)
        except Exception:
            # Do not terminate future checks or print credentials on a transient failure.
            import logging

            logging.getLogger(__name__).warning("Monitoring pass failed. Retrying next minute.")
        await asyncio.sleep(60)
