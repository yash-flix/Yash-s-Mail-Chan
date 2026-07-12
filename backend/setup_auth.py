"""
setup_auth.py
=============
One-time setup script. Run this once to:
  1. Choose a password for the web app (you'll type it, it's never shown/stored raw)
  2. Generate a random signing secret for session cookies

It writes both values into your .env file (replacing the REPLACE_ME placeholders).

Run:
    python backend/setup_auth.py
"""

import getpass
import re
import secrets
from pathlib import Path

import bcrypt

ENV_PATH = Path(__file__).parent.parent / ".env"


def main():
    if not ENV_PATH.exists():
        print(f"Could not find {ENV_PATH}. Run this from the project, and make sure .env exists.")
        return

    password = getpass.getpass("Choose a password for your Gmail agent web app: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Passwords didn't match. Run the script again.")
        return
    if len(password) < 6:
        print("Please choose a password at least 6 characters long. Run the script again.")
        return

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    session_secret = secrets.token_hex(32)

    env_text = ENV_PATH.read_text(encoding="utf-8")
    env_text, n1 = re.subn(r"APP_PASSWORD_HASH=.*", f"APP_PASSWORD_HASH={password_hash}", env_text)
    env_text, n2 = re.subn(r"SESSION_SECRET=.*", f"SESSION_SECRET={session_secret}", env_text)

    if n1 == 0 or n2 == 0:
        print("Could not find APP_PASSWORD_HASH / SESSION_SECRET lines in .env - add them manually.")
        return

    ENV_PATH.write_text(env_text, encoding="utf-8")

    print("\nDone! .env updated with APP_PASSWORD_HASH and SESSION_SECRET.")
    print("Start the app with:")
    print("    uvicorn backend.server:app --reload --port 8000")
    print("Then open http://127.0.0.1:8000 in your browser.")


if __name__ == "__main__":
    main()
