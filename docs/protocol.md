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

## Telemetry, State Model, & Tiered Polling

One persistent authenticated BLE connection is maintained by `X1Coordinator`, publishing immutable `X1State` snapshots:

- **Core loop (~5 seconds)**: Reads battery SOC, signed battery power (`0x003A`, read first so its receipt timestamp anchors freshness), solar power, grid power, load power, daily/total solar energy, and 11 unsigned `uint32` power-flow measurements (`solar→load/battery/grid`, `battery→load/grid`, `grid→battery/load`, combined Anker EV charger power, and `solar/grid/battery→EV`).
- **Derived sign-exact directional power**: Computed directly on `Readings` from the unsigned power flows (`grid_import_power`, `grid_export_power`, `battery_charge_power`, `battery_discharge_power`, and `battery_net_power = charge - discharge`). Missing any constituent flow produces `None`, never an assumed zero.
- **Device-card electrical query** (family `0x12`, request `0x0132`, payload `a10121`, response `0x0932` starting `a10131`):
  - Decoded into typed `ElectricalReadings` and `PackElectrical` dataclasses (`ble/voltage.py`).
  - Type-4 A5102 PCS records contain a 16-byte serial followed by signed little-endian `int16` voltage/current pairs at offsets 16/18 (AC), 20/22 (MPPT1), and 24/26 (MPPT2), scaled by `/10` (V) and `/100` (A).
  - Type-6 battery pack records contain a 16-byte serial plus voltage/current at offsets 16/18 with the same scaling. Pack entity IDs are keyed by serial so packet ordering cannot swap sensor histories.
  - AC voltage is the inverter PCS terminal reading, not proof of utility voltage while off-grid.
- **Unified field registry (`fields.py`) & tiered scheduler**:
  - All 75 status and setting properties (including EU grid profile `0x0A0C`) live in one typed registry (`FIELD_LIST`).
  - Priority fields (backing configuration controls, enabled diagnostic sensors, or disabled sensors explicitly enabled by the user via `watch_field`) are polled first on their normal 60 s / 300 s cadence, up to 6 fields per loop within a 9-second post-battery budget (well inside the 20 s freshness window) so battery polling is never starved.
  - Disabled undocumented raw registers are polled only when priority fields are caught up on a 900 s cadence (keeping downloadable diagnostics populated without starving controls or wasting BLE airtime).
- **Wi-Fi SSID**: Polled every 300 seconds when time remains in the cycle budget. Presence of an SSID does not prove router or cloud connectivity.
- **Batched notifications**: Core readings publish once, and secondary reads (voltages, fields, Wi-Fi) publish in a single batched state update per cycle.

### Freshness, Monotonic Watchdog, and Availability

- All freshness checks use `time.monotonic()` so wall-clock NTP steps never cause false staleness or mask expired data.
- A 1-second watchdog marks telemetry unavailable (`binary_sensor.anker_x1_ble_telemetry_available` → `off`, live telemetry sensors → `unavailable`) immediately on BLE disconnect or if the latest battery sample is older than 20 seconds (`STALE_SECONDS = 20`).
- Coordinator health counters (`BLE sample count`, `BLE connection count`, `BLE failure count`) and `Battery sample time` remain available during outages so users can monitor disconnects and reconnect attempts.

## Configuration Controls

All 25 configuration entities (6 selects, 9 numbers, 9 switches, 1 text entity) share the persistent BLE session and serialize with the polling loop via `io_lock`:

- Before writing, `SolixClient.set_verified_settings` reads all affected properties, skips writes (and skips redundant verification reads) when values are already equal, sends each changed property once, and verifies readbacks.
- No writes occur during startup, discovery, or polling.
- Failed or uncertain writes invalidate affected state and schedule fresh reads without automatic retries or rollbacks.
- Multi-property writes (country/grid profile, timezone + POSIX rule) are serialized but **not atomic**.
- Wi-Fi provisioning (`Configure → Change inverter Wi-Fi`) submits credentials only during the options-flow call and never persists the password in config entries, options, entity states, events, or logs.

## Bluetooth Proxy Pinning

Home Assistant's `HaBleakClientWrapper` retains only the target BLE MAC address from a `BLEDevice` and re-selects the highest-RSSI Bluetooth scanner on every connection attempt. In setups with multiple proxies (for example, an Ethernet ESPHome proxy alongside a UniFi AP or other weak/unreliable proxies), HA can repeatedly route the X1 to a proxy that advertises a slightly higher RSSI but fails GATT connections.

When `proxy_source` is configured, `pinned.py` subclasses `BleakClientWithServiceCache` and overrides `_async_get_best_available_backend_and_device` to restrict connections strictly to the configured scanner source with no fallback. If a future `habluetooth` update stops invoking that hook, the coordinator logs a warning (`Bluetooth proxy pin was not applied; Home Assistant chose the path`).
