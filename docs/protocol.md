# Anker SOLIX X1 Local BLE Protocol & Architecture Notes

Technical notes for the `anker_solix_local` integration and its vendored `ble` library (`custom_components/anker_solix_local/ble/`), validated against an Anker SOLIX X1 (A5102 PCS + battery packs).

## Wire Format & Encryption

The X1 communicates over a custom GATT service:

- **Advertisement UUID**: `0000ff09-0000-1000-8000-00805f9b34fb`
- **GATT Service UUID**: `8c850001-0302-41c5-b46e-cf057c562025`
- **Write Characteristic**: `8c850002-0302-41c5-b46e-cf057c562025` (write without response)
- **Notify Characteristic**: `8c850003-0302-41c5-b46e-cf057c562025`

Frames use the `FF 09` envelope:

```text
FF 09 | total_length:u16LE | 03 00 | function | opcode[2] | payload | xor_checksum
```

- `xor_checksum` is the XOR of all preceding bytes in the frame.
- Bit `0x40` of the first opcode byte indicates an AES-GCM encrypted payload (128-bit tag, fixed AAD).
- Bit `0x08` of the first opcode byte marks a response frame (for example, request `0x0101` → response `0x0901`, encrypted `0x4901`).
- BLE notifications may fragment a single frame or coalesce multiple frames; `Framer` in `ble/protocol.py` reassembles and verifies frame lengths and checksums.

### Secure Session Handshake

Session commands use function `0x01` and negotiate an ephemeral P-256 ECDH session key:

1. Start (`0x0001`) / Basic info (`0x0029`) with identity TLVs (`A1` Unix timestamp LE, `A2` owner account user ID UTF-8).
2. Negotiate (`0x0003`) and set capability (`0x0005`).
3. ECDH public-key exchange (`0x0021`) and `getAESKey` (`0x0022`). Shared-secret bytes `0..15` become the AES-GCM key and bytes `16..27` become the 12-byte IV.
4. Owner account authentication uses the Anker account `user_id` (not email, cloud password, or device serial).

## Telemetry & Polling

One persistent authenticated BLE connection is maintained by `X1Coordinator`:

- **Core loop (~5 seconds)**: Reads battery SOC, signed battery power, solar power, grid power, load power, daily/total solar energy, and 11 uint32 power-flow measurements (`solar→load/battery/grid`, `battery→load/grid`, `grid→battery/load`, combined Anker EV charger power, and `solar/grid/battery→EV`).
- **Device-card electrical query** (family `0x12`, request `0x0132`, payload `a10121`, response `0x0932` starting `a10131`):
  - Type-4 A5102 PCS records contain a 16-byte serial followed by signed little-endian `int16` voltage/current pairs at offsets 16/18 (AC), 20/22 (MPPT1), and 24/26 (MPPT2), scaled by `/10` (V) and `/100` (A).
  - Type-6 battery pack records contain a 16-byte serial plus voltage/current at offsets 16/18 with the same scaling. Pack entity IDs are keyed by serial so packet ordering cannot swap sensor histories.
  - AC voltage is the inverter PCS terminal reading, not proof of utility voltage while off-grid.
- **Grid profile** (`Property(0x0A0C, 1, 2)`): Polled every 60 seconds and mapped against Anker's country/safety catalogue (unknown codes are shown explicitly as unknown).
- **Diagnostics**: Up to 3 due diagnostic property reads per loop (2-second cap each), targeting 60 seconds for status codes and 300 seconds for configuration registers, only when time remains in the 5-second cycle.
- **Wi-Fi SSID**: Polled every 300 seconds. Presence of an SSID does not prove router or cloud connectivity.

### Freshness, Watchdog, and Value Retention

- A 1-second watchdog marks telemetry unavailable (`binary_sensor.anker_x1_ble_telemetry_available` → `off`) if BLE disconnects or the latest battery sample is older than 20 seconds (`STALE_SECONDS = 20`).
- Sensor entities retain their last valid reading across transient BLE dropouts so UI graphs do not drop to gaps; `telemetry_fresh` and `value_retained` attributes distinguish live samples from retained values.
- Automations and Energy dashboard template sensors should gate on `binary_sensor.anker_x1_ble_telemetry_available` (see `examples/packages/anker_local_energy.yaml`).

## Configuration Controls

All 25 configuration entities (6 selects, 9 numbers, 9 switches, 1 text entity) share the persistent BLE session and serialize with the polling loop via `io_lock`:

- Before writing, the client reads affected properties, skips unchanged values, sends each changed property once, and verifies readbacks.
- No writes occur during startup, discovery, or polling.
- Failed or uncertain writes invalidate affected state and schedule fresh reads without automatic retries or rollbacks.
- Multi-property writes (such as country/grid profile or timezone + POSIX rule) are serialized but **not atomic**.
- Wi-Fi provisioning (`Configure → Change inverter Wi-Fi`) submits credentials only during the options-flow call and never persists the password in config entries, options, entity states, events, or logs.

## Bluetooth Proxy Pinning

Home Assistant's `HaBleakClientWrapper` retains only the target BLE MAC address from a `BLEDevice` and re-selects the highest-RSSI Bluetooth scanner on every connection attempt. In setups with multiple proxies (for example, an Ethernet ESPHome proxy alongside a UniFi AP or other weak/unreliable proxies), HA can repeatedly route the X1 to a proxy that advertises a slightly higher RSSI but fails GATT connections.

When `proxy_source` is configured, `pinned.py` subclasses `BleakClientWithServiceCache` and overrides `_async_get_best_available_backend_and_device` to restrict connections strictly to the configured scanner source with no fallback. If a future `habluetooth` update stops invoking that hook, the coordinator logs a warning (`Bluetooth proxy pin was not applied; Home Assistant chose the path`).
