# PostRoom — Agentic AI LinkedIn Post Generator

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-Agentic_AI-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-Tool_Integration-555555)
![SQLite](https://img.shields.io/badge/SQLite-Persistence-003B57?logo=sqlite&logoColor=white)

**Research, write, review, publish and track LinkedIn posts from a single conversational workspace.**

PostRoom is a locally hosted AI writing assistant that combines LangGraph-based multi-agent content generation, Model Context Protocol (MCP) integrations, persistent conversation storage and human-in-the-loop publishing. It can turn a topic or selected GitHub source files into a LinkedIn post, generate alternative drafts, evaluate them and support conversational revisions before publication.

## Key features

| Feature | Description |
| --- | --- |
| Agentic content generation | Planning, three parallel writers, draft scoring, criticism and claim checking in full-review mode. |
| Conversational editing | Refine an active draft through chat or edit its text directly. |
| GitHub project analysis | Read selected public or authorized private repository files and extract source-backed project findings. |
| LinkedIn integration | Connect a member profile through OAuth, review and publish approved posts, and track engagement with appropriate permissions. |
| Persistent memory | Reopen conversations and retrieve explicitly saved writing preferences across chats. |
| Research and visuals | Optional Tavily web research, file attachments and Cloudflare-generated illustrations. |
| Human approval | Publishing requires separate confirmation of the exact reviewed post. |
| Practice mode | Use templates and manual drafts without an AI writing API key. |
| Evaluation | Offline tests and a separate eight-case writing evaluation. |

## Architecture

The following is a conceptual overview of the full-review workflow, rather than an exact representation of every LangGraph node.

```mermaid
flowchart TD
    U[User / Chat UI] --> R[Conversation routing]
    R <--> S[(SQLite storage)]
    R --> I[Intake and context]
    G[GitHub MCP / public reader] --> I
    W[Optional web research and attachments] --> I
    I --> P[Planner]
    P --> A[Writer 1]
    P --> B[Writer 2]
    P --> C[Writer 3]
    A --> D[Critic and draft scoring]
    B --> D
    C --> D
    D --> F[Selected draft claim check]
    F --> H[Human review and editing]
    H -->|Revise| R
    H -->|Copy or download| O[Draft output]
    H -->|Explicit publish confirmation| L[LinkedIn MCP / API]
    L --> T[Activity and engagement tracking]
    T --> S
```

## Technology stack

| Layer | Technology |
| --- | --- |
| Language | Python |
| AI orchestration | LangGraph |
| AI writing | Groq API |
| Backend | FastAPI |
| Tool integration | MCP Python SDK, FastMCP, GitHub REST and LinkedIn APIs |
| Persistence | SQLite |
| Authentication and token protection | Local accounts, Argon2id, OAuth 2.0, Fernet |
| Optional services | Tavily, Cloudflare |
| Testing | pytest |

## Getting started

- [Installation and local setup](#start-on-windows)
- [Example conversations](#try-a-conversation)
- [GitHub project integration](#turn-a-github-project-into-a-post)
- [LinkedIn connection and publishing](#connect-a-linkedin-profile)
- [Optional recruiter integration](#recruiter-setup-for-approved-partners)
- [Memory and privacy](#memory-privacy-and-operations)
- [Project structure](#project-files)
- [Testing and evaluation](#verification)

## Start on Windows

1. Install Python 3.11 or newer. The project was tested on Python 3.12.
2. Extract the ZIP completely. Open the extracted folder and double-click **start_windows.bat**. The first launch uses the internet to install the dependencies into a virtual environment and creates a local `.env` file if one does not exist.
3. Open [localhost:8000](http://localhost:8000) if the browser doesn't open. Keep the terminal running. Create a **local Postroom account** with a separate password. You do not need LinkedIn to start.
4. In the same folder, edit `.env` in VS Code. Set `GROQ_API_KEY` for AI chat and the three-draft generator. Save, stop the server with Ctrl+C and restart it. Keep keys out of chats and source control.

Without a writing key, **practice mode** supports templates, manual drafts, simple edits, saved notes and the help menu. It cannot answer open-ended questions. You can connect LinkedIn independently of the writing service.

**Upgrading an existing copy** — Stop the old server first. Back up the original folder. To retain your chats and connections, copy the old `.env` and entire `data` folder, including its keys, into the newly extracted project before first launch. If you use a custom `CHAT_DATA_DIR`, keep that path unchanged. The app adds the GitHub table to the existing SQLite database at startup. No new dependencies are required for GitHub.

### Manual installation

Use the extracted project directory as the working directory. On Windows PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe app_ui.py
```

On macOS or Linux run

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
.venv/bin/python app_ui.py
```

Use the exact origin in `PUBLIC_URL`. The default is `http://localhost:8000`. The FastAPI app serves the chat, OAuth callback and background checks in one process. You don't need a separate MCP process, a database installation or a JavaScript build.

## Environment configuration

Copy `.env.example` to `.env` if the launcher has not already created it. Configure only the services you intend to use.

| Variable | Purpose |
| --- | --- |
| `GROQ_API_KEY` | AI chat and draft generation; optional in practice mode |
| `PUBLIC_URL` | Application origin; defaults to `http://localhost:8000` |
| `TAVILY_API_KEY` | Optional web research |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | Optional illustrations |
| `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | LinkedIn OAuth integration |
| `LINKEDIN_SCOPES`, `LINKEDIN_VERSION` | Approved permissions and active API version |
| `CHAT_DATA_DIR`, `TOKEN_KEY` | Optional custom storage location and stable encryption key |
| `POLL_MINUTES` | Optional engagement polling interval |
| `APPLY_CHILD_SECRET` | Optional approved recruiter integration |

Never commit `.env`, local databases, token keys or private routing files to GitHub. GitHub personal access tokens are entered through the application rather than chat.

## Try a conversation

| Message or action | Expected result |
| --- | --- |
| How does the post generator work? | An explanation of drafting, review and publishing |
| Remember I prefer short posts without hashtags | A note saved for this account across chats |
| Draft a post about finishing my first object detection project in Python | A reviewable post or a question about missing information |
| /github owner/project Focus on design decisions | Opens a file preview for the selected GitHub project |
| Make it shorter | A revision of the active draft in this chat |
| /text We’re hiring Python developers in Kochi. Apply at jobs@example.com | A draft using exactly your wording |
| New chat, then “Show my memory” | Your writing note is still available. The previous draft stays in its own chat |
| Forget 1 | Removes the saved note with that ID. You can also use the Memory panel |
| What LLM do you use? | A privacy response without naming the model or provider |
| /cancel | Clears pending intake questions |
| /posts | Lists up to ten tracked posts for the connected profile |
| How did my latest post do? | Checks the most recent **tracked** post |
| How many reactions and comments across all posts? | Checks member totals with analytics access |
| /track urn:li:share:123456789 | Adds an existing member post after an analytics check. Substitute your actual share or ugcPost URN |
| /stats urn:li:share:123456789 | Checks a tracked post by its URN |
| How many people applied? | Shows authorized per-job counts or explains missing recruiter setup |

**Draft options** include 18 supported post types. Full review runs the multi-writer graph. Quick draft uses a shorter writing path without the fact checker. If asked for missing information, answer in the same chat or type `skip`. Use `/draft` followed by your topic to start a fresh draft.

Attach a UTF-8 TXT, Markdown or notebook file of up to 600 KB. The app reads the first 30,000 characters of text or notebook cell sources, without executing cells or reading outputs. Check files for secrets before uploading. Web research and attachments are separate options. Web search needs `TAVILY_API_KEY`. Optional illustrations need `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. The generator can choose to leave a post text-only. Check all claims, names and numbers before publishing.

## Turn a GitHub project into a post

### Public repository

1. Choose **GitHub project** in the sidebar, or **GitHub** beside the message box. Paste a repository root such as `https://github.com/owner/project` or `owner/project`. Public projects work without a GitHub token when disconnected.
2. Choose **Preview files**. Check the repository, visibility, default branch and abbreviated commit ID. Choose up to eight files. A README, main source file, dependency list and one test usually provide a useful starting point.
3. Describe the angle, for example “Explain the problem and how the Python backend solves it for a non-technical audience”. Choose whether to include the public link. Click **Create project draft**.
4. Expand the repository name below the draft to see which files were read and which were skipped. Public links point to the exact file version. Open **Other versions & source facts** to review findings and their source paths. Only the selected version gets the full claim check.
5. Ask for a revision or use **Edit**. Try “Make it shorter”, “Remove the GitHub link” or “Add the GitHub link”. A revision reuses the saved findings. To study a different commit or choose other files, start a new project request.
6. Choose **Review & publish** after checking the draft. LinkedIn authorization and approval of the exact public post are separate steps. You can also copy or download the post without connecting LinkedIn.

You can start directly in chat. Replace `owner/project` with the actual GitHub repository.

~~~text
/github owner/project Focus on the problem, implementation and one design decision.
Write a LinkedIn post about https://github.com/owner/project for recruiters.
Write about my GitHub project.
~~~

The last example opens the project chooser. Use a repository root. File, branch, pull request and issue URLs are unsupported. To save finished text containing a GitHub link without reading the project, use `/text` followed by the post.

### Connect a GitHub account for private projects

1. On GitHub, [create a fine-grained personal access token](https://github.com/settings/personal-access-tokens/new) with an expiration date. Choose the owner and **Only select repositories**. Select the projects you plan to use. Set repository **Contents → Read-only**. Leave the default Metadata permission. No write permissions are needed. An organization may require its own approval.
2. In the **GitHub project** panel, enter the token in the masked token field. Choose **Connect GitHub MCP**. Keep tokens out of chat, source files and saved notes. Postroom checks the account and availability of both read tools before storing the encrypted token for the signed-in user.
3. Choose **Browse my repositories** for up to 75 recently pushed repositories, or enter a repository root. Preview the files and remove any confidential ones. Private and internal repositories require explicit consent before selected file contents are requested. Changing the selected files clears that consent.
4. In AI mode, the writing service receives filtered excerpts from those files. Only use material you have permission to share. **Review the final wording for sensitive details** even if the repository link is omitted. The app never adds a private repository link automatically.
5. **Disconnect GitHub** removes the token from this Postroom account. Revoke the token in GitHub settings to invalidate it there too. Delete a chat to remove its stored project details. Disconnecting leaves existing chats intact.

### How the reader works

- With an account connected, the Python MCP client uses GitHub's [hosted MCP server](https://github.com/github/github-mcp-server#remote-github-mcp-server) at `https://api.githubcopilot.com/mcp/`. It requests read-only mode and calls only `get_repository_tree` and `get_file_contents`. GitHub REST supplies account information, recent repositories, visibility and the current commit. When disconnected, an in-process FastMCP server uses anonymous GitHub REST reads for public repositories. No Docker, extra MCP process or shared GitHub token is required.
- The server checks the account, repository visibility, commit and selected paths again before reading. If the latest commit or connection changed, preview the repository again. Postroom reads text without cloning the project, executing code, running tests, following links or modifying GitHub.
- This is a sample of the default branch. The panel lists up to 100 eligible files. GitHub may truncate a large tree. Files over 180,000 bytes, hidden paths, symlinks, common secrets, binary content and many generated files are filtered out. The reader keeps up to 3,200 characters per file. Notebook input uses Markdown and code cell sources only. Filters can miss sensitive content.
- With AI writing configured, an analysis step requests short findings with a file number and supporting quotation. Postroom checks that each quotation appears in the selected excerpt. This does not prove the interpretation is correct. The project facts feed the planner, three writers, critic and final claim check. Project drafts use full review with external search and illustrations off. Check authorship, test results, metrics and deployment claims yourself.
- In practice mode the summary uses local rules for documentation, imports and file types. The writing service is skipped. Configure the writing key for deeper analysis and a tailored project narrative.
- SQLite keeps the encrypted connection, project name, paths, commit, extracted observations and draft history. The app does not archive downloaded source files, full excerpts or the separate verification quotes. A summary or draft can still contain wording from a README. Keep the database and its key private.

If a repository is unavailable, check its current URL, selected owner and permissions. An expired token, organization policy or network restriction may prevent GitHub MCP access. Disconnect to use the anonymous public reader. For rate limits, wait and retry. If no usable text is found, choose a short Markdown overview or a different source file. See [GitHub token management](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) and [repository tree access](https://docs.github.com/en/rest/git/trees#get-a-tree).

## Connect a LinkedIn profile

1. Create or select an app in the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps). Complete any verification the portal requests.
2. Under Products, enable **Sign In with LinkedIn using OpenID Connect** and **Share on LinkedIn**. In Auth, register this exact authorized redirect URL for local use, including the path and no trailing slash.

   `http://localhost:8000/oauth/linkedin/callback`

3. Fill in `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET` in `.env`. Leave `LINKEDIN_SCOPES=openid profile w_member_social` for standard member publishing. Keep an active API version in `LINKEDIN_VERSION`.
4. Restart the server and select **Connect LinkedIn**. Grant permission on LinkedIn. If your developer app requires an HTTPS address, configure the public origin and matching HTTPS callback together.
5. Draft or edit a post. Choose **Review & publish**, verify the member, public visibility, wording and optional image, check the approval box, then choose **Publish on LinkedIn**. A typed instruction alone cannot send a post. Company pages, native polls and creating LinkedIn Jobs listings are outside this version.
6. Open **Activity** for saved results. Reconnect if your access expires or changes. Disconnect removes the local token and pauses polling. Revoke the app in LinkedIn settings if you want to withdraw authorization there too.

### Engagement permissions

| Approved scope | What the app can read |
| --- | --- |
| `w_member_social` alone | Publishing access. It does not grant post analytics |
| `r_member_postAnalytics` | Reactions and comments for a member post or across member posts. This also enables importing your existing post by URN |
| `r_member_social_feed` | Restricted access to social metadata, including a separate LIKE count and comment totals on tracked posts |

Only add scopes listed for your app after receiving approval. Separate scopes with spaces, restart and reconnect. Unsupported scopes can block consent entirely. The app never asks for LinkedIn browser cookies or credentials.

Posts created here are tracked automatically for the connected member. Older posts can be added using their actual `urn:li:share:…` or `urn:li:ugcPost:…` identifier. A feed URL containing an activity ID is not an interchangeable identifier. Reactions include likes. LinkedIn analytics can lag behind the visible counters. A failed check preserves the last successful values with their timestamp.

**Automatic monitoring is opt-in.** In Activity, enable periodic checks. The default is 60 minutes, configurable via `POLL_MINUTES` with a 15-minute minimum. While the server runs, the scheduler checks member totals if permitted and the ten most recently tracked posts. It saves the current and previous readings. Open Activity again to see background updates, or refresh on demand. Pause checks if your app has a small API quota. Closing the browser is fine. Stopping the server stops monitoring.

## Recruiter setup for approved partners

Normal member OAuth cannot retrieve applications for a recruiter’s jobs. The optional integration counts unique **application events received since setup**. The number can differ from a historical applicant count, and one person applying for two roles generates two applications. A feed post advertising a vacancy does not create a job listing.

An administrator with an approved LinkedIn Apply Connect integration can enable the following workflow.

1. Keep your existing applicant tracking system (ATS) as the primary receiver. It must continue processing and retaining real applications under your agreement. Postroom is a secondary count-only receiver. Do not point your sole application delivery URL at Postroom.
2. Copy `apply_routes.example.json` to `apply_routes.json`. Use your child application ID as the top-level key and the exact ATS `externalJobId` as each job key. Map each job to the local account ID shown under **LinkedIn connection**. The user cannot self-assign a job through chat.
3. Put the matching child secret in `APPLY_CHILD_SECRET` in `.env`. Use a separate environment variable name per child application. Keep the routing file private. Restart the server.
4. After your ATS accepts each event, mirror the original signed JSON bytes and `X-LI-Signature` header over a trusted channel to `POST /hooks/apply/{child_application_id}`. Do not parse and reserialize the body before forwarding. A GET validation handler accepts `challengeCode` and `applicationId` on the same path. For a remote deployment, use HTTPS, authenticated infrastructure and restricted access to the receiver. Avoid logging applicant payloads.
5. Incoming events are checked against the configured child secret and job mapping. Duplicate application IDs for the same job count once. Postroom stores only receipt times, child and job IDs and a keyed deduplication value. It discards the applicant’s raw information. The Activity panel and `/applicants` show assigned jobs.

If you have no approved partner feed, recruiting copy still works. The app explains the access requirement instead of estimating applicants.

## Memory, privacy and operations

- **Short-term memory** uses the last 12 ordinary chat messages in the current conversation plus its current draft and any pending questions. Conversations can be reopened after restart.
- **Long-term memory** uses explicit “Remember …” notes, up to 30 notes of 300 characters each per account. Deleting a note removes it from future preference retrieval. Existing transcripts and drafts remain until you delete the chat. Deleting a chat does not remove anything from LinkedIn.
- **SQLite** lives in `data/chat.sqlite3`. Account passwords are hashed using Argon2id. LinkedIn and GitHub access tokens are encrypted. The development token key is in `data/token.key`, unless a stable Fernet `TOKEN_KEY` is supplied. Application receipt keys use `data/receipts.key`. Protect and back up these files. Losing the token key requires reconnecting. Changing the receipt key breaks deduplication against past events.
- Chat text, saved notes, generated images, job counts and drafts are stored locally without database-level encryption. Keep the project private. The configured writing service receives relevant conversation text, saved notes and draft material. Optional search and image services receive queries and illustration prompts. LinkedIn credentials and tool results are excluded from the model’s history input.
- Identity questions are filtered before routing. The writing instructions and output checks also discourage disclosure. App errors are sanitized. This is a conversational safeguard, not a guarantee against every adversarial prompt. The operator can see the server-side configuration. Never expose the source directory or `.env` to end users.
- The supplied launcher listens on loopback. For an internet-facing deployment add managed authentication or registration controls, HTTPS, request limits, protected secrets and backups, and an appropriate privacy and retention policy. Use one server process for this local SQLite build. Keep OAuth query strings out of proxy logs.
- A timed-out publication is marked uncertain and is not automatically retried. Check your LinkedIn profile before making another draft. Monitoring failures do not reset verified counts to zero.

## Project files

| File | Purpose |
| --- | --- |
| `app_ui.py`, `static/` | FastAPI, local accounts, chat UI, file input, approval and OAuth callback |
| `chat.py` | Conversation routing, memory cues, protected questions and revisions |
| `linkedin_agent.py` | Intake, research, plan, parallel writers, critic, fact checker and optional image workflow |
| `storage.py` | SQLite persistence and per-user access |
| `github_mcp.py` | Public and connected read-only GitHub clients, account binding, preview and commit checks |
| `project_files.py` | File selection, filtering, notebook parsing and practice summaries |
| `project_writer.py` | Extract findings, check supporting excerpts and attach source details to drafts |
| `linkedin_mcp.py` | Official Python MCP SDK client and FastMCP server with private in-process transport |
| `linkedin_api.py` | LinkedIn authorization, posting, image upload and engagement requests |
| `recruiting.py` | Signed Apply Connect event mirror and per-job counts |
| `image_generation_model.py` | Optional image service |
| `evaluate.py`, `eval_set.json` | Eight generation evaluation cases |
| `tests/` | Offline tests using simulated API responses and temporary SQLite data |

The LinkedIn MCP client opens a session scoped to the signed-in user. Ordinary sessions have account status, tracking, engagement and applicant-count tools. Only an approved review creates a publish session. Its tool takes no arbitrary post text and reads the exact reviewed draft from SQLite. The plugin runs inside Postroom and does not expose a public MCP endpoint.

## Verification

With the same virtual environment active, run `python -m pip install pytest` and `python -m pytest -q`. The suite uses temporary databases, a simulated GitHub REST API, a simulated remote MCP peer, the actual MCP client and simulated writing and LinkedIn responses. It does not publish anything. To run the writing evaluation separately, configure the writing key and run `python evaluate.py` from the project directory. This makes live writing requests, can use your quota and saves `eval_results.csv`. It never invokes the publish tool.

## LinkedIn documentation

- [OAuth authorization code flow](https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow) and [OpenID Connect](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/sign-in-with-linkedin-v2)
- [Share on LinkedIn](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin), [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api) and [Images API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/images-api)
- [Member post statistics](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/members/post-statistics) and [Social metadata](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/social-metadata-api)
- [Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect) and [Receiving applications](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect/receive-applications)
