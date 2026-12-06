"""Run in HA Python against staged code. Does not contact any real device."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import sys
sys.path.insert(0, sys.argv[1])
from anker_solix_local.ble.client import SolixClient
from anker_solix_local.ble.properties import Property, PropertyValue
from anker_solix_local.ble.errors import ProtocolError
from anker_solix_local.controls import CONTROLS, CONTROL_MAP
from anker_solix_local.number import X1Number
from anker_solix_local.select import X1Select, X1ConfigurationSelect
from anker_solix_local.switch import X1Switch
from anker_solix_local.text import X1Text
from anker_solix_local.coordinator import X1Coordinator
from anker_solix_local.timezone import timezone_settings
from anker_solix_local.grid_profiles import GRID_PROFILES
from homeassistant.exceptions import HomeAssistantError

async def main():
    client=object.__new__(SolixClient)
    client._operation_lock=asyncio.Lock()
    values={1:b'\x14\x00',3:b'\x01\x00'}
    writes=[]
    async def prop(p, value=None):
        if value is None:return PropertyValue(p, values[p.code])
        writes.append((p.code,value)); values[p.code]=value
        return 6
    client._property=prop
    reserve=Property(1,2); charging=Property(3,2)
    await client.set_verified_settings([(reserve,20),(charging,1)])
    assert writes==[]
    await client.set_verified_settings([(reserve,21),(charging,0)])
    assert writes==[(1,b'\x15\x00'),(3,b'\x00\x00')]
    # Mid-group failure is never replayed or automatically rolled back.
    writes.clear()
    async def timeout(p, value=None):
        if value is None:return PropertyValue(p, values[p.code])
        writes.append((p.code,value))
        raise TimeoutError('sensitive payload must not be logged')
    client._property=timeout
    try:await client.set_verified_settings([(reserve,22),(charging,1)])
    except TimeoutError:pass
    else:raise AssertionError('Timeout swallowed')
    assert len(writes)==1
    async def mismatch(p,value=None):
        if value is None:return PropertyValue(p,b'\x14\x00')
    client._property=mismatch
    try:await client.set_verified_settings([(reserve,22)])
    except ProtocolError:pass
    else:raise AssertionError('Readback mismatch ignored')

    c=object.__new__(X1Coordinator)
    c.entry=SimpleNamespace(unique_id='test',options={})
    c.config_entry=None
    c.running=True; c.last_update_success=True
    c.io_lock=asyncio.Lock(); c.control_busy=False; c.control_tasks=set()
    c.profile_data={}; c.field_data={}; c.field_due={}
    c.data={'battery_power_w':123}
    c.async_update_listeners=Mock(); c._watchdog=Mock()
    c.async_set_updated_data=lambda data:setattr(c,'data',data)
    c.client=SimpleNamespace(connected=True,set_verified_settings=AsyncMock(side_effect=lambda items: [PropertyValue(p,p.encode_value(v)) for p,v in items]))
    for definition in CONTROLS:
        raw=definition.encode('192.0.2.1' if definition.platform=='text' else True if definition.platform=='switch' else definition.options[0][1] if definition.platform=='select' else definition.minimum)
        c.field_data[definition.key]={'value':'192.0.2.1' if definition.platform=='text' else raw,'read_at':datetime.now(timezone.utc)}
        c.data['diagnostics']=dict(c.field_data)
        cls={'number':X1Number,'select':X1Select,'switch':X1Switch,'text':X1Text}[definition.platform]
        entity=cls(c,definition)
        assert entity.available,(definition.key,entity.value)
        assert entity.state is not None
        await entity.write('192.0.2.1' if definition.platform=='text' else True if definition.platform=='switch' else definition.options[0][1] if definition.platform=='select' else definition.minimum)
        assert c.data['battery_power_w']==123
        c.field_data[definition.key]['read_at']=datetime.now(timezone.utc)-timedelta(seconds=700)
        assert not entity.available
    for value in (True, 0.05, -1, 100.1, float('nan'), float('inf')):
        try:CONTROL_MAP['software_power_export_limit_input'].encode(value)
        except ValueError:pass
        else:raise AssertionError(f'Invalid percent accepted: {value}')
    assert CONTROL_MAP['software_power_export_limit_input'].encode(45.6)==456
    assert CONTROL_MAP['modbus_baud_rate'].encode('115200')==5
    assert CONTROL_MAP['heat_pump_mode'].encode('Automatic')==1
    assert CONTROL_MAP['shift_mode'].decode(255) is None
    assert CONTROL_MAP['grid_charging'].decode(65535) is None
    for invalid in ('../../etc/passwd','Europe/Fake'):
        try:timezone_settings(invalid)
        except ValueError:pass
        else:raise AssertionError('Invalid timezone accepted')
    settings=timezone_settings('Europe/Dublin')
    assert settings['time_zone_setting'][1]==b'Europe/Dublin'
    assert settings['posix'][1]==b'IST-1GMT0,M10.5.0,M3.5.0/1'
    assert GRID_PROFILES['Ireland / EN50549_1_IRL']=={'country':20,'region':1,'profile':22}
    assert all(row['region']==1 for row in GRID_PROFILES.values())
    await c.async_write_settings(settings)
    assert c.field_data['time_zone_setting']['value']=='Europe/Dublin'
    # Service writes are serialized with the complete polling cycle.
    await c.io_lock.acquire()
    operation=AsyncMock(return_value=123)
    pending=asyncio.create_task(c.async_control(operation))
    await asyncio.sleep(0)
    operation.assert_not_called()
    c.io_lock.release()
    assert await pending==123 and not c.control_busy
    # Failed writes invalidate settings instead of retaining an optimistic value.
    c.client.set_verified_settings.side_effect=TimeoutError('DO_NOT_LEAK')
    try:await c.async_write_settings({'battery_reserve':(reserve,22)})
    except HomeAssistantError as exc:
        assert 'DO_NOT_LEAK' not in str(exc) and 'unknown' in str(exc)
    else:raise AssertionError('Failed control reported success')
    assert c.field_data['battery_reserve']=={'value':None,'read_at':None}
    assert c.field_due['battery_reserve']==0
    assert not c.control_tasks and not c.control_busy
    c.client.connected=False
    operation.reset_mock()
    try:await c.async_control(operation)
    except HomeAssistantError:pass
    else:raise AssertionError('Disconnected action accepted')
    operation.assert_not_called()
    # Per-command timeout overrides the short telemetry default without changing it.
    from anker_solix_local.ble.transport import Transport
    from anker_solix_local.ble.protocol import Frame, AAD
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    char=SimpleNamespace(properties=['write-without-response'],max_write_without_response_size=244)
    fake=SimpleNamespace(services=SimpleNamespace(get_characteristic=lambda _:char),mtu_size=247)
    transport=Transport(fake,timeout=0.01)
    response=Frame(15,0x0822,AESGCM(transport._key).encrypt(transport._iv,b'\x00',AAD)).encode()
    async def delayed_write(*args,**kwargs):
        asyncio.get_running_loop().call_later(0.03,transport.notify,None,bytearray(response))
    fake.write_gatt_char=delayed_write
    assert await transport.request(15,0x22,b'test',timeout=0.1)==b'\x00'
    assert transport.timeout==0.01
    # X1 scan command payload is only timestamp + account identity; no country TLV.
    client._require_session=Mock()
    client._session=SimpleNamespace(identity=lambda:b'identity')
    client._transport=SimpleNamespace(request=AsyncMock(side_effect=[b'\x00',b'\x05']))
    assert await client.scan_wifi(timeout=40)==[]
    first=client._transport.request.await_args_list[0]
    assert first.args==(15,0x22,b'identity') and first.kwargs['timeout']==40
    print(f'PASS: {len(CONTROLS)+2} controls; schemas, entities, no-op, write/readback, partial failure, serialization, redaction, timezone and catalogue')

asyncio.run(main())
