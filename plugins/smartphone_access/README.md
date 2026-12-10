# JARVIS Smartphone Access (local preview)

This package adds an independently switchable `smartphone_access` tool to the existing JARVIS plugin registry. It uses the project's existing AI tool calling and does not add another model or voice engine.

## ADB control without the phone companion

ADB is an alternate desktop-side connection; it does not require installing JARVIS Phone on Android. Install Android SDK Platform-Tools on the JARVIS computer and either add `adb` to PATH or set `ANDROID_HOME` / `ANDROID_SDK_ROOT`. On the phone, enable Developer options and USB debugging, connect by cable, unlock the phone, and accept the Android debugging authorization prompt. Then ask JARVIS to check ADB devices and connect the USB phone. ADB commands can capture or analyze the screen, tap, swipe, type, send navigation keys, and launch apps.

For wireless ADB, enable **Wireless debugging** on Android 11+, use the displayed pairing IP/port and six-digit code with the ADB Wi-Fi pair action, then use the separate connect IP/port Android displays to connect. The phone and computer must share a reachable network. Disconnecting a wireless ADB device does not revoke its pairing; revoke it in Android's Wireless debugging settings when you no longer trust the computer. Android still shows its one-time USB or Wi-Fi ADB authorization prompt. ADB is a powerful developer interface, so only authorize a computer you control.

## Current scope

- Pair an Android companion once over the local network using TLS 1.2+ and a desktop certificate fingerprint pinned by the phone.
- After authentication, JARVIS requests a limited device-status sync (model, Android version, battery, and enabled capability flags). The phone shows each connection phase and reports whether the desktop acknowledged synchronization; no notification or contact contents are included in this initial sync.
- The desktop stores the random pairing token through `core.secrets_manager`; the phone stores its profile encrypted with a non-exportable Android Keystore key. JARVIS restores its listener at startup, and the phone uses a visible connected-device foreground service to reconnect after network drops and reboot.
- Check local connection status and phone model/battery/permission status; set media volume; open Wi-Fi or Bluetooth settings; prepare a call or SMS draft.
- Wake the phone display for five seconds so Android shows its lock screen. JARVIS cannot bypass the lock; the user unlocks the phone normally.
- Read recent notifications after the user grants Notification Access, search contacts after Android's contacts permission, and browse/read selected text files. Android 11+ also offers an optional **All shared files** system setting for broader shared-storage access.
- Send a reply through a notification's inline-reply action when that app exposes one; ordinary SMS drafts still open the phone composer for confirmation.
- Paired phone commands execute directly without a JARVIS **Approve / Cancel** prompt or an approval notification. Android can still block background launches and requires its own permission, accessibility, role, and screen-capture approvals; these system controls cannot be bypassed by an app.
- When explicitly asked, JARVIS can place a call directly after resolving a contact to one unambiguous phone number. Android requests `CALL_PHONE` permission on the phone if it has not already been granted. SMS drafts still open the composer for review. If you make JARVIS the default phone app, Busy Mode answers incoming calls and speaks the saved response; supported notification replies are also sent automatically.
- Command IDs, expiration times, response correlation, a short response timeout, and a local JSONL audit trail are included.
- The phone service lists active private LAN addresses, accepts connections through the local interfaces, and rejects peers outside private IPv4 networks. It does not implement a cloud relay. Both devices must be on the same reachable LAN; guest Wi-Fi client isolation can still block pairing.
- The Android companion presents a single-page dark dashboard with an animated amber reactor core, orbital rings, sparks, and reduced-motion support. Connection state is reflected by the core and status label.
- Start screen sharing from the phone or ask JARVIS to start it; Android displays its system approval prompt for each session. Approved frames stream over the paired TLS connection to the JARVIS desktop, and the phone can stop sharing at any time.
- When you enable **JARVIS Phone Control** in Android Accessibility settings, JARVIS can send screen taps, swipes, focused-field text, Back/Home, and notification-shade actions. Phone dimensions are available from device status for pixel coordinates.
- Start a front/rear camera session by command after camera permission is granted. The camera foreground service streams frames over the paired link; JARVIS can analyze the latest frame with the configured model when asked. Android may reject starts from the background.
- Start a phone microphone session by command after microphone permission is granted. Android shows the microphone foreground notification; 2-second audio chunks are buffered, transcribed through the configured Gemini speech path, and submitted to the active JARVIS conversation. Speech is not stored by this plugin. Android may reject starts from the background.
- Busy Mode can automatically send your saved reply through available notification inline-reply actions. If JARVIS is selected as the Android default phone app, it answers incoming calls while Busy Mode is on and speaks the saved response.
- Shopping and games can use the same live screen analysis and accessibility controls in supported apps; this is general on-screen interaction rather than a separate app-specific shopping or game integration.
- Android 11+ can grant All shared files access from Settings. Android still keeps other apps' private data sandboxes inaccessible to ordinary companion apps.

## Pairing

1. Enable **Smartphone Access** in the JARVIS plugin manager.
2. Ask JARVIS to pair the phone. The desktop shows a QR code and the manual computer IP, port, session token, and certificate SHA-256 fingerprint. The QR uses the active LAN address; use a manual address if the first interface is a VPN or virtual adapter.
3. Open JARVIS Phone, tap **Scan pairing QR**, and scan the code on the desktop. The app fills the secure pairing details and connects automatically. You can still enter the values manually. Both devices must be on the same reachable Wi-Fi/LAN.
4. The companion dashboard contains only **Scan Pair Phone** and **Disconnect**. Scanning the QR pairs and connects; Disconnect ends the link but keeps the pairing. On first launch the app requests its camera, microphone, contacts, calling, and notification permissions together. Android still requires separate approval in system settings for Accessibility, notification access, all shared files, and the default phone role; screen sharing also requires a system prompt each session. The service keeps a visible notification while connected.

The token is shown only on the desktop during initial pairing and is never logged. The desktop TLS private key is generated on first use under `data/`; do not share it. Audit events are written to `data/audit.jsonl` without phone numbers, file contents, or notification text.

## Android companion build

The debug APK is available at `android/JARVIS-Phone-Companion-debug.apk`. It is signed with the standard Android debug key and is intended for local testing, not Play Store distribution. It uses Google Code Scanner through Google Play services for QR scanning, without requesting camera permission for the scan itself. To rebuild, open this `android/` directory in Android Studio or run `gradle assembleDebug`. The project uses Android SDK 35 and Java 17 bytecode.

Install the APK on the phone, allowing installation from the source used to open the file if Android asks. Then open **JARVIS Phone** and follow the pairing steps above. This APK has been built and its package/signature verified; it has not been installed or exercised on a physical Android device yet.

The companion runs a visible foreground service and attempts reconnects after startup and reboot. Android may still stop services under battery restrictions; the phone's ongoing notification shows the link status.

## Planned features for a later phase

**Access design preference:** aim for the broadest feature set Android permits when the phone owner grants the relevant runtime permissions, special access, and system roles. Do not impose extra capability limits in JARVIS itself. Required Android consent prompts, visible sensor indicators, and revocation controls remain part of the platform contract and cannot be bypassed by this app.

- **AI-written busy replies:** the current Busy Mode uses the message you set in the phone app. Personalized generated replies and scheduling are not included yet. Direct SMS sending may require the companion to become the default SMS handler.
- **Open-ended call conversation:** the current call response speaks one saved Busy Mode message. It does not transcribe the caller or carry on an AI conversation during the call.
- **Automated camera analysis:** continuous object/person detection can be added on top of the current on-demand camera-frame analysis. Face-based identity recognition is separate and is not included.
- **App-specific shopping and gaming workflows:** the current general screen analysis and controls can operate apps that expose accessible UI. Dedicated Amazon, Flipkart, Blinkit, Zepto, and game integrations have not been added.

These remaining items are planning notes only. They are not implemented in the current APK; the current scope and permissions are listed above.

Remote relay, flashlight/brightness, Smart Call Assistant, and production APK signing are also not included. Android requires the user to select JARVIS as the default phone app before it can manage and answer cellular calls. The call response has not yet been verified with a physical phone and carrier.

## Files

- `plugin.py`: JARVIS tool schema, independent settings, and plugin lifecycle behavior.
- `connection_manager.py`: local TLS server, paired-device protocol, command correlation, and audit events.
- `android/`: Kotlin Android Studio companion application.
- `manifest.json`: package metadata and supported feature list.
