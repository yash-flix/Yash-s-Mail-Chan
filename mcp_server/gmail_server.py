"""
gmail_server.py
================
An MCP server that exposes your Gmail inbox as MCP *tools*.

WHAT THIS SERVER EXPOSES (its "capabilities"):
  Tools:
    - list_emails(query, max_results, days_back, from_person, to_person)
    - get_email_body(message_id)
    - create_email_draft(to, subject, body)   -> creates a DRAFT, never sends
    - send_last_draft()                        -> sends the most recent draft
    - discard_last_draft()                      -> deletes the pending draft

Both read tools are intentionally GENERIC (not "find_job_emails"). The DOMAIN
INTELLIGENCE (knowing what a job-application email looks like, constructing
the right Gmail search query) lives in the AGENT/LLM layer, not the server.
"""

import base64
import json
import os
import sys
from datetime import datetime, timedelta
from email.mime.text import MIMEText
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
# gmail.readonly: search/read emails (list_emails, get_email_body).
# gmail.compose: create/send/delete DRAFTS only - does NOT grant permission
#   to modify/delete existing real messages. Together these are still
#   least-privilege for what this server needs to do.
# NOTE: adding a new scope requires deleting credentials/token.json once so
# the OAuth consent screen re-prompts and re-authorizes with the new scope.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]

CREDENTIALS_PATH = os.getenv("GMAIL_CREDENTIALS_PATH", "credentials/credentials.json")
TOKEN_PATH = os.getenv("GMAIL_TOKEN_PATH", "credentials/token.json")


# ---------------------------------------------------------------------------
# GOOGLE OAUTH - see "Concept 1" from earlier in the chat.
# ---------------------------------------------------------------------------
def get_gmail_service():
    creds: Optional[Credentials] = None

    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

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

        os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
        with open(TOKEN_PATH, "w") as token_file:
            token_file.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)


gmail_service = get_gmail_service()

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
            "snippet": snippet[:120],
        })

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
    base64url-decode it. See "Concept 2: MIME" from earlier in the chat.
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
# SENDING EMAIL - draft-then-confirm pattern.
#
# _last_draft holds the most recently created draft's details IN THE SERVER
# PROCESS's memory, not in the LLM's context, since asking a small free-tier
# model to remember and pass back a draft ID turn-to-turn is fragile.
# send_last_draft/discard_last_draft take NO id argument at all.
# ---------------------------------------------------------------------------
_last_draft = {"id": None, "to": None, "subject": None, "body": None}


@mcp.tool()
def create_email_draft(to: str, subject: str, body: str) -> str:
    """
    Create a Gmail DRAFT. This does NOT send anything - it only saves a draft
    you can review. ALWAYS use this tool (never send_last_draft) the first
    time a user asks you to email someone, and show them the draft's to/
    subject/body afterwards. Only call send_last_draft in a LATER turn, after
    the user has explicitly confirmed (e.g. "yes send it", "looks good, send").

    Args:
      to: recipient's email address.
      subject: a concise, appropriate subject line - write this yourself
        based on what the user described the email should be about.
      body: the FULL email body - write a complete, well-formatted, polite
        email (greeting, a couple of sentences of substance, sign-off) based
        on the user's short description. Don't just restate their description
        verbatim; actually compose a proper email from it.

    Returns a JSON string with the draft's id/to/subject/body so you can show
    the user exactly what will be sent before they confirm.
    """
    message = MIMEText(body)
    message["to"] = to
    message["subject"] = subject

    encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
    draft = (
        gmail_service.users()
        .drafts()
        .create(userId="me", body={"message": {"raw": encoded_message}})
        .execute()
    )

    _last_draft.update({"id": draft["id"], "to": to, "subject": subject, "body": body})

    return json.dumps({
        "draft_id": draft["id"],
        "to": to,
        "subject": subject,
        "body": body,
        "note": (
            "This is a DRAFT only - nothing has been sent. Show this to the "
            "user and wait for their explicit confirmation before calling "
            "send_last_draft."
        ),
    }, indent=2)


@mcp.tool()
def send_last_draft() -> str:
    """
    Send the most recently created draft (from create_email_draft).
    ONLY call this after the user has explicitly confirmed in their own
    message that they want it sent. Never call this in the same turn you
    created the draft, and never call it on your own initiative.
    """
    if not _last_draft["id"]:
        return "There is no pending draft to send. Create one first with create_email_draft."

    sent = (
        gmail_service.users()
        .drafts()
        .send(userId="me", body={"id": _last_draft["id"]})
        .execute()
    )
    sent_to = _last_draft["to"]
    sent_subject = _last_draft["subject"]
    _last_draft.update({"id": None, "to": None, "subject": None, "body": None})

    return json.dumps({
        "status": "sent",
        "to": sent_to,
        "subject": sent_subject,
        "gmail_message_id": sent.get("id"),
    })


@mcp.tool()
def discard_last_draft() -> str:
    """
    Discard (permanently delete) the most recently created draft WITHOUT
    sending it. Call this if the user says they don't want to send it,
    want to cancel, or want to start over with a different draft.
    """
    if not _last_draft["id"]:
        return "There is no pending draft to discard."

    gmail_service.users().drafts().delete(userId="me", id=_last_draft["id"]).execute()
    _last_draft.update({"id": None, "to": None, "subject": None, "body": None})
    return "Draft discarded - nothing was sent."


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
    mcp.run(transport="stdio")
