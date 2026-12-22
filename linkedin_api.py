"""LinkedIn OAuth and documented member APIs. No cookies or scraping."""

import os
import re
import secrets
from urllib.parse import quote, unquote, urlencode, urlsplit

import httpx
from cryptography.fernet import InvalidToken

import storage as s
from storage import Notice

BASE = "https://api.linkedin.com/rest"
AUTH = "https://www.linkedin.com/oauth/v2"
ORIGIN = (os.getenv("PUBLIC_URL") or "http://localhost:8000").rstrip("/")
CALLBACK = ORIGIN + "/oauth/linkedin/callback"
URN = re.compile(r"urn:li:(?:share|ugcPost):\d{1,25}")
ANALYTICS = "r_member_postAnalytics"
SOCIAL = "r_member_social_feed"
WRITE = "w_member_social"
POLL_MINUTES = max(15, int(os.getenv("POLL_MINUTES") or "60"))
RECONNECT = "Reconnect LinkedIn to renew access."
NO_STATS = (
    "LinkedIn engagement access is unavailable. The app needs approved member "
    "analytics or social read access. Reconnect after access is granted."
)


class Uncertain(Notice):
    """The POST may have reached LinkedIn. Do not retry automatically."""


def configured():
    return bool(os.getenv("LINKEDIN_CLIENT_ID") and os.getenv("LINKEDIN_CLIENT_SECRET"))


def requested_scopes():
    return (os.getenv("LINKEDIN_SCOPES") or "openid profile w_member_social").split()


def authorization_url(session_key):
    if not configured():
        raise Notice(
            "Add LinkedIn app credentials and register the callback in the developer portal first."
        )
    state = secrets.token_urlsafe(32)
    s.run(
        "UPDATE sessions SET state=?,state_until=? WHERE key=?",
        s.digest(state),
        s.now() + 600,
        session_key,
    )
    return (
        AUTH
        + "/authorization?"
        + urlencode(
            {
                "response_type": "code",
                "client_id": os.environ["LINKEDIN_CLIENT_ID"],
                "redirect_uri": CALLBACK,
                "state": state,
                "scope": " ".join(requested_scopes()),
            }
        )
    )


def connect(session_key, state, code):
    with s.db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            """SELECT uid FROM sessions WHERE key=? AND expires>? AND
            state=? AND state_until>?""",
            (session_key, s.now(), s.digest(state), s.now()),
        ).fetchone()
        if not row:
            raise Notice("Connection request expired. Start again.")
        uid = row["uid"]
        c.execute("UPDATE sessions SET state=NULL,state_until=NULL WHERE key=?", (session_key,))
    if not code:
        raise Notice("Connection cancelled.")
    with httpx.Client(timeout=20) as h:
        payload = (
            h.post(
                AUTH + "/accessToken",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": CALLBACK,
                    "client_id": os.environ["LINKEDIN_CLIENT_ID"],
                    "client_secret": os.environ["LINKEDIN_CLIENT_SECRET"],
                },
            )
            .raise_for_status()
            .json()
        )
        token = payload["access_token"]
        profile = (
            h.get("https://api.linkedin.com/v2/userinfo", headers={"Authorization": "Bearer " + token})
            .raise_for_status()
            .json()
        )
    member = profile["sub"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,150}", member):
        raise Notice("LinkedIn did not return a member ID.")
    scopes = (payload.get("scope") or " ".join(requested_scopes())).replace(",", " ")
    expiry = s.now() + int(payload["expires_in"])
    # A new binding cancels old review dialogs and pauses polling on reconnect.
    with s.db() as c:
        c.execute("DELETE FROM connections WHERE uid=?", (uid,))
        c.execute(
            """INSERT INTO connections(uid,binding,member,name,token,expires,scopes)
            VALUES(?,?,?,?,?,?,?)""",
            (
                uid,
                s.key(),
                member,
                profile.get("name") or member,
                s.cipher().encrypt(token.encode()),
                expiry,
                scopes,
            ),
        )


def account(uid):
    row = s.one(
        """SELECT binding,name,scopes,expires,monitoring,last_poll,error
                   FROM connections WHERE uid=?""",
        uid,
    )
    if row:
        scopes = row.pop("scopes").split()
        row.update(
            expired=row["expires"] <= s.now() + 30,
            write=WRITE in scopes,
            stats=ANALYTICS in scopes or SOCIAL in scopes,
            aggregate=ANALYTICS in scopes,
            likes=SOCIAL in scopes,
        )
    return row


def connection(uid):
    row = s.one("SELECT * FROM connections WHERE uid=?", uid)
    if not row:
        raise Notice("Connect LinkedIn in the sidebar first.")
    if row["expires"] <= s.now() + 30:
        raise Notice(RECONNECT)
    try:
        row["token"] = s.cipher().decrypt(row["token"]).decode()
    except InvalidToken:
        raise Notice(RECONNECT) from None
    row["scopes"] = set(row["scopes"].split())
    return row


def headers(conn):
    return {
        "Authorization": "Bearer " + conn["token"],
        "LinkedIn-Version": os.getenv("LINKEDIN_VERSION") or "202610",
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }


def check(r):
    if r.status_code == 401:
        raise Notice(RECONNECT)
    if r.status_code == 403:
        raise Notice(
            "LinkedIn denied access. Check product approval and granted permissions, then reconnect."
        )
    if r.status_code == 429:
        raise Notice("LinkedIn rate limit reached. Wait before refreshing.")
    if not r.is_success:
        raise Notice("LinkedIn could not complete the request. Check the post, access and API version.")


def little_text(text):
    # LinkedIn /rest/posts uses the 'little' representation for reserved characters.
    escaped = re.sub(r"([|{}@\[\]()<>#\\*_~])", r"\\\1", text)
    return re.sub(r"(?<!\w)\\#([^\W_][^\W_]*)\b", r"{hashtag|\\#|\1}", escaped)


def upload(h, conn, author, image):
    r = h.post(
        BASE + "/images?action=initializeUpload",
        headers=headers(conn),
        json={"initializeUploadRequest": {"owner": author}},
    )
    check(r)
    info = r.json()["value"]
    dest = urlsplit(info["uploadUrl"])
    if dest.scheme != "https" or dest.hostname not in {
        "www.linkedin.com",
        "api.linkedin.com",
        "linkedin.com",
    }:
        raise Notice("LinkedIn returned an unexpected upload address. Image not sent.")
    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
    r = h.put(
        info["uploadUrl"],
        headers={"Authorization": "Bearer " + conn["token"], "Content-Type": mime},
        content=image,
    )
    check(r)
    return info["image"]


def publish(conn, text, image=None):
    if WRITE not in conn["scopes"]:
        raise Notice("Member posting permission is missing. Enable Share on LinkedIn and reconnect.")
    if not text.strip() or len(text) > 3000:
        raise Notice("Review the draft. Its length must be 1–3,000 characters.")
    author = "urn:li:person:" + conn["member"]
    data = {
        "author": author,
        "commentary": little_text(text),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    uncertain = (
        "Posting status is unknown. Check LinkedIn before making another copy. No automatic retry."
    )
    with httpx.Client(timeout=40, follow_redirects=False) as h:
        if image:
            try:
                data["content"] = {"media": {"id": upload(h, conn, author, image)}}
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                raise Notice("Image upload failed. No post was sent.") from None
        try:
            r = h.post(BASE + "/posts", headers=headers(conn), json=data)
        except httpx.HTTPError:
            raise Uncertain(uncertain) from None
    if 400 <= r.status_code < 500 and r.status_code not in {408, 409}:
        check(r)
    urn = unquote(r.headers.get("x-restli-id", ""))
    if r.status_code != 201 or not URN.fullmatch(urn):
        raise Uncertain(uncertain)
    return urn


def count(value):
    if type(value) is not int or value < 0:
        raise Notice("LinkedIn has not returned a usable count yet.")
    return value


def analytics(h, conn, urn=None):
    finder = "q=me"
    if urn:
        name = "share" if urn.startswith("urn:li:share:") else "ugc"
        finder = f"q=entity&entity=({name}:{quote(urn, safe='')})"
    results = {}
    for metric, label in (("REACTION", "reactions"), ("COMMENT", "comments")):
        url = f"{BASE}/memberCreatorPostAnalytics?{finder}&queryType={metric}&aggregation=TOTAL"
        r = h.get(url, headers=headers(conn))
        check(r)
        elements = r.json().get("elements") or []
        if len(elements) != 1:
            raise Notice("LinkedIn has not returned totals yet. Check again later.")
        results[label] = count(elements[0].get("count"))
    return results


def metrics(conn, urn=None):
    if urn and not URN.fullmatch(urn):
        raise Notice("Use a share or ugcPost URN.")
    with httpx.Client(timeout=15) as h:
        if urn and SOCIAL in conn["scopes"]:
            r = h.get(BASE + "/socialMetadata/" + quote(urn, safe=""), headers=headers(conn))
            if r.status_code not in {403, 404} or ANALYTICS not in conn["scopes"]:
                check(r)
                data = r.json()
                kinds = data.get("reactionSummaries")
                replies = data.get("commentSummary")
                if isinstance(kinds, dict) and isinstance(replies, dict):
                    return {
                        "likes": count(kinds["LIKE"].get("count")) if "LIKE" in kinds else 0,
                        "reactions": sum(count(v.get("count")) for v in kinds.values()),
                        "comments": count(replies.get("count")),
                    }
                if ANALYTICS not in conn["scopes"]:
                    raise Notice("LinkedIn has not returned the full reaction and comment summary yet.")
        if ANALYTICS in conn["scopes"]:
            return analytics(h, conn, urn)
    if not urn and SOCIAL in conn["scopes"]:
        raise Notice("Select a tracked post. Account totals require member analytics access.")
    raise Notice(NO_STATS)

def get_connection_count(uid):
    conn = connection(uid)

    if "r_1st_connections" not in conn["scopes"]:
        raise Notice(
            "LinkedIn has not granted the required "
            "connection read permission."
        )

    with httpx.Client(timeout=20) as h:
        response = h.get(
            "https://api.linkedin.com/v2/connections",
            headers={
                "Authorization": "Bearer " + conn["token"],
                "X-Restli-Protocol-Version": "2.0.0",
            },
            params={
                "q": "viewer",
                "projection": "(paging)",
            },
        )

        check(response)
        data = response.json()

    count = data.get("paging", {}).get("total")

    if count is None:
        raise Notice("Connection count is unavailable.")

    return {"connection_count": count}
