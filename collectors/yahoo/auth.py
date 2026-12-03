
import json
import os
import secrets
import time
import webbrowser

from urllib.parse import urlencode, urlparse

import requests
from flask import Flask, request

from config import (
    BASE_DIR,
    CLIENT_ID,
    CLIENT_SECRET,
    REDIRECT_URI,
    AUTH_URL,
    TOKEN_URL,
    TOKEN_FILE,
    validate_config,
)

from infrastructure.api_monitor import monitored_call

app = Flask(__name__)
oauth_state = secrets.token_urlsafe(32)
callback_completed = False


def save_tokens(tokens):
    tokens["expires_at"] = (
        time.time() + int(tokens.get("expires_in", 3600))
    )

    temp_file = TOKEN_FILE.with_suffix(".tmp")

    fd = os.open(
        temp_file,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        0o600,
    )

    with os.fdopen(fd, "w") as file:
        json.dump(tokens, file, indent=2)

    os.replace(temp_file, TOKEN_FILE)
    os.chmod(TOKEN_FILE, 0o600)

    print("Yahoo tokens saved securely.")


def load_tokens():
    if not TOKEN_FILE.exists():
        return None

    with open(TOKEN_FILE, "r") as file:
        return json.load(file)


def get_authorization_url():
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "state": oauth_state,
    }

    return f"{AUTH_URL}?{urlencode(params)}"


def request_tokens(data):
    response = monitored_call(
        "yahoo_auth",
        "token_request",
        "POST",
        requests.post,
        TOKEN_URL,
        auth=(CLIENT_ID, CLIENT_SECRET),
        data=data,
        timeout=30,
    )

    if not response.ok:
        raise RuntimeError(
            f"Yahoo token request failed: HTTP "
            f"{response.status_code}"
        )

    return response.json()


def exchange_code(code):
    tokens = request_tokens({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
    })

    save_tokens(tokens)
    return tokens


def refresh_access_token():
    existing = load_tokens()

    if not existing or not existing.get("refresh_token"):
        raise RuntimeError(
            "No refresh token found. Run python auth.py."
        )

    tokens = request_tokens({
        "grant_type": "refresh_token",
        "refresh_token": existing["refresh_token"],
        "redirect_uri": REDIRECT_URI,
    })

    if not tokens.get("refresh_token"):
        tokens["refresh_token"] = existing["refresh_token"]

    save_tokens(tokens)
    return tokens["access_token"]


def get_access_token():
    tokens = load_tokens()

    if not tokens:
        raise RuntimeError(
            "Not authenticated. Run python auth.py first."
        )

    if time.time() >= tokens.get("expires_at", 0) - 60:
        return refresh_access_token()

    return tokens["access_token"]


@app.route("/callback")
def callback():
    global callback_completed

    if callback_completed:
        return "Authorization already completed.", 400

    received_state = request.args.get("state", "")

    if not secrets.compare_digest(received_state, oauth_state):
        return "Invalid authorization state.", 400

    if request.args.get("error"):
        return "Yahoo authorization was denied or failed.", 400

    code = request.args.get("code")

    if not code:
        return "No authorization code received.", 400

    try:
        exchange_code(code)
        callback_completed = True
        return """
        <h1>Yahoo Authorization Successful!</h1>
        <p>Your fantasy hockey assistant is authenticated.</p>
        <p>You can close this window and stop the local server.</p>
        """

    except (requests.RequestException, RuntimeError):
        print("Token exchange failed.")
        return "Token exchange failed. Check the terminal.", 502


if __name__ == "__main__":
    validate_config()

    cert = BASE_DIR / "certs" / "cert.pem"
    key = BASE_DIR / "certs" / "key.pem"

    if not cert.exists() or not key.exists():
        raise RuntimeError("Local HTTPS certificates missing.")

    redirect = urlparse(REDIRECT_URI)

    if (
        redirect.scheme != "https"
        or redirect.hostname != "localhost"
        or redirect.path != "/callback"
    ):
        raise RuntimeError("Unexpected redirect URI.")

    # Avoid logging callback URLs containing OAuth codes.
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    print("Starting Yahoo authorization...")
    print("Waiting for Yahoo callback...")

    webbrowser.open(get_authorization_url())

    app.run(
        host="127.0.0.1",
        port=redirect.port or 8080,
        ssl_context=(str(cert), str(key)),
        debug=False,
        use_reloader=False,
    )
