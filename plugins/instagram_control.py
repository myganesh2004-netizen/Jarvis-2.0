"""Instagram mobile display, visible-page inspection and current-chat reply."""
from __future__ import annotations

import re
from urllib.parse import urlparse

PLUGIN = {
    "name": "instagram_control",
    "description": (
        "Open JARVIS's phone-shaped Instagram browser, monitor the visible page, "
        "open Direct or a profile, inspect visible chat text, send a requested "
        "message through the HUD, and optionally auto-reply in the currently "
        "open Direct conversation. Sign in inside "
        "the embedded display. Auto-reply is off until explicitly enabled."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["open", "inbox", "profile", "status", "inspect", "close",
                         "send_message", "auto_reply_on", "auto_reply_off"],
            },
            "username": {"type": "STRING", "description": "Instagram username, with or without @."},
            "address": {"type": "STRING", "description": "Optional Instagram URL or username."},
            "message": {"type": "STRING", "description": "Message to send in the currently open Direct conversation."},
        },
        "required": ["action"],
    },
}

APP_CONTROL = {
    "title": "Instagram Control",
    "description": "Open Instagram or its Direct inbox in the JARVIS HUD browser.",
    "actions": [
        {"action": "open", "label": "OPEN INSTAGRAM"},
        {"action": "inbox", "label": "DIRECT INBOX"},
        {"action": "close", "label": "CLOSE DISPLAY"},
    ],
}


def _valid_address(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return True
    if raw.startswith("/"):
        return not raw.startswith("//")
    if "://" in raw or raw.lower().startswith(("instagram.com/", "www.instagram.com/")):
        url = raw if "://" in raw else "https://" + raw
        parsed = urlparse(url)
        return (parsed.scheme == "https" and
                (parsed.hostname or "").lower() in {"instagram.com", "www.instagram.com"})
    return bool(re.fullmatch(r"@?[A-Za-z0-9._]{1,30}", raw))


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    if player is None:
        return "The Instagram display is unavailable in this session."
    try:
        if action == "close":
            player.instagram_close()
            return "Closing the Instagram display and pausing its monitor."

        if action == "open":
            address = str(params.get("address") or "https://www.instagram.com/")
            if not _valid_address(address):
                return "Open an Instagram username or an instagram.com address."
            player.instagram_open(address)
            return "Opening the phone-shaped Instagram display. Sign in there if needed; visible page monitoring starts while it is open."

        if action == "inbox":
            player.instagram_open("https://www.instagram.com/direct/inbox/")
            return "Opening Instagram Direct in the mobile display. Visible page monitoring is active while it stays open."

        if action == "profile":
            username = str(params.get("username") or "").strip().lstrip("@")
            if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username):
                return "Give me a valid Instagram username."
            player.instagram_open(f"https://www.instagram.com/{username}/")
            return f"Opening the Instagram profile @{username}."

        if action == "status":
            state = player.instagram_snapshot()
            if not state.get("open"):
                return "The Instagram display is closed; its monitor is paused."
            changed = int(state.get("change_count") or 0)
            where = "a Direct conversation" if state.get("direct") else "the visible Instagram page"
            return f"Instagram is open and monitoring {where}; {changed} page changes observed."

        if action == "inspect":
            state = player.instagram_snapshot()
            if not state.get("open"):
                return "Open the Instagram display first, then ask me to inspect it."
            text = str(state.get("text") or "").strip()
            if not text:
                return "The Instagram page is still loading or has no visible text."
            return (f"Visible Instagram page ({state.get('url', '')}):\n" + text)[:3600]

        if action == "send_message":
            probe = player.instagram_probe()
            if (not probe.get("open") or not probe.get("direct") or
                    "/direct/t/" not in str(probe.get("url") or "")):
                return "Open one Instagram Direct conversation in the HUD first."
            if not probe.get("input_focused"):
                return "Focus the message box in that Direct conversation first, then ask me to send."
            message = str(params.get("message") or "").strip()
            if not message:
                return "Give me the message text to send."
            delivery = player.instagram_send_message(message, str(probe.get("url") or ""))
            if delivery.get("sent"):
                return "Instagram visibly confirmed the message in the HUD conversation."
            return ("I attempted the send in the HUD, but Instagram did not visibly confirm it. "
                    "I did not retry; check that conversation before sending again. "
                    + str(delivery.get("error") or ""))

        if action == "auto_reply_off":
            from plugins.chat_takeover import run as takeover
            result = takeover({"action": "stop"}, player=player)
            player.instagram_set_auto_reply(False)
            return result

        if action == "auto_reply_on":
            probe = player.instagram_probe()
            if not probe.get("open") or not probe.get("direct"):
                return "Open one Instagram Direct conversation in the mobile display first. Auto-reply is limited to the conversation currently on screen."
            if "/direct/t/" not in str(probe.get("url") or ""):
                return "Choose one Instagram Direct conversation first; the inbox list alone is not enough to enable auto-reply."
            if not probe.get("input_focused"):
                return "Click the message box in that Instagram conversation first, then enable auto-reply. JARVIS only types while that composer is focused."
            from plugins.chat_takeover import run as takeover
            result = takeover({
                "action": "start",
                "duration_minutes": 10,
                "instagram_guard_url": str(probe.get("url") or "").rstrip("/"),
                "query": (
                    "Reply only to new incoming messages in the Instagram Direct "
                    "conversation currently visible in the JARVIS mobile display. "
                    "Match the user's casual writing style using only the visible "
                    "conversation. Never switch chats, send links, or disclose "
                    "private information. Hold replies to requests for money, "
                    "passwords, security codes, addresses, or other sensitive "
                    "details; tell the user instead."
                ),
            }, player=player)
            if not result.startswith("Instagram auto-reply is active"):
                return result
            player.instagram_set_auto_reply(True)
            return "Auto-reply is on for the Instagram Direct conversation currently on screen, for up to 10 minutes. Keep that chat open; JARVIS will hold replies if its composer loses focus."

        return "Choose open, inbox, profile, status, inspect, send_message, close, auto_reply_on, or auto_reply_off."
    except Exception as exc:
        try:
            if action == "auto_reply_on":
                player.instagram_set_auto_reply(False)
        except Exception:
            pass
        return f"Instagram control failed: {exc}"
