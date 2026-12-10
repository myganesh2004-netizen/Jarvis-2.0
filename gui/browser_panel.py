"""Phone-sized general web browser with a visible-page activity monitor."""
from __future__ import annotations

import re
import ipaddress
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from PyQt6.QtCore import QBuffer, QByteArray, QPoint, QIODevice, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView

from gui.style import hud_font, px_font
from gui.theme import C

_SNAPSHOT_JS = r"""(() => {
    const root = document.querySelector('main') || document.body;
    const text = (root?.innerText || '').replace(/\n{3,}/g, '\n\n').trim();
    const conversations = [...document.querySelectorAll('a[href^="/direct/t/"]')]
        .map(a => (a.innerText || '').trim()).filter(Boolean).slice(0, 40);
    const active = document.activeElement;
    const inputFocused = !!active && (
        ['INPUT', 'TEXTAREA'].includes(active.tagName) ||
        active.isContentEditable || active.getAttribute('role') === 'textbox'
    );
    return {
        url: location.href,
        title: document.title || '',
        direct: location.pathname.startsWith('/direct/'),
        input_focused: inputFocused,
        text: text.slice(0, 12000),
        conversations
    };
})()"""


def _browser_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "https://www.google.com/"
    if raw.startswith("/"):
        raise ValueError("Enter a full website address.")
    if "://" not in raw:
        candidate = urlparse("//" + raw)
        hostname = candidate.hostname or ""
        try:
            ipaddress.ip_address(hostname)
            valid_host = True
        except ValueError:
            valid_host = hostname == "localhost" or bool(
                re.fullmatch(r"(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}", hostname)
            )
        if valid_host:
            raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a valid http or https website address.")
    return raw


class BrowserPanel(QFrame):
    """A persistent, phone-shaped browser surface owned by the Qt main thread."""

    close_requested = pyqtSignal()
    snapshot_changed = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("BrowserMobilePanel")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            f"QFrame#BrowserMobilePanel {{ background: {C.BG}; "
            f"border: 1px solid {C.BORDER_B}; border-radius: 22px; }}"
        )
        self.setMinimumWidth(300)
        self.setMaximumWidth(460)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._snapshot_lock = threading.RLock()
        self._snapshot: dict = {
            "open": False, "monitoring": False, "url": "", "title": "",
            "text": "", "conversations": [], "direct": False,
            "change_count": 0, "last_change": 0.0,
        }
        self._last_signature: tuple[str, str, str] | None = None
        self._profile = QWebEngineProfile("jarvis-mobile-browser", self)
        # Keep authentication cookies in the user's home profile, never in the
        # project checkout where they could be committed with source changes.
        # Reuse the existing mobile profile so Instagram sign-in cookies stay
        # available in the shared browser surface.
        profile_dir = Path.home() / ".jarvis_profiles" / "instagram"
        profile_dir.mkdir(parents=True, exist_ok=True)
        self._profile.setPersistentStoragePath(str(profile_dir / "storage"))
        self._profile.setCachePath(str(profile_dir / "cache"))
        self._profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        engine_ua = self._profile.httpUserAgent()
        chrome = re.search(r"Chrome/[^ ]+", engine_ua)
        chrome_token = chrome.group(0) if chrome else "Chrome/120.0.0.0"
        self._profile.setHttpUserAgent(
            "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) {chrome_token} Mobile Safari/537.36"
        )
        self._profile.downloadRequested.connect(self._handle_download)

        self._view = QWebEngineView(self)
        self._page = QWebEnginePage(self._profile, self._view)
        self._view.setPage(self._page)
        settings = self._view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)

        shell = QVBoxLayout(self)
        shell.setContentsMargins(10, 10, 10, 10)
        shell.setSpacing(6)

        top = QHBoxLayout()
        brand = QLabel("◎  JARVIS BROWSER")
        brand.setFont(hud_font(9, QFont.Weight.Bold))
        brand.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")
        top.addWidget(brand)
        top.addStretch(1)
        self._status = QLabel("BROWSER READY")
        self._status.setFont(hud_font(7, QFont.Weight.Bold))
        self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        top.addWidget(self._status)
        close = QPushButton("×")
        close.setToolTip("Close browser display")
        close.setFixedSize(28, 28)
        close.setStyleSheet(
            f"QPushButton {{ color: {C.TEXT_DIM}; background: {C.PANEL}; "
            f"border: 1px solid {C.BORDER}; border-radius: 14px; font-size: 18px; }}"
            f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; }}"
        )
        close.clicked.connect(self.close_requested.emit)
        top.addWidget(close)
        shell.addLayout(top)

        controls = QHBoxLayout()
        for label, callback in (("‹", self._view.back), ("›", self._view.forward),
                                ("↻", self._view.reload)):
            button = QPushButton(label)
            button.setFixedSize(30, 28)
            button.setToolTip({"‹": "Back", "›": "Forward", "↻": "Reload"}[label])
            button.setStyleSheet(
                f"QPushButton {{ color: {C.TEXT}; background: {C.PANEL}; "
                f"border: 1px solid {C.BORDER}; border-radius: 8px; }}"
                f"QPushButton:hover {{ border-color: {C.PRI}; }}"
            )
            button.clicked.connect(callback)
            controls.addWidget(button)
        self._address = QLineEdit()
        self._address.setPlaceholderText("Enter a website address")
        self._address.setFont(px_font(11))
        self._address.setStyleSheet(
            f"QLineEdit {{ color: {C.TEXT}; background: {C.PANEL}; "
            f"border: 1px solid {C.BORDER}; border-radius: 8px; padding: 5px 8px; }}"
            f"QLineEdit:focus {{ border-color: {C.PRI}; }}"
        )
        self._address.returnPressed.connect(self._navigate_from_address)
        controls.addWidget(self._address, 1)
        shell.addLayout(controls)

        self._view.setStyleSheet("border: 0; border-radius: 14px; background: white;")
        self._view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        shell.addWidget(self._view, 1)

        self._poll = QTimer(self)
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self._read_page)
        self._page.urlChanged.connect(lambda url: self._address.setText(url.toString()))
        self._page.loadFinished.connect(lambda _ok: self._read_page())

    def open_address(self, address: str = "") -> None:
        try:
            url = _browser_url(address)
        except ValueError as exc:
            with self._snapshot_lock:
                self._snapshot["error"] = str(exc)
            self._status.setText("INVALID WEB ADDRESS")
            return
        self._view.setUrl(QUrl(url))
        self._address.setText(url)
        self.show()
        self._view.setFocus(Qt.FocusReason.OtherFocusReason)
        self._start_monitoring()

    def _navigate_from_address(self) -> None:
        try:
            self.open_address(self._address.text())
        except ValueError:
            self._status.setText("ENTER A VALID WEBSITE ADDRESS")
            self._address.setText(self._page.url().toString())

    def _handle_download(self, download) -> None:
        suggested = download.downloadFileName() or "download"
        target, _kind = QFileDialog.getSaveFileName(
            self, "Save download", str(Path.home() / "Downloads" / suggested)
        )
        if not target:
            download.cancel()
            return
        destination = Path(target)
        download.setDownloadDirectory(str(destination.parent))
        download.setDownloadFileName(destination.name)
        download.accept()

    def _start_monitoring(self) -> None:
        self._poll.start()
        self._set_open_state(True)
        QTimer.singleShot(1000, self._read_page)

    def _set_open_state(self, is_open: bool) -> None:
        with self._snapshot_lock:
            self._snapshot["open"] = bool(is_open)
            self._snapshot["monitoring"] = bool(is_open)
        self._status.setText("LIVE MONITOR" if is_open else "MONITOR PAUSED")
        self.snapshot_changed.emit(self.snapshot())

    def _read_page(self) -> None:
        if not self.isVisible() or not self._poll.isActive():
            return
        try:
            self._page.runJavaScript(_SNAPSHOT_JS, self._receive_snapshot)
        except RuntimeError:
            pass

    def _receive_snapshot(self, value) -> None:
        if not isinstance(value, dict):
            return
        text = str(value.get("text") or "")
        url = str(value.get("url") or "")
        title = str(value.get("title") or "")
        now = time.time()
        with self._snapshot_lock:
            signature = (url, title, text)
            previous = self._last_signature
            changed = previous is not None and signature != previous
            self._last_signature = signature
            state = {
                "open": self.isVisible(),
                "monitoring": self._poll.isActive() and self.isVisible(),
                "url": url,
                "title": title,
                "text": text,
                "conversations": list(value.get("conversations") or []),
                "direct": bool(value.get("direct")),
                "change_count": int(self._snapshot.get("change_count", 0)) + int(changed),
                "last_change": now if changed else float(self._snapshot.get("last_change", 0.0)),
                "changed": changed,
            }
            self._snapshot = state
        if changed:
            self._status.setText(f"LIVE · {state['change_count']} PAGE UPDATES")
        self.snapshot_changed.emit(dict(state))

    def snapshot(self) -> dict:
        with self._snapshot_lock:
            return dict(self._snapshot)

    def navigate(self, action: str) -> None:
        if action in {"back", "forward", "reload"}:
            getattr(self._view, action)()

    def command(self, action: str, params: dict, callback) -> None:
        """Run a bounded interaction against the currently visible web page."""
        if action == "capture":
            try:
                data = QByteArray()
                buffer = QBuffer(data)
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                ok = self._view.grab().toImage().save(buffer, "JPEG", 85)
                buffer.close()
                callback({"ok": bool(ok), "image": bytes(data) if ok else b"",
                          "error": "Could not capture the HUD browser page." if not ok else ""})
            except Exception as exc:
                callback({"ok": False, "image": b"", "error": str(exc)})
            return
        if action == "screenshot":
            path = str((params or {}).get("path") or (Path.home() / "Desktop" / "jarvis_screenshot.png"))
            try:
                saved = self._view.grab().toImage().save(path)
                callback({"ok": saved, "message": f"Screenshot saved to {path}." if saved
                          else "The screenshot could not be saved."})
            except Exception as exc:
                callback({"ok": False, "error": str(exc)})
            return
        payload = json.dumps(params or {}, ensure_ascii=True)
        script = r"""((action, p) => {
            const visible = e => {
                if (!e) return false;
                const r = e.getBoundingClientRect(), s = getComputedStyle(e);
                return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
            };
            const byText = (selector, text) => [...document.querySelectorAll(selector)]
                .find(e => visible(e) && (e.innerText || e.getAttribute('aria-label') || e.placeholder || e.value || '')
                    .trim().toLowerCase().includes(String(text || '').trim().toLowerCase()));
            const bySelector = selector => {
                try { const e = document.querySelector(selector); return visible(e) ? e : null; }
                catch (_) { return null; }
            };
            const fill = (e, value, clear) => {
                e.focus();
                if (e.isContentEditable) {
                    if (clear) e.innerText = '';
                    e.dispatchEvent(new InputEvent('beforeinput', {bubbles:true, inputType:'insertText', data:String(value)}));
                    e.append(document.createTextNode(String(value)));
                } else {
                    const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                    if (clear && setter) setter.call(e, '');
                    if (setter) setter.call(e, (clear ? '' : e.value) + String(value));
                }
                e.dispatchEvent(new InputEvent('input', {bubbles:true, inputType:'insertText', data:String(value)}));
                e.dispatchEvent(new Event('change', {bubbles:true}));
            };
            if (action === 'get_text') return (document.querySelector('main') || document.body).innerText.slice(0, 20000);
            if (action === 'get_url') return location.href;
            if (action === 'click' || action === 'smart_click') {
                const label = p.text || p.description || '';
                if (!p.selector && !label.trim()) return {ok:false, error:'Give me the visible control label or a CSS selector.'};
                const e = p.selector ? bySelector(p.selector) : byText('button,a,[role=button],input[type=submit]', label);
                if (!e) return {ok:false, error:'No visible matching control was found.'};
                e.click(); return {ok:true, message:'Clicked the visible control.'};
            }
            if (action === 'type' || action === 'smart_type') {
                const active = document.activeElement;
                const isEditable = e => e && (e.matches('input:not([type=hidden]),textarea,[contenteditable=true]') || e.isContentEditable);
                const described = action === 'smart_type' && p.description
                    ? byText('input:not([type=hidden]),textarea,[contenteditable=true]', p.description) : null;
                const e = (p.selector && bySelector(p.selector)) || described || (isEditable(active) && active) ||
                    [...document.querySelectorAll('input:not([type=hidden]),textarea,[contenteditable=true]')].find(visible);
                if (!e || !visible(e)) return {ok:false, error:'No visible text field is focused or matched.'};
                fill(e, p.text || '', p.clear_first !== false); return {ok:true, message:'Entered text in the visible field.'};
            }
            if (action === 'fill_form') {
                const fields = p.fields || {}; let done = 0;
                for (const [selector, value] of Object.entries(fields)) { const e = bySelector(selector); if (e) { fill(e, value, true); done++; } }
                return done ? {ok:true, message:`Filled ${done} visible field(s).`} : {ok:false, error:'No matching visible form fields were found.'};
            }
            if (action === 'scroll') {
                window.scrollBy({top:(p.direction === 'up' ? -1 : 1) * (Number(p.amount) || 500), behavior:'smooth'});
                return {ok:true, message:'Scrolled the page.'};
            }
            if (action === 'press') {
                const e = document.activeElement || document.body, key = String(p.key || 'Enter');
                e.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
                const form = e.form || e.closest('form');
                if (key === 'Enter' && form) form.requestSubmit();
                e.dispatchEvent(new KeyboardEvent('keyup',{key,bubbles:true}));
                return {ok:true, message:`Pressed ${key}.`};
            }
            if (action === 'instagram_send') {
                const current = location.origin + location.pathname.replace(/\/+$/, '');
                if (current !== p.guard_url || !location.pathname.startsWith('/direct/t/'))
                    return {ok:false, error:'The open Instagram conversation changed.'};
                const root = document.querySelector('main') || document.body;
                const visibleComposer = e => {
                    if (!e) return false;
                    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                };
                const composers = [...root.querySelectorAll('[contenteditable="true"],[role="textbox"],textarea')]
                    .filter(visibleComposer).sort((a,b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom);
                const composer = composers[0];
                if (!composer) return {ok:false, error:'No visible Instagram message composer was found.'};
                const message = String(p.text || '').trim();
                if (!message) return {ok:false, error:'The message is empty.'};
                const draft = (composer.innerText || composer.value || '').trim();
                if (draft && draft !== message)
                    return {ok:false, error:'The Instagram composer contains a different draft; it was left untouched.'};
                const beforeCount = root.innerText.split(message).length - 1;
                composer.focus();
                return {ok:true, type_text:draft ? '' : message,
                    draft_already_present:draft === message, before_count:beforeCount};
            }
            if (action === 'instagram_verify_send') {
                const current = location.origin + location.pathname.replace(/\/+$/, '');
                if (current !== p.guard_url || !location.pathname.startsWith('/direct/t/'))
                    return {ok:false, sent:false, error:'The open Instagram conversation changed.'};
                const root = document.querySelector('main') || document.body;
                const message = String(p.text || '').trim();
                const count = root.innerText.split(message).length - 1;
                const composer = [...root.querySelectorAll('[contenteditable="true"],[role="textbox"],textarea')]
                    .filter(e => { const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'; })
                    .sort((a,b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom)[0];
                const empty = !!composer && !(composer.innerText || composer.value || '').trim();
                const failure = /failed to send|couldn.t send|tap to retry|sending\.\.\./i.test(root.innerText);
                return {ok:true, sent:count > Number(p.before_count || 0) && empty && !failure,
                    count, composer_empty:empty, failure};
            }
            return {ok:false, error:`Unsupported HUD browser action: ${action}`};
        })(""" + json.dumps(action) + r""", """ + payload + r""")"""
        # QWebEngine callback bindings do not consistently expose JavaScript
        # objects as Python mappings. Serialize the Instagram send response
        # explicitly so its safety metadata (before_count/type_text) survives
        # the Qt bridge on every supported PyQt build.
        if action == "instagram_send":
            script = "JSON.stringify(" + script + ")"
        def completed(value):
            # PyQt versions differ in how QWebEnginePage exposes a JavaScript
            # object: some return a Python dict, others a QJSValue. Normalize
            # before testing `ok`, or the Instagram submission branch is
            # silently skipped and the caller sees only the unsubmitted JS
            # result.
            to_variant = getattr(value, "toVariant", None)
            if callable(to_variant):
                try:
                    value = to_variant()
                except Exception:
                    pass
            # Some PyQt builds expose the result as QJSValue but do not
            # convert it through toVariant(). In that case, toString() still
            # exposes the JSON.stringify() result from the page.
            if action == "instagram_send" and not isinstance(value, (dict, str)):
                to_string = getattr(value, "toString", None)
                if callable(to_string):
                    try:
                        value = to_string()
                    except Exception:
                        pass
            # A QJSValue wrapping JSON.stringify(...) becomes a Python string
            # only after toVariant(), so parse it after normalization.
            if action == "instagram_send" and isinstance(value, str):
                try:
                    value = json.loads(value)
                except (TypeError, ValueError):
                    value = {"ok": False,
                             "error": "Could not decode Instagram's send preparation result."}
            # Use OS-level input for the focused, URL-guarded composer. QtTest
            # events are synthetic and Chromium does not consistently treat
            # them as keyboard input from a person.
            if (action == "instagram_send" and isinstance(value, dict)
                    and value.get("ok")):
                try:
                    if not self.window().isActiveWindow():
                        callback({"ok": False, "error":
                                  "The JARVIS HUD is no longer the active window; nothing was typed."})
                        return
                    # The validated command payload is the source of truth.
                    # Do not rely on Chromium echoing this text through its
                    # JavaScript result bridge, which may omit custom fields.
                    message = str(params.get("text") or "").strip()
                    if not message:
                        callback({"ok": False, "error": "The Instagram message is empty."})
                        return
                    from core import screenact
                    if value.get("draft_already_present"):
                        typed_by = "existing_exact_draft"
                    else:
                        typed_by, typing_error = screenact._deliver_text(message)
                        if typing_error:
                            callback({"ok": False, "error":
                                      f"Could not type into Instagram's focused composer: {typing_error}"})
                            return

                    def after_typing(state):
                        if (not isinstance(state, dict) or not state.get("ready")
                                or not state.get("focused")):
                            callback({"ok": False, "error":
                                      "Instagram did not retain the text in the focused draft; nothing was submitted."})
                            return
                        if not self.window().isActiveWindow():
                            callback({"ok": False, "error":
                                      "The HUD lost focus after typing; the draft was left unsent."})
                            return
                        try:
                            # Instagram's composer sends on Enter. This uses a
                            # native key press on the verified focused draft,
                            # avoiding coordinate/DPI mismatches on its icon
                            # only Send button.
                            sent_key = screenact.press("enter", allow_self=True)
                            if not sent_key:
                                callback({"ok": False, "error":
                                          f"The draft is ready, but Enter could not be delivered: {sent_key.error}"})
                                return
                        except Exception as exc:
                            callback({"ok": False, "error":
                                      f"The draft is ready, but Enter could not be delivered: {exc}"})
                            return
                        callback({**value, "submitted": True,
                                  "input_method": typed_by,
                                  "submit_method": "native_enter"})
                        return

                    message_json = json.dumps(message, ensure_ascii=True)
                    guard_json = json.dumps(
                        str(params.get("guard_url") or "").rstrip("/"),
                        ensure_ascii=True,
                    )
                    state_js = (
                        r"""((expected, guard) => {
                            const current=location.origin+location.pathname.replace(/\/+$/,'');
                            if(current!==guard) return {ready:false,focused:false};
                            const root=document.querySelector('main')||document.body;
                            const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'};
                            const c=[...root.querySelectorAll('[contenteditable="true"],[role="textbox"],textarea')].filter(visible).sort((a,b)=>b.getBoundingClientRect().bottom-a.getBoundingClientRect().bottom)[0];
                            const value=(c?.innerText||c?.value||'').trim();
                            const focused=!!c&&(document.activeElement===c||c.contains(document.activeElement));
                            const visibleSend=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'};
                            const sendLabel=e=>[e.innerText,e.getAttribute('aria-label'),e.getAttribute('title'),
                                ...[...e.querySelectorAll('[aria-label],[title]')].flatMap(n=>[n.getAttribute('aria-label'),n.getAttribute('title')])]
                                .filter(Boolean).join(' ').toLowerCase();
                            const controls=[...document.querySelectorAll('button,[role=button]')].filter(visibleSend);
                            const send=controls.find(e=>{
                                if(!visibleSend(e)) return false;
                                const label=sendLabel(e);
                                return /(^|\b)(send|gönder|envoyer|enviar|senden|إرسال|보내기|发送|送信)(\b|$)/i.test(label);
                            });
                            const sendDisabled=!!send&&(send.disabled||send.getAttribute('aria-disabled')==='true');
                            return {ready:value===expected,focused,send_disabled:sendDisabled,
                                send_label:send?sendLabel(send):'',
                                send_candidates:controls.slice(-12).map(e=>sendLabel(e)||e.tagName.toLowerCase()),
                                composer_value:value, composer_rect:c?(()=>{const r=c.getBoundingClientRect();return [r.left,r.top,r.width,r.height]})():null};
                        })(""" + message_json + r""", """ + guard_json + r""")""")
                    # SendInput is synchronous, but Chromium dispatches the
                    # resulting native keystrokes on its own event queue. Let
                    # that queue consume them before checking the DOM draft.
                    QTimer.singleShot(
                        180,
                        lambda: self._page.runJavaScript(state_js, after_typing),
                    )
                    return
                except Exception as exc:
                    value = {"ok": False, "error": f"Could not submit from the HUD composer: {exc}"}
            callback(value)

        if action == "instagram_send":
            # Activate the embedded browser before the page focuses its DOM
            # composer so the native keyboard event reaches this HUD window.
            window = self.window()
            try:
                if window.isMinimized():
                    window.showNormal()
                window.raise_()
                window.activateWindow()
                self._view.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:
                pass
        self._page.runJavaScript(script, completed)

    def probe(self, callback) -> None:
        """Return fresh URL and focus state without exposing any widget off-thread."""
        script = r"""(() => {
            const a = document.activeElement;
            const root = document.querySelector('main') || document.body;
            const visible = e => {
                const r=e.getBoundingClientRect(),s=getComputedStyle(e);
                return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';
            };
            const composers = [...root.querySelectorAll('[contenteditable="true"],[role="textbox"],textarea')]
                .filter(visible).sort((x,y) => y.getBoundingClientRect().bottom - x.getBoundingClientRect().bottom);
            const composer = composers[0];
            return {
                url: location.origin + location.pathname.replace(/\/+$/, ''),
                direct: location.pathname.startsWith('/direct/'),
                input_focused: !!composer && (a === composer || composer.contains(a))
            };
        })()"""
        self._page.runJavaScript(script, callback)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._start_monitoring()

    def hideEvent(self, event) -> None:
        self._poll.stop()
        self._set_open_state(False)
        super().hideEvent(event)


# Kept as an alias while the Instagram plugin and auto-reply guard use their
# original names; both now operate on the shared browser panel.
InstagramPanel = BrowserPanel
