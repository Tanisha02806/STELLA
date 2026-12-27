"""Gmail access: read mail and save drafts. Never sends.
Run this file once to sign in: python core\\gmail.py"""
import base64
import html
import re
from email.message import EmailMessage
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS = ROOT / "credentials.json"
TOKEN = ROOT / "token_gmail.json"
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",  # needed for drafts
]


def _service(allow_login=False):
    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds or not creds.valid:
        if allow_login:  # only when run by hand, never from the server
            creds = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS), SCOPES).run_local_server(port=0)
        elif creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            raise RuntimeError("Gmail isn't signed in. Run: python core\\gmail.py")
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _headers(message: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}


def list_messages(query: str = "", limit: int = 8) -> list:
    service = _service()
    found = service.users().messages().list(
        userId="me", q=query or "in:inbox is:unread newer_than:3d",
        maxResults=max(1, min(limit, 15))).execute()
    out = []
    for item in found.get("messages", []):
        m = service.users().messages().get(
            userId="me", id=item["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]).execute()
        h = _headers(m)
        out.append({"id": m["id"], "from": h.get("from", ""),
                    "subject": h.get("subject", "(no subject)"),
                    "date": h.get("date", ""),
                    "preview": html.unescape(m.get("snippet", ""))})
    return out


def _find(part: dict, mime: str) -> str:
    """The first body of this type anywhere inside the message."""
    data = part.get("body", {}).get("data")
    if part.get("mimeType") == mime and data:
        data += "=" * (-len(data) % 4)
        return base64.urlsafe_b64decode(data).decode("utf-8", "replace")
    for child in part.get("parts", []):
        text = _find(child, mime)
        if text:
            return text
    return ""


def read_message(message_id: str) -> dict:
    m = _service().users().messages().get(userId="me", id=message_id, format="full").execute()
    text = _find(m["payload"], "text/plain")
    if not text:
        raw = _find(m["payload"], "text/html")
        raw = re.sub(r"(?s)<(style|script).*?</\1>", " ", raw)
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    h = _headers(m)
    return {"from": h.get("from", ""), "subject": h.get("subject", ""),
            "text": re.sub(r"\s+", " ", text).strip()[:4000]}


def create_draft(to: str, subject: str, body: str, reply_to_id: str = "") -> dict:
    service = _service()
    message = EmailMessage()
    message.set_content(body)
    thread = {}
    if reply_to_id:
        m = service.users().messages().get(
            userId="me", id=reply_to_id, format="metadata",
            metadataHeaders=["From", "Reply-To", "Subject", "Message-ID"]).execute()
        h = _headers(m)
        to = to or h.get("reply-to") or h.get("from", "")
        original = h.get("subject", "")
        subject = original if original.lower().startswith("re:") else f"Re: {original}"
        if h.get("message-id"):
            message["In-Reply-To"] = message["References"] = h["message-id"]
        thread = {"threadId": m["threadId"]}
    message["To"] = to
    message["Subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    service.users().drafts().create(
        userId="me", body={"message": {"raw": raw, **thread}}).execute()
    return {"draft_saved": True, "to": to, "subject": subject, "sent": False}


if __name__ == "__main__":
    _service(allow_login=True)
    print(f"Signed in. Recent unread emails: {len(list_messages())}")