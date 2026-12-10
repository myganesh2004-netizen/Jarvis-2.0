"""Synchronous approval bridge for plugins running on worker threads.

Plugins in this project perform their operation immediately after this returns
True, so the approval must be resolved before returning. The UI itself remains
asynchronous: core.confirm runs the button callback and reports its result,
while this worker waits for that result. Every failure and timeout denies.
"""
from __future__ import annotations

import threading
import uuid

from core import confirm

R1 = "reversible_write"
R2 = "destructive"
R3 = "external_send"
R4 = "system_admin"

_LABELS = {
    R1: "reversible change",
    R2: "destructive operation",
    R3: "external send",
    R4: "system or administrator change",
}
_approval_lock = threading.Lock()


def request_approval(tool_name: str, tier: str, description: str,
                     player=None, timeout: float | None = None) -> bool:
    """Ask the user on the HUD and return True only after an explicit confirm.

    `player` is accepted for compatibility with plugin helpers; confirmation
    wiring is owned by the app and bound at startup. A missing UI, cancel, or
    timeout always returns False.
    """
    risk = str(tier or "").strip().lower()
    if risk not in _LABELS:
        return False

    resolved = threading.Event()
    result = {"approved": False}

    def report(value: str) -> None:
        result["approved"] = str(value or "").strip().lower() == "approved"
        resolved.set()

    def cancel() -> None:
        resolved.set()

    title = f"Approve {risk.replace('_', ' ')}: {str(tool_name or 'plugin')[:70]}"
    detail = f"{_LABELS[risk].capitalize()}: {str(description or tool_name)[:500]}"
    request_key = f"plugin-approval-{uuid.uuid4().hex}"
    try:
        wait = float(timeout) if timeout is not None else float(confirm.TIMEOUT_SECONDS) + 1.0
        if wait <= 0 or not _approval_lock.acquire(timeout=wait):
            return False
        try:
            pending = confirm.request(
                key=request_key,
                title=title,
                detail=detail,
                run=lambda: "Approved",
                report=report,
                on_cancel=cancel,
            )
            # With no bound UI, confirm.request invokes on_cancel and returns a
            # refusal immediately. Otherwise the worker waits for the HUD button.
            if "cannot confirm" in str(pending).lower() or "could not ask" in str(pending).lower():
                return False
            if not resolved.wait(wait):
                confirm.withdraw(request_key)
                return False
            return bool(result["approved"])
        finally:
            _approval_lock.release()
    except Exception:
        return False


def resolve_approval(approval_id: str, approved: bool) -> bool:
    """Compatibility entry point for the phone companion approval callback.

    The current desktop plugin bridge uses the HUD's single pending-confirmation
    slot. Mobile approvals are not silently treated as desktop approval.
    """
    return False
