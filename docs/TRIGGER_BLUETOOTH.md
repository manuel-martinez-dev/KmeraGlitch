# Phone Trigger — Option B: Bluetooth Low Energy (BLE)

> **Status: Not chosen, kept as fallback.** Wi-Fi was chosen after its Step 1 test passed. Sister doc: [TRIGGER_WIFI.md](TRIGGER_WIFI.md)

## Context

- No suitable mechanical button was found → the **phone becomes the shutter**.
- **Scope: trigger only** (tap on phone → Pi takes a photo). Viewing photos on the phone is scrapped (far future at best) — that's what makes BLE viable: the trigger is ~1 byte.
- **No spending** — rules out a Bluetooth selfie remote.
- The GPIO button code stays in `capture.py` (harmless, still works if a button is ever wired).
- The `process.rb` auto-trigger plan (Popen after capture) is unaffected by either option.
- **No Ethernet available** → BLE avoids the problem entirely: the Pi never leaves home Wi-Fi, SSH never drops.

## How It Works

```
Phone (nRF Connect / UART terminal app / own APK)
   │  bonded + encrypted BLE write to RX characteristic
   ▼
Pi Bluetooth (BlueZ) ── GATT server thread inside capture.py
   ▼
capture_photo() (same _lock as GPIO button)
   ▼
(optional) notify on TX characteristic: "OK <filename>" | "BUSY" | "FAIL"
```

- Pi exposes a **GATT service** with a writable characteristic. Phone writes → Pi captures.
- Using the **Nordic UART Service (NUS) UUIDs** so off-the-shelf "BLE UART" apps can talk to it:
  - Service `6e400001-b5a3-f393-e0a9-e50e24dcca9e`
  - RX (phone writes) `6e400002-b5a3-f393-e0a9-e50e24dcca9e`
  - TX (Pi notifies, optional) `6e400003-b5a3-f393-e0a9-e50e24dcca9e`
- Pi 5 Wi-Fi and Bluetooth share one combo chip but run simultaneously — home Wi-Fi/SSH unaffected.

## Why Bluetooth (advantages)

- **Pi stays on home Wi-Fi always** → SSH, `git pull`, no network juggling, no Ethernet needed for setup.
- **Phone network untouched** → no "no internet, stay connected?" prompts, no Android routing quirks.
- **Same behaviour home and outdoors** — no location-dependent config.
- **Right tool for tiny commands** — same pattern as headphone buttons and the GoPro shutter.
- Low power, can stay connected.

**Downsides:** new Pi dependencies; BlueZ is fiddlier; no ready-made one-tap home-screen widget as clean as HTTP Shortcuts; own APK is much more work; security needs bonding to be done right; shorter range (~10 m typical).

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

**How the pros do it:** GoPro (Open GoPro API) uses **BLE for pairing/wake/shutter/settings** and **Wi-Fi (camera hotspot) for preview and media transfer**; shutter is also possible over Wi-Fi HTTP. Headphones use Bluetooth Classic for buttons. Takeaway: tiny commands suit Bluetooth, big data suits Wi-Fi. A GoPro-style hybrid (BLE shutter now + Wi-Fi later for files) is possible but overkill for now.

---

## Step 1 — 5-minute zero-code test (`bluetoothctl`)

Goal: prove the phone can see the Pi and write to a characteristic. No code, nothing installed, normal SSH over home Wi-Fi the whole time.

**1.1 Make sure Bluetooth isn't blocked:**

```bash
rfkill list bluetooth
systemctl status bluetooth
```

If `Soft blocked: yes` → `sudo rfkill unblock bluetooth`.

**1.2 Register a test service:**

```bash
sudo bluetoothctl
```

Inside, one at a time:

```
power on
menu gatt
register-service 12345678-1234-5678-1234-56789abcdef0
```
→ "Primary (yes/no)": **yes**

```
register-characteristic 12345678-1234-5678-1234-56789abcdef1 write
```
→ value prompt: **0**

```
register-application
back
advertise on
```

Leave the window open — writes print here.

**1.3 Phone:**

1. Install **nRF Connect for Mobile** (free, Nordic Semiconductor).
2. **Scan** → find the Pi (shows under its hostname) → **Connect**.
3. Open service `...def0` → tap the **↑ write** arrow on characteristic `...def1` → send `01`.

**1.4 Check:** `bluetoothctl` should print a line with the written value (exact wording varies by BlueZ version).

**1.5 Clean up:** `advertise off` → `quit`.

**Result decides:**
- Value appears → BLE route works, continue.
- Phone can't see Pi / write fails → capture the `bluetoothctl` output and debug before going further.

---

## Step 2 — Pick the Pi BLE library (your choice)

| | `bless` (pip) | dbus-python + GLib (apt) |
|---|---|---|
| Code size | ~40 lines | ~150 lines (BlueZ `example-gatt-server` pattern) |
| Install | pip in a venv | `sudo apt install python3-dbus python3-gi` (often preinstalled) |
| Style | asyncio | GLib main loop in a thread |
| Supply chain | Extra PyPI package (+ `dbus-next`), must pin | Debian-packaged, updated with OS |

The draft below uses **`bless`** (less code). Verify the API against the docs of the version you pin — callback signature and permission names are **unverified** here.

### 2.1 Venv (Bookworm blocks system-wide pip)

`--system-site-packages` keeps apt's `picamera2` and `gpiozero` importable:

```bash
python3 -m venv --system-site-packages /home/manuma/kmera-venv
/home/manuma/kmera-venv/bin/pip install "bless==<pinned version>"
/home/manuma/kmera-venv/bin/python -c "import picamera2, gpiozero, bless; print('ok')"
```

Pin an exact version (check PyPI for the current one; never a range).

### 2.2 Permissions

The service runs as `manuma`, which must be allowed to talk to BlueZ over D-Bus:

```bash
groups manuma   # look for "bluetooth"
sudo usermod -aG bluetooth manuma   # if missing, then re-login/reboot
```

*(Unverified: exact BlueZ D-Bus policy on Pi OS — if the server fails with an access-denied D-Bus error, this is the cause.)*

---

## Step 3 — `capture.py` BLE trigger (tutorial — user types it)

Picamera2 owns the camera, so the trigger must live **inside `capture.py`** as a thread calling the existing `capture_photo()` through the same `_lock`. No separate process.

### 3.1 Refactor `capture_photo()` to return a result (needed by both options)

```python
    def capture_photo():
        if not _lock.acquire(blocking=False):
            print("Capture in progress, ignoring trigger.")
            return "busy"
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filename = f"photo_{timestamp}.png"
            filepath = os.path.join(config.SAVE_PATH, filename)
            camera.capture_file(filepath)
            print(f"Captured: {filepath}")
            return filename
        except Exception as e:
            print(f"Capture failed: {e}")
            return None
        finally:
            _lock.release()
```

GPIO `when_pressed` ignores the return value — button keeps working.

### 3.2 Config (`config.py`)

```python
# BLE trigger (Nordic UART Service UUIDs)
BLE_NAME = "KmeraGlitch"
BLE_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
BLE_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
```

### 3.3 BLE server (module level, above `main()`) — draft

```python
import asyncio
from bless import BlessServer, GATTCharacteristicProperties, GATTAttributePermissions


def start_ble_trigger(capture):
    def on_write(characteristic, value, **kwargs):
        if str(characteristic.uuid).lower() != config.BLE_RX_UUID:
            return
        print("BLE trigger received")
        # don't block the BLE loop while the camera works
        threading.Thread(target=capture, daemon=True).start()

    async def run():
        server = BlessServer(name=config.BLE_NAME, loop=asyncio.get_running_loop())
        server.write_request_func = on_write
        await server.add_new_service(config.BLE_SERVICE_UUID)
        await server.add_new_characteristic(
            config.BLE_SERVICE_UUID,
            config.BLE_RX_UUID,
            GATTCharacteristicProperties.write,
            None,
            GATTAttributePermissions.write_encryption_required,  # bonded phones only
        )
        await server.start()
        print(f"BLE trigger advertising as {config.BLE_NAME}")
        await asyncio.Event().wait()  # run forever

    threading.Thread(target=lambda: asyncio.run(run()), daemon=True).start()
```

Notes:
- Any write to RX triggers a capture; the value is ignored (UART apps often append `\r\n`).
- `write_encryption_required` → BlueZ rejects writes from un-bonded devices. Pairing control is in Step 4.
- Busy/fail results are printed by `capture_photo()`; sending them back to the phone is Step 6.

### 3.4 Start it inside `main()` (after `capture_photo` is defined)

```python
    start_ble_trigger(capture_photo)
```

If BLE fails to start, the thread dies with a traceback in the journal; camera + GPIO keep working.

### 3.5 Service unit (`scripts/kmeraglitch.service`)

```ini
[Unit]
After=multi-user.target bluetooth.target
Wants=bluetooth.target

[Service]
ExecStart=/home/manuma/kmera-venv/bin/python /home/manuma/KmeraGlitch/scripts/capture.py
```

(Only the changed lines shown — keep the rest.) Then:

```bash
sudo cp scripts/kmeraglitch.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart kmeraglitch
journalctl -u kmeraglitch -f
```

No secrets involved → the unit file can stay public.

---

## Step 4 — Pairing / bonding (security)

Without this, anyone within range could fire the shutter.

**4.1 Bond the phone once:**

```bash
sudo bluetoothctl
```

```
agent DisplayYesNo
default-agent
pairable on
discoverable on
```

On the phone: pair with **KmeraGlitch** (Android Bluetooth settings or nRF Connect → Bond). Confirm the **same 6-digit code** on both sides (`yes` in bluetoothctl). `DisplayYesNo` gives numeric comparison → protects against man-in-the-middle at pairing time.

```
devices Paired
trust <PHONE_MAC>
pairable off
discoverable off
quit
```

**4.2 Keep pairing closed:** `pairable off` must persist. Check `/etc/bluetooth/main.conf` for `AlwaysPairable` (should be false / unset) and `PairableTimeout`. *(Unverified: BlueZ default pairable behaviour on Pi OS — the test in 4.3 is what proves it.)*

**4.3 Security test (must pass):**

- Bonded phone writes RX → capture happens.
- A **second, un-bonded phone** with nRF Connect connects and writes RX → **must be rejected** (insufficient encryption / authentication error), no capture.
- Second phone tries to pair → must fail while `pairable off`.

**4.4 Logging:** captures are logged by `capture_photo()`. Rejected writes are refused by BlueZ before reaching Python — check `journalctl -u bluetooth` if you need to see them. Never log pairing keys.

---

## Step 5 — Phone side

**5.1 Prototype: nRF Connect** — Connect → service → RX → write. Works, but several taps per photo. nRF Connect also has recorded **macros** that can replay a write (still inside the app, not a widget).

**5.2 Closer to one tap: a BLE UART terminal app** — e.g. **Serial Bluetooth Terminal** (Kai Morich) has configurable **macro buttons**. Because the Pi uses NUS UUIDs, it should appear as a standard BLE UART device: connect once → tap macro `M1` (sends `1`) per photo. *(Unverified: app's handling of this exact setup — test it.)*

**5.3 Own APK (optional, bigger job)** — only if 5.1/5.2 aren't good enough:
- Kotlin, target API 36.
- Permissions: `BLUETOOTH_SCAN` (with `neverForLocation`) + `BLUETOOTH_CONNECT`.
- Flow: scan filtered by service UUID → `connectGatt` → discover services → write RX → handle disconnect/reconnect.
- Option: Companion Device Manager for one-time association (simpler permissions, system pairing UI).
- Home-screen widget or quick-settings tile for true one-tap.

---

## Step 6 — (Optional) Feedback to the phone

Add the NUS **TX** characteristic (`6e400003-...`, notify) and send:
- `OK <filename>` on success
- `BUSY` when `_lock` is held
- `FAIL` on error

Requires `on_write` to wait for the `capture_photo()` result in its worker thread and then call the server's update/notify method (check bless docs for the pinned version). UART terminal apps display notifications as received text → feedback similar to Wi-Fi's toast.

---

## Security Checklist

- [ ] RX characteristic requires encryption (`write_encryption_required`)
- [ ] Phone bonded with numeric comparison (`DisplayYesNo`), then trusted
- [ ] `pairable off` + `discoverable off` after bonding; persists across reboot
- [ ] Un-bonded second phone rejected (Step 4.3)
- [ ] `bless` version pinned exactly; installed in venv, not system-wide
- [ ] `_lock` rate-limits captures; BLE loop never blocked by the camera
- [ ] Captures logged; no keys logged
- [ ] Lost phone → `bluetoothctl remove <PHONE_MAC>`

## Order of Work

1. Step 1 zero-code test (5 min)
2. Step 2 choose library + venv + permissions
3. Step 3 `capture.py` tutorial + service unit
4. Step 4 bonding + security test
5. Step 5 phone app (nRF Connect → UART terminal macro → optional APK)
6. (Optional) Step 6 feedback
