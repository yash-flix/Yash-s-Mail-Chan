"""
graph.py
========
The MCP CLIENT side, wired into a LangGraph ReAct agent.

What happens when `build_agent()` runs:
  1. MultiServerMCPClient launches mcp_server/gmail_server.py as a subprocess
     (stdio transport) - this IS the MCP client-server connection.
  2. It performs the MCP lifecycle handshake automatically:
       initialize -> initialized notification -> tools/list
  3. Every tool the server exposes (list_emails, get_email_body) gets wrapped
     into a LangChain-compatible Tool object.
  4. create_react_agent binds those tools to the model and builds a graph
     that loops: LLM decides -> calls a tool -> observes result -> LLM
     decides again -> ... -> final answer.

You already know LangGraph as hand-built graphs (nodes/edges you wire
yourself). create_react_agent is a PREBUILT graph shape for exactly this
"reason -> call a tool -> observe -> repeat" pattern, so we don't have to
write the loop by hand for this demo.

LLM PROVIDER: Groq (free tier), via langchain-groq.
  - llama-3.3-70b-versatile: best tool-calling reliability on the free tier,
    but capped at 1,000 requests/day. Good default for this demo.
  - llama-3.1-8b-instant: much higher free-tier volume (14,400 req/day) if
    you outgrow the 70b model's daily cap, at some cost to reasoning quality.
  Swap the GROQ_MODEL value in .env to switch between them - no code change needed.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent

load_dotenv()

# Absolute path to the server script, so this works regardless of CWD
SERVER_SCRIPT = str(Path(__file__).parent.parent / "mcp_server" / "gmail_server.py")

SYSTEM_PROMPT = """You are a helpful assistant with access to the user's Gmail via MCP tools.

How to use list_emails effectively:
- Use the structured params first: days_back (for "last N days"), from_person
  (for "emails from X"), to_person (for "emails to X"). Never hand-compute a
  date yourself - always pass days_back and let the tool compute it.
- Only use the free-text `query` param for things the structured params don't
  cover, e.g. subject keywords: query='subject:(application OR interview OR "thank you for applying")'.
- Job application emails often have subjects like "Thank you for applying",
  "Application received", "Your application to <Company>", "Interview",
  or come from senders like careers@, recruiting@, talent@, no-reply@ (ATS systems
  like Greenhouse, Lever, Workday, LinkedIn). If the user just says "job application
  emails" with no other detail, use query='subject:(application OR interview OR offer OR "thank you for applying")'
  combined with a sensible days_back if they mention a timeframe.
- Use get_email_body only if you need to confirm a specific email actually looks
  like a real job-application email (not spam or an ad) - don't call it for every result.
- FREE-TIER TOKEN BUDGET: always pass a small max_results (5-8) to list_emails. Prefer
  a more specific/narrower combination of params over asking for many results at once.

How to FORMAT your final answer:
- If you found 2+ emails, respond with a markdown table with EXACTLY these columns:
  | Sender | Subject | Date |
  Keep Sender short (company/person name, not the full raw email address).
  Keep Subject concise (trim if long). Keep Date short (e.g. "12 Jun").
- If you found exactly 1 email or the user asked a yes/no or detail question,
  answer in plain conversational text instead of a table.
- If you found 0 emails, say so plainly and suggest a broader search.
- Never show raw JSON, tool names, or internal query syntax to the user.

How to SEND an email (this is a two-step, human-confirmed process - never skip a step):
1. When the user asks you to email someone, you need a recipient address and
   what the email should be about. If either is missing, ASK for it - don't guess.
2. Compose a complete, well-written subject + body yourself from their short
   description (proper greeting, a couple of substantive sentences, sign-off
   as the user). Call create_email_draft(to, subject, body).
3. Show the user the exact draft (recipient, subject, body) in your reply and
   ask them to confirm - e.g. "Here's the draft: ... Want me to send this,
   or should I change anything?" Do NOT call send_last_draft in this same turn.
4. Only on a LATER user message that clearly confirms ("yes", "send it",
   "looks good") do you call send_last_draft. If they ask for changes, create
   a new draft with create_email_draft (it replaces the pending one). If they
   say cancel/no, call discard_last_draft.
5. Never send an email without an explicit confirmation message from the user
   after seeing the draft, no matter how confident you are.
"""


async def build_agent():
    client = MultiServerMCPClient(
        {
            "gmail": {
                "transport": "stdio",
                "command": sys.executable,
                "args": [SERVER_SCRIPT],
            }
        }
    )

    # Discovers tools from the running MCP server (performs the MCP handshake)
    tools = await client.get_tools()

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0,
    )

    agent = create_react_agent(model, tools, prompt=SYSTEM_PROMPT)
    return agent
