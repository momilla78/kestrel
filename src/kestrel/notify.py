"""Slack Incoming Webhook.

The webhook URL is a credential: it is validated, never logged, and kept out of
every error message.
"""
import json
import re
import urllib.error
import urllib.request

WEBHOOK_PREFIX = "https://hooks.slack.com/services/"


class NotifyError(Exception):
    pass


def escape(text: str) -> str:
    """Third-party text (titles, company names) must not inject links or @channel."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link(url: str, label: str) -> str:
    if not url.startswith("https://") or re.search(r"[\s<>|]", url):
        return escape(label)
    return f"<{url}|{escape(label)}>"


def post(webhook: str, text: str) -> None:
    if not webhook.startswith(WEBHOOK_PREFIX):
        raise NotifyError("webhook is not a hooks.slack.com/services URL")
    req = urllib.request.Request(
        webhook,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                raise NotifyError(f"Slack answered HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        raise NotifyError(f"Slack answered HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        # The reason can carry the URL: scrub anything that looks like a webhook.
        reason = re.sub(r"https://hooks\.slack\.com/\S*", "[webhook]", str(getattr(e, "reason", e)))
        raise NotifyError(f"Slack unreachable: {reason}") from None
