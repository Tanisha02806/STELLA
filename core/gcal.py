"""Google Calendar access. Run this file once to sign in: python core\\gcal.py"""
from datetime import datetime, timedelta
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS = ROOT / "credentials.json"
TOKEN = ROOT / "token.json"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]  # events only


def _service(allow_login=False):
    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token and not allow_login:
            creds.refresh(Request())
        elif allow_login:  # only when run by hand, never from the server
            creds = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS), SCOPES).run_local_server(port=0)
        else:
            raise RuntimeError("Calendar isn't signed in. Run: python core\\gcal.py")
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _local(when: dict) -> str:
    """A start or end time in this PC's timezone. All-day events are just a date."""
    if "dateTime" not in when:
        return when["date"]
    return datetime.fromisoformat(when["dateTime"]).astimezone().isoformat()


def list_events(start_date: str = "", days: int = 1) -> list:
    """Events from start_date (YYYY-MM-DD, default today) for a number of days."""
    if start_date:
        start = datetime.fromisoformat(start_date).astimezone()
    else:
        start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=max(1, min(days, 31)))
    result = _service().events().list(
        calendarId="primary", timeMin=start.isoformat(), timeMax=end.isoformat(),
        singleEvents=True, orderBy="startTime", maxResults=50).execute()
    return [
        {
            "title": e.get("summary", "(no title)"),
            "start": _local(e["start"]),
            "end": _local(e["end"]),
            "location": e.get("location", ""),
        }
        for e in result.get("items", [])
    ]


def add_event(title: str, start: str, minutes: int = 60) -> dict:
    """Add an event. start is local time, for example 2027-01-05T15:00"""
    begin = datetime.fromisoformat(start).astimezone()
    end = begin + timedelta(minutes=max(5, minutes))
    body = {"summary": title,
            "start": {"dateTime": begin.isoformat()},
            "end": {"dateTime": end.isoformat()}}
    e = _service().events().insert(calendarId="primary", body=body).execute()
    return {"added": e.get("summary"), "start": _local(e["start"])}


if __name__ == "__main__":
    _service(allow_login=True)
    events = list_events(days=7)
    print(f"Signed in. Events in the next 7 days: {len(events)}")
    for ev in events:
        print(f"  {ev['start']}  {ev['title']}")
