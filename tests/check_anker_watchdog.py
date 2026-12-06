"""Run inside the HA container; uses isolated objects and never connects to devices."""
import asyncio
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else '.')
from homeassistant.core import HomeAssistant, HassJob, HassJobType
from homeassistant.helpers.event import async_track_time_interval
from datetime import timedelta
from custom_components.anker_solix_local.coordinator import X1Coordinator, STALE_SECONDS

async def main():
    coordinator = object.__new__(X1Coordinator)
    coordinator.running = True
    coordinator.last_update_success = True
    coordinator.client = SimpleNamespace(connected=True)
    coordinator.async_set_update_error = Mock()
    coordinator.sample_monotonic = None
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()
    coordinator.sample_monotonic = time.monotonic()
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()
    coordinator.sample_monotonic = time.monotonic() - STALE_SECONDS - 1
    coordinator._watchdog(None)
    assert str(coordinator.async_set_update_error.call_args.args[0]) == 'Battery sample is stale'
    coordinator.async_set_update_error.reset_mock()
    coordinator.client.connected = False
    coordinator._watchdog(None)
    assert str(coordinator.async_set_update_error.call_args.args[0]) == 'Bluetooth disconnected'
    coordinator.async_set_update_error.reset_mock()
    coordinator.running = False
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()
    coordinator.running = True
    coordinator.last_update_success = False
    coordinator._watchdog(None)
    coordinator.async_set_update_error.assert_not_called()
    assert HassJob(coordinator._watchdog).job_type == HassJobType.Callback
    # Exercise HA's real interval scheduler with a disconnected fake client.
    hass = HomeAssistant('/tmp/anker-watchdog-test')
    loop_thread = threading.get_ident()
    called = asyncio.Event()
    coordinator.last_update_success = True
    def verify_thread(error):
        assert threading.get_ident() == loop_thread
        called.set()
    coordinator.async_set_update_error.side_effect = verify_thread
    cancel = async_track_time_interval(hass, coordinator._watchdog, timedelta(milliseconds=10))
    try:
        await asyncio.wait_for(called.wait(), 2)
    finally:
        cancel()
    print('PASS: fresh, stale, disconnected, stopped, already-invalid states; HA timer runs watchdog on event loop')

asyncio.run(main())
