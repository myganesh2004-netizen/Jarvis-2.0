"""General-purpose phone-shaped browser display inside the JARVIS HUD."""
from __future__ import annotations

from urllib.parse import quote_plus

PLUGIN = {
    "name": "browser_display",
    "description": (
        "Open and monitor any ordinary website in JARVIS's shared phone-shaped "
        "HUD browser, search the web, inspect visible page text, report browser "
        "status, or close the display. Use this for website work that should "
        "appear in the HUD; Instagram control uses the same display."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["open", "search", "back", "forward", "reload", "status", "inspect", "close"]},
            "url": {"type": "STRING", "description": "HTTP(S) website address to open."},
            "query": {"type": "STRING", "description": "Words to search for."},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    if player is None:
        return "The HUD browser is unavailable in this session."
    try:
        if action == "close":
            player.browser_close()
            return "Closing the HUD browser and pausing its monitor."
        if action in {"back", "forward", "reload"}:
            if not player.browser_navigate(action):
                return "Open a page in the HUD browser first."
            return f"{action.capitalize()} in the HUD browser."
        if action == "open":
            address = str(params.get("url") or "").strip()
            if not address:
                return "Give me an HTTP or HTTPS website address to open."
            player.browser_open(address)
            return "Opening that website in the HUD browser. Visible-page monitoring runs while it stays open."
        if action == "search":
            query = str(params.get("query") or "").strip()
            if not query:
                return "Give me words to search for."
            player.browser_open("https://www.google.com/search?q=" + quote_plus(query))
            return "Opening those search results in the HUD browser."
        if action == "status":
            state = player.browser_snapshot()
            if not state.get("open"):
                return "The HUD browser is closed; its monitor is paused."
            return (f"The HUD browser is monitoring the visible page at "
                    f"{state.get('url') or 'the current address'}; "
                    f"{int(state.get('change_count') or 0)} page changes observed.")
        if action == "inspect":
            state = player.browser_snapshot()
            if not state.get("open"):
                return "Open a website in the HUD browser first, then ask me to inspect it."
            text = str(state.get("text") or "").strip()
            if not text:
                return "The page is still loading or has no visible text."
            return (f"Visible page ({state.get('url', '')}):\n" + text)[:3600]
        return "Choose open, search, back, forward, reload, status, inspect, or close."
    except Exception as exc:
        return f"HUD browser failed: {exc}"
