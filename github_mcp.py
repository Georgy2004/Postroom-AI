"""Read-only GitHub project reader. Never clone, execute or modify a repository.

Authenticated sessions use GitHub's official remote MCP. For public links without
a login, a two-tool in-process MCP server uses GitHub's public REST API.
"""

import asyncio
import base64
import json
import re
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import quote

import httpx
from cryptography.fernet import InvalidToken
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import BaseModel, Field, SecretStr, StrictBool

import project_files as files
import storage as s
from storage import Notice

Settings.model_rebuild()

API = "https://api.github.com"
MCP_URL = "https://api.githubcopilot.com/mcp/"
TOOLS = ("get_repository_tree", "get_file_contents")
BAD_REPO = "Use a repository root such as https://github.com/owner/project or owner/project."
NO_ACCESS = "Repository unavailable. Check its name and your GitHub account’s read access."
MCP_ERROR = (
    "Could not read GitHub MCP. Check your connection, token permissions and organization policy."
)
CHANGED = "The repository or GitHub connection changed. Preview the repository again."
TOKEN_RE = re.compile(r"(?:github_pat_|gh[pousr]_)[a-zA-Z0-9_]{12,}", re.I)
NAME = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,104}"
SHA = re.compile(r"[0-9a-f]{40}")


class Credentials(BaseModel):
    token: SecretStr


class Selection(BaseModel):
    repo: str = Field(max_length=200)
    sha: str = Field(pattern="^[0-9a-f]{40}$")
    binding: str = Field(max_length=64)
    paths: list[str] = Field(min_length=1, max_length=files.FILE_LIMIT)
    private: StrictBool
    consent: StrictBool = False
    include_link: StrictBool = False


def repo_name(value):
    value = (
        re.sub(r"^https://github\.com/", "", value.strip(), flags=re.I)
        .removesuffix("/")
        .removesuffix(".git")
    )
    if (
        not re.fullmatch(NAME, value)
        or value.split("/")[1] in {".", ".."}
        or len(value.split("/")[1]) > 100
    ):
        raise Notice(BAD_REPO)
    return value


def guard(text):
    if TOKEN_RE.search(text) or re.search(r"(?i)https?://[^/\s]*@github\.com", text):
        raise Notice("Keep credentials out of messages. Connect your token in the GitHub panel.")


def parse_prompt(text):
    """The user must supply a repository. Model output cannot pick one."""
    guard(text)
    cmd = re.match(r"^/github(?:\s+(\S+))?(?:\s+([\s\S]+))?$", text.strip(), re.I)
    if cmd:
        return {"repo": repo_name(cmd[1]) if cmd[1] else "", "direction": cmd[2] or ""}
    url = re.search(r"(?i)(?<![\w./])https://github\.com/[^\s<>]+", text)
    verb = re.search(
        r"(?i)\b(?:draft|post|write|study|analyze|analyse|showcase|generate|create|summarize)\b", text
    )
    if url and (verb or url[0] == text.strip()):
        raw = url[0].rstrip(".,!)]")
        # Paths to issues, commits or files are not repository selection.
        if raw.lower().removeprefix("https://github.com/").strip("/").count("/") > 1:
            return None
        return {
            "repo": repo_name(raw),
            "direction": (text[: url.start()] + text[url.end() :]).strip(" :,."),
        }
    if verb and re.search(r"(?i)\bgithub\b", text):
        pair = re.search(r"(?<![\w:/.-])(" + NAME + r")(?![\w/.-])", text)
        if pair and pair[1].strip(".").casefold() not in {"ci/cd", "ai/ml", "ml/ai", "ui/ux"}:
            return {
                "repo": repo_name(pair[1].rstrip(".")),
                "direction": text.replace(pair[1], "").strip(),
            }
        if re.search(
            r"(?i)\b(?:my |a |the )?github (?:repo(?:sitory)?|project)s?\b|\b(?:project|repo(?:sitory)?) (?:on|from) (?:my )?github\b",
            text,
        ):
            return {"repo": "", "direction": text}
    if re.fullmatch(
        r"(?:connect (?:my )?github(?: mcp)?|github(?: mcp)?|(?:show|list|browse) (?:my )?github (?:repos|repositories|projects))",
        text.strip(),
        re.I,
    ):
        return {"repo": "", "direction": ""}
    return None


def account(uid):
    return s.one("SELECT login FROM github_connections WHERE uid=?", uid)


def credentials(uid):
    row = s.one("SELECT token,binding FROM github_connections WHERE uid=?", uid)
    if not row:
        return None, "public"
    try:
        return s.cipher().decrypt(row["token"]).decode(), row["binding"]
    except InvalidToken:
        raise Notice("Reconnect your GitHub account.") from None


def disconnect(uid):
    s.run("DELETE FROM github_connections WHERE uid=?", uid)


def api_client(token=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "User-Agent": "Postroom-Project-Reader",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    return httpx.AsyncClient(base_url=API, headers=headers, timeout=18, follow_redirects=False)


async def get(h, path, **params):
    r = await h.get(path, params=params)
    if r.status_code == 401:
        raise Notice("GitHub rejected the token. Reconnect using a valid fine-grained token.")
    if r.status_code == 429 or (r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0"):
        raise Notice("GitHub’s rate limit was reached. Wait before trying again.")
    if r.status_code in (403, 404):
        raise Notice(NO_ACCESS)
    if r.status_code == 409:
        raise Notice("This repository appears empty. Add a README or source files first.")
    if r.status_code != 200:
        raise Notice("GitHub could not return this project. Check its current repository address.")
    return r.json()


def public_server(h, repo, sha):
    """Restrict both tools to this public snapshot. Credentials are never supplied."""
    server = FastMCP("Public GitHub reader", log_level="WARNING")

    @server.tool()
    async def get_repository_tree(owner: str, repo_name: str, tree_sha: str, recursive: bool) -> dict:
        if f"{owner}/{repo_name}" != repo or tree_sha != sha or not recursive:
            raise ValueError("Unexpected project")
        return await get(h, f"/repos/{repo}/git/trees/{sha}", recursive="1")

    @server.tool()
    async def get_file_contents(owner: str, repo_name: str, path: str, commit: str) -> dict:
        if f"{owner}/{repo_name}" != repo or commit != sha or not files.allowed(path):
            raise ValueError("Unexpected path")
        result = await get(h, f"/repos/{repo}/contents/{quote(path, safe='/')}", ref=sha)
        if result.get("type") != "file" or result.get("path") != path:
            raise ValueError("Unusable file")
        return {"content": result["content"], "encoding": result["encoding"]}

    return server


@asynccontextmanager
async def remote(token):
    headers = {
        "Authorization": "Bearer " + token,
        "X-MCP-Readonly": "true",
        "X-MCP-Tools": ",".join(TOOLS),
        "User-Agent": "Postroom-Project-Reader",
    }
    async with httpx.AsyncClient(headers=headers, timeout=25, follow_redirects=False) as h:
        async with streamable_http_client(MCP_URL, http_client=h) as (read, write, _):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
                await session.initialize()
                yield session


@asynccontextmanager
async def session_for(h, token, repo, sha):
    if token:
        async with remote(token) as session:
            yield session
    else:
        async with create_connected_server_and_client_session(public_server(h, repo, sha)) as session:
            yield session


def unwrap(exc):
    if isinstance(exc, Notice):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for child in exc.exceptions:
            cause = unwrap(child)
            if cause:
                return cause
    return None


def run(coroutine):
    async def timed():
        async with asyncio.timeout(110):
            return await coroutine

    try:
        return asyncio.run(timed())
    except Exception as e:
        # AnyIO may group tool errors during shutdown. Never echo upstream bodies.
        raise unwrap(e) or Notice(MCP_ERROR) from None


def connect(uid, token):
    token = token.strip()
    if not re.fullmatch(r"github_pat_[A-Za-z0-9_]{20,240}", token):
        raise Notice("Use a GitHub fine-grained token with read-only Contents access.")

    async def verify():
        async with api_client(token) as h:
            profile = await get(h, "/user")
        async with remote(token) as session:
            offered = {t.name for t in (await session.list_tools()).tools}
            if not set(TOOLS).issubset(offered):
                raise Notice(
                    "GitHub MCP did not offer the two repository read tools. Check your permissions."
                )
        return profile["login"]

    login = run(verify())
    s.run(
        """INSERT INTO github_connections(uid,login,token,binding) VALUES(?,?,?,?)
          ON CONFLICT(uid) DO UPDATE SET login=excluded.login,token=excluded.token,binding=excluded.binding""",
        uid,
        login,
        s.cipher().encrypt(token.encode()),
        s.key(),
    )
    return {"login": login}


def is_private(info):
    return info.get("private") is not False or info.get("visibility", "public") != "public"


def repositories(uid):
    token, _ = credentials(uid)
    if not token:
        return []

    async def recent():
        async with api_client(token) as h:
            data = await get(h, "/user/repos", per_page=75, sort="pushed")
        return [{"repo": item["full_name"], "private": is_private(item)} for item in data]

    return run(recent())


def decode_file(block):
    """Handle REST base64, MCP text/blob resources and structured content wrappers."""
    if isinstance(block, list):
        for item in block:
            if isinstance(item, dict) and item.get("type") == "resource":
                return decode_file(item.get("resource"))
        if any(isinstance(v, dict) and v.get("type") == "resource_link" for v in block):
            return ""
        messages = ("successfully downloaded", "download url", "sha:", "resolved potential matches")
        texts = [
            v["text"]
            for v in block
            if isinstance(v, dict)
            and v.get("type") == "text"
            and v.get("text")
            and not v["text"].strip().lower().startswith(messages)
        ]
        # FastMCP can serialize a dictionary as a single text block.
        if len(texts) == 1 and texts[0].lstrip().startswith("{"):
            try:
                data = json.loads(texts[0])
            except ValueError:
                data = {}
            if data.get("encoding") == "base64" or isinstance(data.get("content"), list):
                return decode_file(data)
        return "\n".join(texts)
    if not isinstance(block, dict):
        return ""
    if "resource" in block:
        return decode_file(block["resource"])
    if "blob" in block or block.get("encoding") == "base64":
        encoded = block.get("blob") or block.get("content", "")
        return base64.b64decode("".join(encoded.split()), validate=True).decode("utf-8-sig")
    value = block.get("text", block.get("content", block.get("result")))
    return value if isinstance(value, str) else decode_file(value)


def decode_tree(response):
    structured = response.structuredContent
    if not structured:
        structured = json.loads(next(b.text for b in response.content if b.type == "text"))
    if isinstance(structured, dict):
        structured = structured.get("result", structured)
    if isinstance(structured, list):
        return structured, False
    entries = structured.get("tree", structured.get("entries"))
    if not isinstance(entries, list):
        raise Notice("GitHub MCP did not return a usable file list for this repository.")
    return entries, bool(structured.get("truncated"))


async def call(session, tool, repo, sha, token, path=None):
    if tool not in TOOLS:
        raise Notice("This GitHub action is unavailable.")
    owner, name = repo.split("/")
    args = {"owner": owner, "repo" if token else "repo_name": name}
    if tool == TOOLS[0]:
        args.update(tree_sha=sha, recursive=True)
    else:
        args["path"] = path
        args["sha" if token else "commit"] = sha
    reply = await session.call_tool(tool, args)
    if reply.isError:
        raise Notice("GitHub could not read the selected tree or file. Check Contents access and retry.")
    return reply


async def snapshot(uid, name, selection=None):
    guard(name)
    repo = repo_name(name)
    token, binding = credentials(uid)
    if selection and selection.binding != binding:
        raise Notice(CHANGED)
    async with api_client(token) as h:
        info = await get(h, f"/repos/{repo}")
        if info["full_name"].casefold() != repo.casefold():
            raise Notice(CHANGED)
        repo = repo_name(info["full_name"])
        private = is_private(info)
        if private and not token:
            raise Notice(NO_ACCESS)
        if selection and selection.private != private:
            raise Notice(CHANGED)
        if selection and private and (not selection.consent or selection.include_link):
            raise Notice("Confirm private repository use without including a link.")
        commits = await get(h, f"/repos/{repo}/commits", per_page=1)
        if not commits:
            raise Notice("No commits to read yet.")
        sha = commits[0]["sha"]
        if not SHA.fullmatch(sha) or (selection and selection.sha != sha):
            raise Notice(CHANGED)
        async with session_for(h, token, repo, sha) as session:
            tree, truncated = decode_tree(await call(session, TOOLS[0], repo, sha, token))
            choices = files.candidates(tree)
            if not choices:
                raise Notice("No supported documentation or source files were found in this repository.")
            meta = {
                "repo": repo,
                "sha": sha,
                "private": private,
                "branch": info.get("default_branch", ""),
                "reader": "GitHub MCP" if token else "Public GitHub reader",
                "partial": truncated,
                "language": info.get("language") or "",
            }
            if selection is None:
                return {
                    **meta,
                    "binding": binding,
                    "choices": choices,
                    "suggested": files.suggest(choices),
                    "limit": files.FILE_LIMIT,
                }
            if len(set(selection.paths)) != len(selection.paths) or not set(selection.paths).issubset(
                choices
            ):
                raise Notice("Choose valid files from the current project preview.")
            snippets = []
            skipped = []
            for path in selection.paths:
                try:
                    result = await call(session, TOOLS[1], repo, sha, token, path)
                    blocks = [b.model_dump(mode="json", by_alias=True) for b in result.content]
                    raw = decode_file(result.structuredContent or blocks)
                    content = files.clean(path, raw)
                except (Notice, ValueError, TypeError, KeyError, UnicodeError):
                    content = ""
                if content:
                    snippets.append({"path": path, "text": content})
                else:
                    skipped.append(path)
            if not snippets:
                raise Notice(
                    "No usable text returned. Choose other files or check the repository permissions."
                )
            return {
                **meta,
                "paths": [f["path"] for f in snippets],
                "skipped": skipped,
                "include_link": selection.include_link and not private,
            }, snippets


def preview(uid, repo):
    return run(snapshot(uid, repo))


def study(uid, selection):
    return run(snapshot(uid, selection.repo, selection))

def repository_count(uid):
    token, _ = credentials(uid)

    if not token:
        raise Notice("Please connect your GitHub account first.")

    async def fetch():
        async with api_client(token) as h:
            count = 0
            page = 1

            while True:
                repos = await get(
                    h,
                    "/user/repos",
                    per_page=100,
                    page=page,
                    affiliation="owner"
                )

                count += len(repos)

                if len(repos) < 100:
                    break

                page += 1

            return count

    return run(fetch())
