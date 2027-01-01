# Phone Trigger — Option A: Wi-Fi (Pi Hotspot + HTTP)

> **Status: CHOSEN.** Step 1 test passed on home Wi-Fi and on the Pi hotspot. Bluetooth kept as fallback: [TRIGGER_BLUETOOTH.md](TRIGGER_BLUETOOTH.md)

## Context

- No suitable mechanical button was found → the **phone becomes the shutter**.
- **Scope: trigger only** (tap on phone → Pi takes a photo). Viewing photos on the phone is scrapped (far future at best).
- **No spending** — rules out a Bluetooth selfie remote.
- The GPIO button code stays in `capture.py` (harmless, still works if a button is ever wired).
- The `process.rb` auto-trigger plan (Popen after capture) is unaffected by either option.
- **No Ethernet available** → any step that drops Wi-Fi SSH must revert itself (see Step 1), or be run at the Pi's own keyboard + monitor (local console, unaffected by Wi-Fi changes).

## How It Works

```
Phone (HTTP Shortcuts widget)
   │  POST /capture  + token header
   ▼
Pi Wi-Fi  ── at home: home router LAN  |  outdoors: Pi's own hotspot (10.42.0.1)
   ▼
capture.py ── HTTP thread ── capture_photo() (same _lock as GPIO button)
   ▼
200 + filename  |  409 busy  |  401 bad token  |  500 failed
```

- **Pi 5 Bookworm uses NetworkManager**, which has a native hotspot mode. No hostapd/dnsmasq.
- In hotspot ("shared") mode the Pi is always **10.42.0.1** (NM default).
- Pi hotspot chosen over *phone* hotspot: with the phone as hotspot, the Pi's IP is unpredictable and `.local` names don't resolve reliably on mobile.
- Final setup: **home Wi-Fi has higher autoconnect priority**, hotspot is the fallback outdoors → SSH and `git pull` keep working at home.

## Why Wi-Fi (advantages)

- **Zero new Pi dependencies** — stdlib `ThreadingHTTPServer`.
- **Zero phone code** — HTTP Shortcuts gives a one-tap home-screen widget.
- **Easy to debug** — `curl` / browser, standard status codes.
- **Simple security** — WPA2 on the hotspot + a token header.
- **Real feedback** — Pi answers `200 + filename` or `409 busy`; HTTP Shortcuts can show the response as a toast.
- **Range** — Wi-Fi generally reaches further than BLE (~10 m).
- **At home no hotspot needed** — phone and Pi on the same home Wi-Fi; ideally give the Pi a DHCP reservation on the router (not possible on this router, see 2.6).
- **Extensible** — status page, photo viewing, settings = more HTTP routes.

**Downsides:** the one-time setup/test is annoying (drops SSH without Ethernet). Outdoors the phone joins a no-internet network (“stay connected?” prompt; Android routing quirks — see Step 2).

## Wi-Fi vs Bluetooth (shared comparison)

| | Wi-Fi hotspot + HTTP | Bluetooth (BLE) |
|---|---|---|
| Pi code | Stdlib only, no new deps | New deps (`bless` or dbus-python), BlueZ setup |
| Phone (no code) | HTTP Shortcuts: 1-tap widget | nRF Connect (several taps) / Serial Bluetooth Terminal macro (unverified) |
| Own APK | ~50–100 lines Kotlin | Much more: scan, connect, GATT, permissions, reconnects |
| Security | WPA2 + token | Needs bonding + encrypted write, else anyone nearby can trigger |
| Pi network | Leaves home Wi-Fi outdoors (hotspot) | Stays on home Wi-Fi always |
| Phone network | Joins no-internet Wi-Fi outdoors | Untouched |
| Feedback | HTTP status → toast | Possible via notify characteristic, extra work |
| Future file transfer | Easy | Impractical |

**How the pros do it:** GoPro (Open GoPro API) uses **BLE for pairing/wake/shutter/settings** and **Wi-Fi (camera hotspot) for preview and media transfer**; shutter is also possible over Wi-Fi HTTP. Headphones use Bluetooth Classic for buttons. Takeaway: tiny commands suit Bluetooth, big data suits Wi-Fi. A GoPro-style hybrid (BLE shutter + Wi-Fi later for files) is possible but overkill for now.

---

## Step 1 — 10-minute connectivity test (no Ethernet, self-reverting)

Goal: prove the phone can reach the Pi's hotspot over HTTP. Nothing is installed; no project files change.

**1.1 Find your home Wi-Fi connection name** (normal SSH):

```bash
nmcli -t -f NAME,TYPE connection show
```

Note the name on the `802-11-wireless` line → `HOME_CONN_NAME` below.

**1.2 Empty folder to serve** (so nothing personal is exposed):

```bash
mkdir -p ~/aptest
```

**1.3 Cache sudo** (a backgrounded `sudo` asking for a password would hang silently):

```bash
sudo -v
```

**1.4 Start the timed test** — replace `YOUR_PASS` (8+ chars) and `HOME_CONN_NAME`:

```bash
sudo setsid nohup bash -c '
nmcli device wifi hotspot ifname wlan0 ssid KmeraGlitch password "YOUR_PASS"
sleep 3
timeout 600 runuser -u '"$USER"' -- python3 -m http.server 8000 --bind 10.42.0.1 --directory '"$HOME"'/aptest
nmcli connection down Hotspot
nmcli connection up "HOME_CONN_NAME"
' > ~/aptest.log 2>&1 &
```

- `setsid nohup` → survives SSH dying (it will, within seconds).
- `--bind 10.42.0.1` → only listens on the hotspot.
- `runuser` → web server not running as root.
- `timeout 600` → after 10 min: hotspot off, home Wi-Fi back on.

**1.5 Phone, within the 10 minutes:**

1. Join `KmeraGlitch`. On the “no internet” warning choose **stay connected**. Keep mobile data **ON**.
2. Chrome → `http://10.42.0.1:8000` (should show an empty directory listing).
3. Install **HTTP Shortcuts** (open source; F-Droid/Play, package `ch.rmy.android.http_shortcuts`) → new shortcut → GET `http://10.42.0.1:8000` → run it.

**1.6 After 10 min:** SSH back in over home Wi-Fi.

```bash
cat ~/aptest.log
sudo nmcli connection delete Hotspot   # remove throwaway profile so it can't autoconnect
```

**Result decides:**
- Chrome **and** HTTP Shortcuts work → HTTP Shortcuts is the shutter.
- Chrome works, HTTP Shortcuts fails (or both fail) → Android is sending traffic over mobile data instead of the no-internet Wi-Fi → own APK with `bindProcessToNetwork` needed (Step 6), or try with mobile data off. *(Android routing behaviour is unverified on this phone — that's what the test is for.)*

### Recovery if the Pi doesn't come back

The laptop/phone is only a safety net — not part of the test.

- While the Pi is stuck in hotspot mode, nothing on home Wi-Fi can reach it.
- Join `KmeraGlitch` from the laptop, or from the phone with an SSH app (e.g. Termux) → `ssh <user>@10.42.0.1` → `sudo nmcli connection up "HOME_CONN_NAME"`.
- Last resort: power-cycle. *(Unverified whether the `Hotspot` profile auto-starts on boot — taking it down manually is the sure fix.)*

### Step 1 result: PASSED

Run by hand at the Pi's keyboard + monitor instead of the timed script, in two parts:

- **Part A, home Wi-Fi** (no network change): `python3 -m http.server 8000 --directory ~/aptest` on the Pi. Phone on home Wi-Fi → Chrome and an HTTP Shortcuts GET to the Pi's home IP both returned 200.
- **Part B, hotspot:** `sudo nmcli device wifi hotspot ifname wlan0 ssid KmeraGlitch band bg password "..."` → `ip -4 addr show wlan0` showed `inet 10.42.0.1/24` → server started. Phone joined `KmeraGlitch` with **mobile data ON** → Chrome and HTTP Shortcuts to `http://10.42.0.1:8000/` both returned 200 (phone got 10.42.0.180).
- **Outcome:** HTTP Shortcuts is the shutter. No own APK needed.

Notes:
- The phone kept dropping the no-internet network at first, despite choosing "stay connected". It settled by itself with no setting changed. Watch for it outdoors; if it keeps happening, Step 6 (`bindProcessToNetwork`) is the fix.
- The server log showed `ConnectionResetError ... reset by peer` tracebacks: Chrome closing idle connections, harmless. The Step 3 handler should log one line for these instead of a traceback.
- Known issue in the 1.4 timed script (not used): `sleep 3` can race the hotspot address. If `10.42.0.1` isn't up yet, the server fails and the script reverts at once, which looks like a phone failure. Use a wait loop on `ip -4 addr show wlan0` if the script is ever reused.

---

## Step 2 — Permanent network config (home priority, hotspot fallback)

> **DONE**, at the Pi's keyboard + monitor. This section records what was actually done; it differs from the original plan (hand-built `nmcli connection add` profile, raised home priority).

**2.0 Check profiles:**

```bash
nmcli connection show
```

- No leftover `Hotspot` profile from Step 1.
- On this Pi the home Wi-Fi profile is named `netplan-wlan0-<home SSID>` (`HOME_CONN_NAME` below). Raspberry Pi Imager created it through netplan, so it is **not modified** here: nmcli changes to netplan-generated profiles may not survive a reboot.

**2.1 Create the permanent hotspot profile** (the command that worked in Step 1, plus a profile name). The leading space keeps the password out of shell history; run `clear` afterwards so it isn't visible on screen (or in photos of it):

```bash
 sudo nmcli device wifi hotspot ifname wlan0 con-name KmeraGlitch ssid KmeraGlitch band bg password "YOUR_PASS"
```

- `con-name` = the profile's label on the Pi; `ssid` = the network name the phone sees. Both are `KmeraGlitch`.
- Without `con-name`, nmcli names the profile `Hotspot`. Rename: `sudo nmcli connection modify Hotspot connection.id KmeraGlitch`.
- Activates the hotspot immediately (home Wi-Fi drops).
- Reusing the Step 1 command keeps the exact settings already proven with the phone.
- The PSK is stored by NM in `/etc/NetworkManager/system-connections/` (root-only), never in the repo.

**2.2 Make it the fallback, then go back home:**

```bash
sudo nmcli connection modify KmeraGlitch connection.autoconnect yes connection.autoconnect-priority -10
```

```bash
sudo nmcli connection up "HOME_CONN_NAME"
```

- Higher priority wins. Home keeps the default `0`, the hotspot gets `-10`. Lowering the hotspot instead of raising home avoids touching the netplan profile.

**2.3 Verify settings** (doesn't print the password):

```bash
nmcli connection show KmeraGlitch | grep -E "autoconnect|mode|band|key-mgmt|proto|pairwise"
```

Result: autoconnect `yes`, priority `-10`, mode `ap`, band `bg`, key-mgmt `wpa-psk`, proto `rsn`, pairwise `ccmp` → WPA2-AES.

**2.4 Reboot test at home (3 times):**

```bash
nmcli -t -f DEVICE,STATE,CONNECTION device
```

Result: `wlan0:connected:HOME_CONN_NAME` all 3 times. Home Wi-Fi wins at boot; the hotspot did not grab wlan0 before the home network was found.

If the hotspot ever wins at boot: `sudo nmcli connection up "HOME_CONN_NAME"`, then set the hotspot to `autoconnect no` and start it from a small oneshot systemd unit that waits ~45 s and only brings it up if wlan0 isn't connected.

**2.5 Fallback test** (simulates walking out of range, no router change):

```bash
sudo nmcli connection down "HOME_CONN_NAME"
```

Result: after ~15 s `wlan0:connected:KmeraGlitch`, and the phone joined. Back home with `sudo nmcli connection up "HOME_CONN_NAME"`.

- Not tested: a real cold boot away from home. Expected to behave the same (home network not visible → the hotspot is the only candidate).
- *(Unverified: whether NM switches back to home Wi-Fi on its own while the hotspot is running. Assume not — reboot, or `connection up` at the keyboard.)*

**2.6 Router DHCP reservation: SKIPPED.** The router answers ping at the gateway address, but its web admin doesn't respond on http, https or 8080 from the LAN (likely ISP-managed). Routers normally keep giving the same device the same address. If the Pi's home IP ever changes: `hostname -I` on the Pi, then update the shortcut URL.

---

## Step 3 — `capture.py` HTTP trigger (tutorial — user types it)

Picamera2 owns the camera, so the trigger must live **inside `capture.py`** as a thread calling the existing `capture_photo()` through the same `_lock`. No separate process, no `rpicam-still`.

> **DONE** (commit `4733488`). The code lives in `scripts/capture.py` and `scripts/config.py`; this section keeps the design and the test results, not a copy of the code.

### 3.1 What changed in `capture.py`

- `capture_photo()` returns a result: the filename, `"busy"` (lock held) or `None` (capture failed). GPIO `when_pressed` ignores the return value, so the button keeps working.
- `TriggerHandler` (module level):
  - `POST /capture` (trailing slash accepted) with header `X-Kmera-Token` → `200` + filename, `409` busy, `500` capture failed (generic body, details only in the journal).
  - Wrong or missing token → `401` after a 1 s delay. Auth failures log the client IP only; the token is never printed.
  - `GET` → `405`; any other path → `404`.
  - Token and header are normalised with `.strip().lower()` before `hmac.compare_digest`: the hex token is typed by hand on a phone keyboard (auto-capitals, trailing spaces).
  - `server_version = "KmeraGlitch"` hides the Python version in the `Server` header; `log_message` is silenced (own logging only); `timeout = 10` drops stalled clients.
- `TriggerServer(ThreadingHTTPServer)` overrides `handle_error`: one log line instead of a traceback (e.g. the `ConnectionResetError` seen in Step 1 when the phone drops a connection).
- `main()`:
  - No `KMERA_TOKEN` → no HTTP server at all (fail closed).
  - Port can't be opened (`OSError`) → logs it and keeps running for the button.
  - Shutdown: `server.shutdown()` + `server_close()` before `camera.stop()`.

### 3.2 Config (`config.py`)

```python
# HTTP trigger
HTTP_HOST = "0.0.0.0"  # all interfaces: home Wi-Fi + hotspot
HTTP_PORT = 8000
```

**Bind address decision:** the original plan said bind to `10.42.0.1` only. Changed to `0.0.0.0` because:
- At home the Pi has a LAN IP, not 10.42.0.1 → phone couldn't reach it.
- 10.42.0.1 doesn't exist at service start when the hotspot is down → bind would fail and crash the service.

Trade-off: the endpoint is reachable from any device on home Wi-Fi; the token protects it. The token travels **in cleartext** (plain HTTP) — a device on the same network could sniff it. Acceptable for a shutter on WPA2 networks you control; worst case someone takes a photo. Rotate the token if in doubt.

### 3.3 Verified

- **Laptop, no hardware** (stub camera and button, throwaway test script): 19 checks passed. Correct token → 200 + file written; trailing slash; capitals and spaces in the token; wrong, missing or empty token → 401 with 1 s delay; GET → 405; wrong path → 404; two quick triggers → 200 + 409; camera error → 500; dropped connection → one log line; `Server` header hides Python; no token → nothing listening; port taken → keeps running; clean shutdown releases the port and closes the camera.
- **Pi** (after restart the journal shows `HTTP trigger listening on port 8000`): correct token → `200` + filename in **0.9 s**; wrong token → `401`; journal shows `Captured: /photos/raw/...` and `Trigger auth failed from 127.0.0.1`.
- **Phone:** HTTP Shortcuts POST → toast with the filename; photo present in `/photos/raw`.

---

## Step 4 — Token via systemd (never in the repo)

> **DONE.** Do this **before** deploying the Step 3 code: without a token the new code starts with the HTTP trigger disabled, which looks broken.

`scripts/kmeraglitch.service` is public → the token must **not** go there. Use a root-only env file + a systemd drop-in. One command per line (no editor, no line continuations):

```bash
sudo mkdir -p /etc/kmeraglitch
```

```bash
sudo install -m 600 /dev/null /etc/kmeraglitch/trigger.env
```

```bash
python3 -c "import secrets; print('KMERA_TOKEN=' + secrets.token_hex(16))" | sudo tee /etc/kmeraglitch/trigger.env > /dev/null
```

```bash
sudo mkdir -p /etc/systemd/system/kmeraglitch.service.d
```

```bash
printf '[Service]\nEnvironmentFile=/etc/kmeraglitch/trigger.env\n' | sudo tee /etc/systemd/system/kmeraglitch.service.d/token.conf
```

```bash
sudo systemctl daemon-reload
```

- `token_hex(16)`: 32 characters of 0–9 / a–f = 128 bits, with no look-alike characters to mistype on the phone.
- `install -m 600` creates the empty file root-only first, so the token is never world-readable, even briefly.
- The `python3 ... | sudo tee` line must print nothing. If it prints the token, the pipe was left off: run `clear` and run the line again (it generates a new token).
- Not `sudo systemctl edit`: recent systemd opens a template there, and anything typed below the marker line is discarded.
- systemd reads the env file as root before dropping to `User=manuma`, so `600 root` is fine.

**Check** (neither command shows the token):

```bash
ls -l /etc/kmeraglitch/trigger.env
```

```bash
systemctl cat kmeraglitch --no-pager
```

Expect `-rw------- 1 root root`, and `EnvironmentFile=/etc/kmeraglitch/trigger.env` in a second section at the bottom.

**Gotcha found:** the unit installed on the Pi had been hand-typed with `Enviroment=` and `PYTHONUMBUFFERED`. systemd silently ignores unknown keys, so the unbuffered-output fix from July never applied. Fixed with `sudo sed` on `/etc/systemd/system/kmeraglitch.service`. When reinstalling the unit, copy `scripts/kmeraglitch.service` from the repo instead of retyping it.

**Deploy and test** (after the Step 3 code is committed, pushed and pulled on the Pi):

```bash
sudo systemctl restart kmeraglitch
```

```bash
journalctl -u kmeraglitch -n 5 --no-pager
```

Expect `HTTP trigger listening on port 8000` before `KmeraGlitch ready`. If neither that nor `KMERA_TOKEN not set` appears, the Pi is still running the old code (commit not pushed, or `git pull` got nothing).

```bash
curl -i -X POST -H "X-Kmera-Token: $(sudo sed -n 's/^KMERA_TOKEN=//p' /etc/kmeraglitch/trigger.env)" http://127.0.0.1:8000/capture
```

Expect `200` + filename. Also: wrong token → `401`; GET → `405`. Don't run `capture.py` by hand while the service is running: the service holds the camera and port 8000.

**Copy the token to the phone:** `sudo cat /etc/kmeraglitch/trigger.env`, type the 32 characters after `KMERA_TOKEN=`, then `clear`. Never photograph or paste it anywhere.

---

## Step 5 — Phone: HTTP Shortcuts widget

> **DONE.** Home and Field both tested: photos taken over home Wi-Fi and over the Pi hotspot (no service restart needed after the network switch).

**Two shortcuts** (simplest; Android may not resolve `.local` names reliably):

| Shortcut | URL |
|---|---|
| KmeraGlitch Home | `http://<pi-home-ip>:8000/capture` (no reservation: if it stops working, check `hostname -I`) |
| KmeraGlitch Field | `http://10.42.0.1:8000/capture` |

For each (French UI labels in brackets, from the app's own translation files):
- **+** → regular HTTP shortcut → create from scratch (*Créer un nouveau raccourci* → *Créer à partir de zéro*)
- Name (*Nom du raccourci*)
- Basic Request Settings (*Paramètres de la requête basique*): Method (*Méthodes de requête*) **POST**, URL as above
- Request Headers (*Requête: Headers*) → Add Header (*Ajouter Header*): Header (*En-tête*) `X-Kmera-Token`, Value (*Valeur*) = the token
- Request Body (*Requête: Body*): leave empty
- Response Handling (*Traitement de la réponse*) → Display Type (*Type d'affichage*): Toast Popup (*Bulle de notification*) → shows filename / busy / unauthorized
- Save: checkmark
- Home screen: long-press → Place on Home Screen (*Placer sur l'écran d'accueil*)
- Field = long-press Home → Duplicate (*Dupliquer*) → Edit (*Éditer*) the copy → rename, change the URL

Outdoors: join `KmeraGlitch` Wi-Fi first, then tap Field.

The Step 1 test shortcut (GET) now gets `405`: harmless, and doubles as an "is the Pi there?" check.

### Troubleshooting: phone can't join the hotspot

Android only says "Impossible de se connecter au réseau Wi-Fi" (can't connect), which doesn't tell you the cause. Watch the Pi live while the phone tries:

```bash
journalctl -f --no-pager | grep --line-buffered -iE "AP-STA|DHCP"
```

- `AP-STA-CONNECTED`, then `DHCPACK` → the phone joined and got an address.
- `AP-STA-POSSIBLE-PSK-MISMATCH` → the password the phone sends doesn't match the Pi's. Fix: set it again on the Pi (leading space, then `clear`), restart the hotspot, and forget + rejoin on the phone:

  ```bash
   sudo nmcli connection modify KmeraGlitch wifi-sec.psk "YOUR_PASS"
  ```

  ```bash
  sudo nmcli connection up KmeraGlitch
  ```

- Nothing at all → the phone isn't reaching the Pi. Check `nmcli -t -f DEVICE,STATE,CONNECTION device` shows `wlan0:connected:KmeraGlitch`. If the phone tried before the hotspot was up, Android may block the network for a few minutes: turn phone Wi-Fi off and on, then try again.

Stop the watch with Ctrl+C. Back to home Wi-Fi: `sudo nmcli connection up "HOME_CONN_NAME"`.

---

## Step 6 — (Optional) Own APK

HTTP Shortcuts passed the Step 1 test, so this is only needed if the phone keeps dropping the hotspot outdoors, or you want a custom app.

- Kotlin, ~50–100 lines, **target API 36**.
- `ConnectivityManager.bindProcessToNetwork(wifiNetwork)` — Android won't route app traffic to a no-internet Wi-Fi by default when mobile data is available.
- `network_security_config.xml` with a **cleartext exception for `10.42.0.1` only** (and the home reservation IP if used) — never global cleartext.
- Token stored in app private storage / EncryptedSharedPreferences, never hardcoded in a committed file.
- Android 17: `ACCESS_LOCAL_NETWORK` ("Nearby devices") permission is enforced only for apps **targeting API 37**; opt-in on Android 16.

---

## Security Checklist

- [x] Hotspot is WPA2-AES (`rsn` + `ccmp`), strong 8+ char password (verified, see 2.3)
- [x] Token generated with `secrets`, stored in `/etc/kmeraglitch/trigger.env` (600), not in repo (verified on the Pi)
- [x] `hmac.compare_digest` for token check; 1 s delay on failure (tested, see 3.3)
- [x] No token → HTTP server disabled (fail closed) (tested, see 3.3)
- [x] Only `POST /capture` does anything; everything else 404/405 (tested, see 3.3)
- [x] Generic error bodies; details only in journal (tested, see 3.3)
- [x] Captures and auth failures logged; token never logged (verified in the Pi journal)
- [x] Handler timeout set (no hung threads) (`timeout = 10` is set; a stalled client was not tested)
- [x] Accepted risk documented: plain HTTP on home LAN (see 3.2)

## Order of Work

1. Step 1 test (10 min) → decides HTTP Shortcuts vs APK. **DONE: passed, HTTP Shortcuts chosen.**
2. Step 2 permanent network config + DHCP reservation. **DONE: home-first / hotspot fallback verified; reservation skipped (router admin locked).**
3. Step 3 `capture.py` tutorial + Step 4 token. **DONE: commit `4733488`, tested on laptop, Pi and phone.**
4. Step 5 widgets. **DONE: Home and Field both tested.**
5. (Optional) Step 6 APK
