# Troubleshooting Guide

Most issues with **Anker SOLIX Local BLE** come down to Bluetooth signal strength, Bluetooth client contention, or proxy routing. Work through the sections below before opening an issue.

---

## 1. Inverter Won't Connect / Frequent Dropouts

### Close the Official Anker Mobile App's Bluetooth Connection
The Anker SOLIX X1 only accepts **one active BLE client at a time**. If the official Anker mobile app is connected locally over Bluetooth, Home Assistant cannot connect (or gets kicked off). Close the Anker app completely (or disable Bluetooth on that phone temporarily) while testing.

### Check Signal Strength (RSSI)
Inspect `sensor.anker_x1_ble_ble_rssi_at_connection`:
- **-60 to -75 dBm**: Ideal; expect stable long-running sessions.
- **-75 to -85 dBm**: Marginal; occasional timeouts or disconnects.
- **Below -85 dBm**: Unreliable; move your Bluetooth proxy closer to the inverter or switch to a wired **GL.iNet GL-S10**.

### Pin Your Bluetooth Proxy
If you have multiple Bluetooth proxies (for example, an Ethernet GL-S10 plus UniFi APs, Shelly devices, or a built-in Pi adapter), Home Assistant re-selects the highest-RSSI scanner on every connection attempt — even if that proxy fails GATT handshakes.

1. Open **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Bluetooth proxy**.
2. Select your dedicated proxy (e.g., your GL-S10) instead of **Automatic**.
3. Check the logs: if you ever see `Bluetooth proxy pin was not applied; Home Assistant chose the path`, a `habluetooth` update changed internal hooks — please open an issue with your Home Assistant version.

---

## 2. Authentication Rejected / Reauthentication Prompt

If Home Assistant shows a **Reauthenticate** card or logs:
> `Anker X1 rejected the configured owner account ID; reauthentication is required`

Common causes:
- **Shared / family account**: Local BLE authentication requires the **owner** Anker account's `user_id`, not a shared guest account.
- **Typo in manual `user_id`**: Click **Reconfigure / Reauthenticate** and either sign in with the owner Anker account or re-enter the exact `user_id` (no quotes or extra characters).
- **Wrong country during sign-in**: Ensure the 2-letter ISO country code matches the region where your Anker account was registered (EU vs non-EU API endpoints differ).

---

## 3. Anker Sign-In Requests Captcha

Anker's login API occasionally triggers captcha challenges on new IPs or repeated login attempts. If you see `Anker requested captcha verification`:
- Wait a few minutes and try again, **or**
- Choose **Enter owner account ID manually** during setup if you already know your `user_id` (for example from the `anker_solix` cloud integration or Anker API tools).

---

## 4. `sensor.anker_x1_ble_battery_power` Is `unavailable`

This is intentional until you verify your inverter's battery power sign convention (which varies across firmware and hardware revisions):

1. Open `sensor.anker_x1_ble_battery_power_raw` while the battery is actively discharging (e.g., turn on a kettle) or charging.
2. Note whether **charging** shows a positive or negative number.
3. Go to **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Battery power direction** and select the matching convention.
4. `sensor.anker_x1_ble_battery_power` will immediately report **+charging / -discharging** watts.

---

## 5. Sensors Keep Showing Old Values During a Dropout

By design, telemetry sensors retain their last valid reading during brief BLE interruptions so dashboards and history graphs remain continuous without gaps:

- Check `binary_sensor.anker_x1_ble_telemetry_available`: it switches to `off` immediately on disconnect or after 20 seconds without a fresh battery sample.
- Check the `telemetry_fresh` and `value_retained` attributes on any sensor to distinguish live vs. retained values.
- Always gate **automations** and **Energy dashboard templates** on `is_state('binary_sensor.anker_x1_ble_telemetry_available', 'on')` (as done in [examples/packages/anker_local_energy.yaml](../examples/packages/anker_local_energy.yaml)).

---

## 6. Configuration Controls Are `unavailable`

Configuration entities (switches, numbers, selects, text) are intentionally marked `unavailable` until:
1. The inverter is actively connected and telemetry is fresh, **and**
2. The specific register has been read back freshly from the inverter, **and**
3. No other control write or Wi-Fi scan is currently in progress (`control_busy`).

After initial connection, diagnostic and configuration registers are polled progressively (3 per 5-second cycle) so battery telemetry always retains priority. Wait ~1–2 minutes after a fresh connect for all configuration controls to populate.

If a write fails or times out, the affected control becomes `unavailable` until the next fresh readback confirms the inverter's actual state — the integration never guesses or retries writes blindly.

---

## 7. GL.iNet GL-S10 Proxy Issues

- **Ethernet doesn't link up after flashing**: Newer GL-S10 v2.1+/v2.3+ boards use the **IP101** PHY (the default in `esphome/gl-s10-bt-proxy.yaml`). Older **v1.0** boards use the **LAN8720** PHY — uncomment the `ethernet:` override block near the top of `esphome/gl-s10-bt-proxy.yaml` and re-flash.
- **Cannot flash over external USB**: The GL-S10's external USB-C/micro-USB port is power-only. Initial flashing requires opening the case and connecting a 3.3 V USB-to-TTL serial adapter (see the [Blakadder GL-S10 guide](https://blakadder.com/gl-s10/)). After the initial flash, updates work over the browser Web UI OTA.

---

## 8. Collecting Debug Logs & Diagnostics for a Bug Report

1. **Download diagnostics** (safe to share — `user_id`, MAC addresses, Wi-Fi SSID, Modbus IP, and battery pack serials are automatically redacted):
   - Go to **Settings → Devices & services → Anker SOLIX Local BLE → ⋮ → Download diagnostics**.
2. **Enable debug logging** (one click in Home Assistant UI):
   - Go to **Settings → Devices & services → Anker SOLIX Local BLE → Enable debug logging**.
   - Reproduce the issue for 1–2 minutes, then click **Disable debug logging** to download the log file.
   - Or configure in `configuration.yaml`:
     ```yaml
     logger:
       default: info
       logs:
         custom_components.anker_solix_local: debug
         bleak_retry_connector: debug
     ```
3. Open a [Bug Report](https://github.com/imduffy15/ha-anker-solix-local-ble/issues/new?template=bug_report.yml) and attach the diagnostics JSON and debug log snippet.
