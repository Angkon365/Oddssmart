"""
Telegram delivery — the free tier's channel (spec section 2).

Posting is best-effort by design: a Telegram outage must never stop an
alert reaching the dashboard, which is what paying customers are on.
"""
from __future__ import annotations

import logging

from .http import HttpClient

log = logging.getLogger(__name__)


# Every character Telegram's MarkdownV2 treats as markup. The backslash
# is in here too, and that is exactly why this has to be a single pass:
# escaping in a loop re-escapes the backslashes the loop just inserted,
# turning "1-1" into "1\\\\-1" and making Telegram reject the message.
_MARKDOWN_V2_SPECIALS = frozenset(r"_*[]()~`>#+-=|{}.!\\")


def escape_markdown(text: str) -> str:
    """Escape MarkdownV2's reserved characters, exactly once each."""
    if not text:
        return ""
    return "".join(
        "\\" + ch if ch in _MARKDOWN_V2_SPECIALS else ch
        for ch in text
    )


def format_alert(
    *,
    home_team: str,
    away_team: str,
    league: str | None,
    minute: int | None,
    score: str,
    detail: str,
    odds_before: float | None,
    odds_after: float | None,
) -> str:
    """The message posted to the group."""
    lines = [
        "🟥 *RED CARD ODDS DROP*",
        "",
        f"*{escape_markdown(home_team)}* {escape_markdown(score)} *{escape_markdown(away_team)}*",
    ]
    meta = []
    if league:
        meta.append(escape_markdown(league))
    if minute is not None:
        meta.append(escape_markdown(f"{minute}'"))
    if meta:
        lines.append(" · ".join(meta))

    lines.append("")
    lines.append(escape_markdown(detail))

    if odds_before and odds_after:
        drift = (odds_after - odds_before) / odds_before * 100
        lines.append("")
        # Code spans are literal in MarkdownV2, so the prices need no
        # escaping; the parenthesised percentage sits outside one and does.
        lines.append(
            f"`{odds_before:.2f}` → `{odds_after:.2f}` "
            + escape_markdown(f"({drift:+.0f}%)")
        )

    lines.append("")
    lines.append("_Real\\-time alerts on the dashboard_")
    return "\n".join(lines)


class TelegramNotifier:
    """Posts alerts to the configured group."""

    def __init__(self, token: str, chat_id: str, http: HttpClient | None = None) -> None:
        self.token = token
        self.chat_id = chat_id
        self.http = http or HttpClient()

    @property
    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, message: str) -> bool:
        """True when Telegram accepted the message."""
        if not self.configured:
            log.debug("Telegram not configured; skipping post")
            return False

        result = self.http.post_json(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            {
                "chat_id": self.chat_id,
                "text": message,
                "parse_mode": "MarkdownV2",
                "disable_web_page_preview": True,
            },
        )
        if isinstance(result, dict) and result.get("ok"):
            return True
        log.warning("Telegram rejected the message: %s", result)
        return False
