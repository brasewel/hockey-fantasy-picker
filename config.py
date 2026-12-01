
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

CLIENT_ID = os.getenv("YAHOO_CLIENT_ID")
CLIENT_SECRET = os.getenv("YAHOO_CLIENT_SECRET")
REDIRECT_URI = os.getenv("YAHOO_REDIRECT_URI")
TEAM_NAME = os.getenv("FANTASY_TEAM_NAME")
LEAGUE_KEY = os.getenv("YAHOO_LEAGUE_KEY")
TEAM_KEY = os.getenv("YAHOO_TEAM_KEY")
AUTH_URL = "https://api.login.yahoo.com/oauth2/request_auth"
TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
API_BASE_URL = "https://fantasysports.yahooapis.com/fantasy/v2"

TOKEN_FILE = BASE_DIR / "tokens.json"


def validate_config():
    settings = {
        "YAHOO_CLIENT_ID": CLIENT_ID,
        "YAHOO_CLIENT_SECRET": CLIENT_SECRET,
        "YAHOO_REDIRECT_URI": REDIRECT_URI,
        "FANTASY_TEAM_NAME": TEAM_NAME,
    }

    missing = [
        name for name, value in settings.items()
        if not value or value.startswith("your_")
    ]

    if missing:
        raise ValueError(
            f"Missing configuration: {', '.join(missing)}"
        )

    print("Configuration loaded successfully.")
    print(f"Fantasy team: {TEAM_NAME}")
    print(f"Redirect URI: {REDIRECT_URI}")
    print("Yahoo Client ID: Configured")
    print("Yahoo Client Secret: Configured")


if __name__ == "__main__":
    validate_config()
