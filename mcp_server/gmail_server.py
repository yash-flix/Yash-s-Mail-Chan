

import base64
import os
import sys
from datetime import datetime, timedelta
from typing import Optional

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from mcp.server.fastmcp import FastMCP

load_dotenv()

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
# Read-only scope: this server can NEVER send, delete, or modify email.
# Least-privilege is the right default for any MCP server touching real data.
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

CREDENTIALS_PATH = os.getenv("GMAIL_CREDENTIALS_PATH", "credentials/credentials.json")
TOKEN_PATH = os.getenv("GMAIL_TOKEN_PATH", "credentials/token.json")

# ---------------------------------------------------------------------------
# GOOGLE OAUTH — see "Concept 1" in the chat explanation.
# This function is called once per process start. It reuses a cached
# refresh token if present; otherwise it opens a browser for the one-time
# consent screen.
# ---------------------------------------------------------------------------
def get_gmail_service():
    creds: Optional[Credentials] = None

    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    # Refresh expired token silently, or run the interactive flow the first time
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_PATH):
                print(
                    f"ERROR: Google OAuth client file not found at {CREDENTIALS_PATH}. "
                    "See README.md step 1 (Google Cloud Console setup).",
                    file=sys.stderr,
                )
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)  # opens your browser

        # Cache the refresh token so future runs skip the browser step
        os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
        with open(TOKEN_PATH, "w") as token_file:
            token_file.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)


# Build the Gmail service ONCE at server startup (not per-tool-call)
gmail_service = get_gmail_service()

# ---------------------------------------------------------------------------
# MCP SERVER — FastMCP turns a plain Python function into an MCP tool via a
# decorator. It auto-generates the JSON Schema for the tool's inputSchema
# from your function's type hints, and the docstring becomes the tool
# "description" the LLM sees when deciding whether to call it.
# ---------------------------------------------------------------------------
mcp = FastMCP("gmail-server")


@mcp.tool()
def list_emails(
    query: str = "",
    max_results: int = 5,
    days_back: Optional[int] = None,
    from_person: Optional[str] = None,
    to_person: Optional[str] = None,
) -> str:
    """
    Search Gmail and return lightweight metadata for matching emails.

    Prefer these STRUCTURED parameters over hand-writing Gmail query syntax -
    they're computed in Python so they're never wrong (especially dates):
      - days_back: only emails from the last N days (e.g. 15, 60). The tool
        computes the exact after: date itself - don't compute dates yourself.
      - from_person: filter to emails FROM a person/company - a name or email
        fragment (e.g. "Tejaswi Chavan", "careers@", "linkedin").
      - to_person: filter to emails sent TO a specific address (rarely needed
        since your inbox is already addressed to you - use for aliases only).
      - query: any EXTRA raw Gmail search syntax not covered above, e.g.
        'subject:(application OR interview OR "thank you for applying")',
        'is:unread', 'has:attachment'. Combine freely with the structured
        params above - everything is AND-ed together automatically.

    IMPORTANT (free-tier token budget): keep `max_results` small (5-8). Prefer
    a narrow, specific combination of the params above over a broad query with
    a large max_results - this keeps the tool result small enough to fit
    within the LLM provider's per-minute token limit.

    Returns a JSON string: {"query_used": "...", "count": N, "emails": [...]}.
    Each email has: id, from, subject, date, snippet (truncated to 120 chars).
    Use `get_email_body` with an email's `id` if you need the full content.
    """
    max_results = min(max_results, 10)

    query_parts = [query] if query else []
    if days_back is not None:
        after_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y/%m/%d")
        query_parts.append(f"after:{after_date}")
    if from_person:
        query_parts.append(f"from:{from_person}")
    if to_person:
        query_parts.append(f"to:{to_person}")

    full_query = " ".join(p for p in query_parts if p).strip()

    results = (
        gmail_service.users()
        .messages()
        .list(userId="me", q=full_query, maxResults=max_results)
        .execute()
    )
    message_stubs = results.get("messages", [])

    emails = []
    for stub in message_stubs:
        msg = (
            gmail_service.users()
            .messages()
            .get(userId="me", id=stub["id"], format="metadata",
                 metadataHeaders=["From", "Subject", "Date"])
            .execute()
        )
        headers = {h["name"]: h["value"] for h in msg["payload"]["headers"]}
        snippet = msg.get("snippet", "")
        emails.append({
            "id": msg["id"],
            "from": headers.get("From", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "snippet": snippet[:120],  # truncate - full body is available via get_email_body
        })

    import json
    return json.dumps({"query_used": full_query, "count": len(emails), "emails": emails}, indent=2)


@mcp.tool()
def get_email_body(message_id: str) -> str:
    """
    Fetch and decode the full plain-text body of a single email.
    Use this AFTER list_emails when you need more than the snippet
    (e.g., to confirm an email is really a job application and not spam).

    `message_id` must be an id returned by list_emails.
    """
    msg = (
        gmail_service.users()
        .messages()
        .get(userId="me", id=message_id, format="full")
        .execute()
    )
    body_text = _extract_plain_text(msg["payload"])
    return body_text or "(no plain-text body found)"


def _extract_plain_text(payload: dict) -> str:
    """
    Recursively walk the MIME part tree to find a text/plain part and
    base64url-decode it. See "Concept 2: MIME" in the chat explanation.
    """
    if payload.get("mimeType") == "text/plain" and "data" in payload.get("body", {}):
        data = payload["body"]["data"]
        return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    for part in payload.get("parts", []):
        text = _extract_plain_text(part)
        if text:
            return text
    return ""


# ---------------------------------------------------------------------------
# BONUS: the "prompts" MCP primitive (mentioned in the earlier guide).
# A prompt is a reusable, parameterized template the SERVER ships, that a
# client can fetch and hand to the LLM. This isn't required for the demo to
# work, but shows the third server-side primitive in action.
# ---------------------------------------------------------------------------
@mcp.prompt()
def find_job_application_emails(days_back: int = 60) -> str:
    """Prompt template: instructions for finding job-application emails."""
    return (
        f"Search my Gmail for emails related to job applications I have received "
        f"in the last {days_back} days. Try Gmail queries like: "
        f'subject:(application OR "thank you for applying" OR interview OR offer) '
        f"combined with after:<date>. List sender, subject, and date for each match."
    )


if __name__ == "__main__":
    # stdio: the LangGraph host spawns this file as a subprocess and talks
    # over stdin/stdout. NEVER print() debug output here - only sys.stderr,
    # or you'll corrupt the JSON-RPC stream on stdout.
    mcp.run(transport="stdio")
