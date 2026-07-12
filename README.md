# Gmail MCP + LangGraph Agent

A minimal, from-scratch project: a custom **MCP server** that exposes your Gmail
inbox as tools, connected to a **LangGraph ReAct agent** as the **MCP client**.
Ask it: *"list emails I've received from job applications"* and it will search,
inspect, and summarize them.

---

## 0. Folder structure

```
gmail-mcp-agent/
├── requirements.txt
├── .env.example          -> copy to .env
├── credentials/          -> your Google OAuth files go here (gitignored)
├── mcp_server/
│   └── gmail_server.py   -> the MCP SERVER (exposes Gmail as tools)
└── agent/
    ├── graph.py          -> the MCP CLIENT + LangGraph agent
    └── main.py           -> run this
```

---

## 1. Google Cloud Console setup (one-time, ~5 minutes)

This is the part most people get stuck on, so follow it exactly.

1. Go to https://console.cloud.google.com/ and create a new project (or pick an existing one).
2. In the left sidebar: **APIs & Services → Library**. Search **"Gmail API"** → click **Enable**.
3. **APIs & Services → OAuth consent screen**:
   - User type: **External** (unless you have a Google Workspace org).
   - Fill in app name (e.g. "Personal Gmail MCP Agent"), your email as support/dev contact.
   - Scopes: you can skip adding scopes here — the code requests the scope directly.
   - **Test users**: add your own Gmail address here. While the app is in "Testing" status,
     only listed test users can authorize it — that's fine for a personal project.
4. **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Name it anything (e.g. "gmail-mcp-server")
   - Click **Create** → click **Download JSON**
5. Rename the downloaded file to `credentials.json` and place it at:
   ```
   gmail-mcp-agent/credentials/credentials.json
   ```

That file is your app's OAuth *client* identity (not a per-user secret) — it's what
lets your script kick off the "Allow access?" consent screen. Keep it out of git anyway.

---

## 2. Install

```powershell
cd gmail-mcp-agent
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Copy the env file and add your Anthropic key:
```powershell
copy .env.example .env
# edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

---

## 3. First run (this does the OAuth dance)

```powershell
python agent\main.py
```

What happens:
1. `agent/main.py` starts the LangGraph agent.
2. `graph.py`'s `MultiServerMCPClient` launches `mcp_server/gmail_server.py` as a
   subprocess (this is the MCP **stdio transport** — see the concept note below).
3. Inside the server, since no `credentials/token.json` exists yet, your browser
   pops open to Google's consent screen. Log in, click **Allow**.
4. The server caches a refresh token to `credentials/token.json`. Every run after
   this is fully silent (no browser).
5. The MCP handshake happens (`initialize` → `initialized` → `tools/list`), the
   LangGraph agent discovers the two tools (`list_emails`, `get_email_body`), and
   the ReAct loop runs: it calls `list_emails` with a Gmail search query it constructs
   itself, inspects the results, and prints a summary.

You should see something like:

```
=== AGENT RESPONSE ===

Here are the job application emails I found from the last 60 days:

1. Greenhouse (no-reply@greenhouse.io) — "Your application to Acme Corp was received" — Jun 14, 2026
2. Lever (careers@lever.co) — "Thank you for applying to Senior AI Engineer" — Jun 20, 2026
...
```

---

## 4. Understanding what just happened (MCP concepts in this project)

| Concept | Where it shows up here |
|---|---|
| **MCP Server** | `mcp_server/gmail_server.py` — an independent process exposing tools |
| **MCP Client** | `MultiServerMCPClient` inside `graph.py` — manages the 1:1 session with the server |
| **Host** | Your LangGraph agent process (`main.py`) — owns the LLM loop |
| **Tools** | `list_emails`, `get_email_body` — decorated with `@mcp.tool()`, schema auto-derived from type hints |
| **Prompts** | `find_job_application_emails` — a bonus example of the MCP "prompts" primitive |
| **Transport** | `stdio` — subprocess + stdin/stdout, since client and server run on the same machine |
| **Lifecycle** | Handled for you by `client.get_tools()`: initialize → initialized → tools/list |
| **OAuth 2.0** | `get_gmail_service()` in `gmail_server.py` — one-time browser consent, cached refresh token |
| **MIME parsing** | `_extract_plain_text()` — recursively walks the email's part-tree to find and decode the body |
| **ReAct agent** | `create_react_agent()` in `graph.py` — the reason→act→observe loop |

---

## 5. Sanity-check the server on its own (optional, good debugging habit)

You can test the MCP server in isolation with the official **MCP Inspector**
(no LangGraph involved) before wiring it into the agent — useful whenever a tool
misbehaves and you want to rule out "is it the server or the agent?":

```powershell
npx @modelcontextprotocol/inspector python mcp_server\gmail_server.py
```

This opens a browser UI where you can manually call `list_emails` and see the raw
JSON-RPC traffic — the same `tools/list` / `tools/call` exchange described in the
MCP guide, just visualized.

---

## 6. Where to go next

- **Swap the transport to Streamable HTTP** once you want this server reachable by
  more than one local agent (e.g., also expose it to a Slack bot). Business logic
  in `gmail_server.py` doesn't change — only `mcp.run(transport=...)` and how the
  client connects.
- **Add a `search_and_summarize` tool** that chains `list_emails` + `get_email_body`
  server-side, if you find the agent is making too many round trips.
- **Add more Google scopes/tools** (e.g., `gmail.modify` to let the agent label
  emails as "Job Applications") — remember to update `SCOPES` and re-auth (delete
  `token.json` to force a fresh consent with the new scope).
- **Move this from stdio to your ECS Fargate pattern**: this is the same shape as
  the CRM MCP server discussed for your Sales Agent — a good next exercise once
  this Gmail version feels solid.

---

## 7. Web app (login + chat UI)

This project now includes a small FastAPI backend + a vanilla HTML/CSS/JS frontend,
so you can talk to the agent from a browser instead of the CLI.

```
gmail-mcp-agent/
├── backend/
│   ├── auth.py         -> password hashing (bcrypt) + signed session cookies
│   ├── setup_auth.py   -> ONE-TIME script: sets your password + session secret
│   └── server.py       -> FastAPI app: /api/login, /api/chat, serves frontend/
└── frontend/
    ├── index.html
    ├── styles.css
    └── app.js
```

### One-time setup

```powershell
.venv\Scripts\activate
pip install -r requirements.txt
python backend\setup_auth.py
```

This prompts you for a password (never stored raw - only its bcrypt hash goes
into `.env`) and writes a random `SESSION_SECRET` into `.env` for signing
login cookies.

### Run the web app

```powershell
uvicorn backend.server:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser. Enter the password you set,
and you'll land on the chat UI. The backend connects to the Gmail MCP server
ONCE at startup (not per-request) and keeps the LangGraph agent warm in memory.

### How auth works (quick recap)

- Your password is never stored - only a **bcrypt hash** of it (`APP_PASSWORD_HASH`
  in `.env`). Login compares hash-to-hash, never plaintext-to-plaintext.
- After a correct login, the server sets a **signed, expiring cookie**
  (`SESSION_MAX_AGE_MINUTES` in `.env`, default 12 hours) using `SESSION_SECRET`.
  Only the server can produce a validly-signed cookie, so it can't be forged.
- `/api/chat` checks this cookie on every request; the static frontend files
  are public (they contain no data), but no Gmail data ever moves without a
  valid session.
- This is a **single shared password**, not a multi-account login system - exactly
  what you asked for ("login only I am aware of"). If you ever need multiple
  distinct users, that's a bigger step up (a real user database, per-user Gmail
  OAuth tokens) - ask if you get there.

### If you change your password later

Just re-run `python backend\setup_auth.py` - it overwrites the old hash/secret.
Note this also invalidates any currently logged-in session (old cookies won't
verify against a new secret), which is the correct/expected behavior.

---

## 8. Sending email (draft-then-confirm)

The agent can now compose and send emails, through two new MCP tools in
`gmail_server.py`: `create_email_draft` and `send_last_draft` (plus
`discard_last_draft` to cancel). It never sends anything in one shot -
it always creates a Gmail draft first, shows it to you in chat, and only
sends after you reply with something like "yes, send it".

### One-time re-authorization required

Sending requires a broader OAuth scope (`gmail.compose`, in addition to your
existing `gmail.readonly`). Since your cached `credentials/token.json` was
issued for the old, narrower scope, you need to force one fresh consent:

```powershell
del credentials\token.json
```

Next time you run the app (`uvicorn backend.server:app --reload --port 8000`
and then send any message), the Gmail MCP server will notice there's no
valid token and pop your browser open for a new consent screen - this time
it'll also ask permission to "compose and send email on your behalf". Approve
it, and a new `token.json` covering both scopes gets cached, same as before.

### Example flow

```
You:   Send an email to priya@example.com about following up on my
       interview from last week
Agent: Here's the draft I've prepared:
         To: priya@example.com
         Subject: Following Up on Our Interview
         Body: Hi Priya, ...
       Want me to send this, or should I change anything?
You:   looks good, send it
Agent: Sent! ...
```

If you say "actually don't send that" instead, the agent calls
`discard_last_draft` and nothing is sent.

