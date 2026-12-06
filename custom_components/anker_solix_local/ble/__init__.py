"""Async Bluetooth readings and settings for Anker SOLIX X1."""

from .client import ModbusConfig, SolixClient
from .discovery import DiscoveredDevice, discover
from .errors import (
    AuthenticationError,
    DisconnectedError,
    ProtocolError,
    RequestTimeout,
    SolixError,
    WriteRejected,
)
from .properties import (
    BATTERY_RESERVE,
    GRID_CHARGING,
    OPERATING_MODE,
    MODBUS_BAUD_RATE,
    MODBUS_IP,
    MODBUS_MODE,
    MODBUS_PORT,
    MODBUS_SLAVE_ID,
    DataType,
    ModbusMode,
    OperatingMode,
    Property,
    PropertyValue,
)
from .session import SessionInfo
from .readings import Readings, decode_readings
from .wifi import WifiNetwork, WifiStatus

__version__ = "0.1.0"
__all__ = [
    "SolixClient",
    "ModbusConfig",
    "Readings",
    "decode_readings",
    "discover",
    "DiscoveredDevice",
    "SessionInfo",
    "Property",
    "PropertyValue",
    "DataType",
    "ModbusMode",
    "OperatingMode",
    "BATTERY_RESERVE",
    "GRID_CHARGING",
    "OPERATING_MODE",
    "WifiNetwork",
    "WifiStatus",
    "MODBUS_MODE",
    "MODBUS_IP",
    "MODBUS_PORT",
    "MODBUS_SLAVE_ID",
    "MODBUS_BAUD_RATE",
    "SolixError",
    "ProtocolError",
    "AuthenticationError",
    "DisconnectedError",
    "RequestTimeout",
    "WriteRejected",
]
