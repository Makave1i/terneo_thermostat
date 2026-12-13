"""Async client for the terneo local HTTP API.

Protocol reference: https://github.com/my-terneo/terneo-api

This module has no Home Assistant dependencies so it can be tested on its own.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import IntEnum
import json
import logging
import socket
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

DISCOVERY_PORT = 23500
# The devices are slow; the reference apps never send more than ~1 request/second.
MIN_REQUEST_INTERVAL = 1.0
DEFAULT_TIMEOUT = 10

EPOCH_2000 = datetime(2000, 1, 1, tzinfo=UTC)


class Cmd(IntEnum):
    """Read commands (``{"cmd": n}``)."""

    PARAMS = 1
    SCHEDULE = 2
    TIME = 3
    TELEMETRY = 4


class ParType(IntEnum):
    """Parameter data types."""

    STRING = 0
    INT8 = 1
    UINT8 = 2
    INT16 = 3
    UINT16 = 4
    INT32 = 5
    UINT32 = 6
    BOOL = 7


class Par(IntEnum):
    """Documented parameter numbers."""

    START_AWAY_TIME = 0
    END_AWAY_TIME = 1
    MODE = 2
    CONTROL_TYPE = 3
    MANUAL_AIR = 4
    MANUAL_FLOOR = 5
    AWAY_AIR = 6
    AWAY_FLOOR = 7
    MIN_TEMP_ADVANCED = 14
    MAX_TEMP_ADVANCED = 15
    POWER = 17
    SENSOR_TYPE = 18
    HYSTERESIS = 19
    AIR_CORRECTION = 20
    FLOOR_CORRECTION = 21
    BRIGHTNESS = 23
    PROP_KOEF = 25
    UPPER_LIMIT = 26
    LOWER_LIMIT = 27
    MAX_SCHEDULE_PERIOD = 28
    TEMP_TEMPERATURE = 29
    SET_TEMPERATURE = 31
    UPPER_AIR_LIMIT = 33
    LOWER_AIR_LIMIT = 34
    NIGHT_BRIGHT_START = 52
    NIGHT_BRIGHT_END = 53
    OFF_BUTTON_LOCK = 109
    LAN_BLOCK = 114
    CLOUD_BLOCK = 115
    NC_CONTACT_CONTROL = 117
    COOLING_CONTROL_WAY = 118
    USE_NIGHT_BRIGHT = 120
    PRE_CONTROL = 121
    WINDOW_OPEN_CONTROL = 122
    CHILDREN_LOCK = 124
    POWER_OFF = 125


# Parameters documented "in °C". Firmware 2.x sends them as int8/uint8 whole degrees;
# newer firmware (e.g. sx 24.x) sends int16 in tenths of a degree. The type that the
# device reports decides the scale.
CELSIUS_PARAMS = frozenset(
    {
        Par.MANUAL_AIR,
        Par.MANUAL_FLOOR,
        Par.AWAY_AIR,
        Par.AWAY_FLOOR,
        Par.MIN_TEMP_ADVANCED,
        Par.MAX_TEMP_ADVANCED,
        Par.UPPER_LIMIT,
        Par.LOWER_LIMIT,
        Par.TEMP_TEMPERATURE,
        Par.SET_TEMPERATURE,
        Par.UPPER_AIR_LIMIT,
        Par.LOWER_AIR_LIMIT,
    }
)
# Parameters documented "in 1/10 °C".
DECICELSIUS_PARAMS = frozenset(
    {Par.HYSTERESIS, Par.AIR_CORRECTION, Par.FLOOR_CORRECTION}
)
_WIDE_TYPES = (ParType.INT16, ParType.UINT16, ParType.INT32, ParType.UINT32)


class Mode(IntEnum):
    """Parameter 2."""

    SCHEDULE = 0
    MANUAL = 1


class ControlType(IntEnum):
    """Parameter 3 / telemetry m.0."""

    FLOOR = 0
    AIR = 1
    EXTENDED = 2


class OperatingMode(IntEnum):
    """Telemetry m.1."""

    SCHEDULE = 0
    MANUAL = 3
    AWAY = 4
    TEMPORARY = 5


class BlockState(IntEnum):
    """Telemetry m.3."""

    NONE = 0
    CLOUD = 1
    LAN = 2
    BOTH = 3


SENSOR_TYPES = ("4.7k", "6.8k", "10k", "12k", "15k", "33k", "47k")  # par 18 index


class TerneoError(Exception):
    """Base error."""


class TerneoConnectionError(TerneoError):
    """The device did not answer, or answered garbage."""


class TerneoBlockedError(TerneoError):
    """The device refused or silently ignored a change (local network block, bLc)."""


Params = dict[int, tuple[int, str]]  # par number -> (type, raw value)
Schedule = dict[int, list[tuple[int, float]]]  # weekday (0=Mon) -> [(minute, °C)]


@dataclass
class Discovered:
    """A device announcing itself on UDP port 23500."""

    host: str
    serial: str
    hardware: str | None
    raw: dict[str, Any]


# --- value conversion -------------------------------------------------------


def decode_value(ptype: int, raw: str) -> int | bool | str:
    """Convert a raw parameter string to a Python value."""
    if ptype == ParType.BOOL:
        return raw == "1"
    if ptype == ParType.STRING:
        return raw
    return int(raw)


def encode_value(ptype: int, value: int | bool | str) -> str:
    """Convert a Python value to the raw parameter string."""
    if ptype == ParType.BOOL:
        return "1" if value else "0"
    if ptype == ParType.STRING:
        return str(value)
    return str(int(value))


def par_to_celsius(num: int, ptype: int, raw: str) -> float:
    """Decode a temperature parameter to °C."""
    value = int(raw)
    if num in DECICELSIUS_PARAMS or (num in CELSIUS_PARAMS and ptype in _WIDE_TYPES):
        return value / 10
    return float(value)


def celsius_to_par(num: int, ptype: int, celsius: float) -> str:
    """Encode °C for a temperature parameter, in the format the device uses."""
    if num in DECICELSIUS_PARAMS or (num in CELSIUS_PARAMS and ptype in _WIDE_TYPES):
        return str(round(celsius * 10))
    return str(round(celsius))


def power_to_watts(raw: int) -> int:
    """Parameter 17 to watts: P = (power<=150) ? power*10 : 1500+power*20 (per spec)."""
    return raw * 10 if raw <= 150 else 1500 + raw * 20


def watts_to_power(watts: float) -> int:
    """Inverse of power_to_watts (nearest representable value)."""
    if watts <= 1500:
        return max(0, round(watts / 10))
    return max(151, round((watts - 1500) / 20))


def seconds2000_to_datetime(value: int) -> datetime:
    """Device timestamps count seconds from 2000-01-01 (UTC, tzone 0)."""
    return EPOCH_2000 + timedelta(seconds=value)


def datetime_to_seconds2000(value: datetime) -> int:
    """Inverse of seconds2000_to_datetime."""
    return int((value.astimezone(UTC) - EPOCH_2000).total_seconds())


def telemetry_temperature(telemetry: dict[str, Any], key: str) -> float | None:
    """Telemetry temperatures (t.N) are in 1/16 °C. Missing key -> None."""
    raw = telemetry.get(key)
    if raw is None:
        return None
    try:
        return int(raw) / 16
    except (TypeError, ValueError):
        return None


def telemetry_int(telemetry: dict[str, Any], key: str) -> int | None:
    """Integer telemetry value or None."""
    raw = telemetry.get(key)
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def telemetry_flag(telemetry: dict[str, Any], key: str) -> bool | None:
    """Bit telemetry value (f.N) or None."""
    value = telemetry_int(telemetry, key)
    return None if value is None else value == 1


def parse_params(data: dict[str, Any]) -> Params:
    """Turn the ``par`` array into a dict."""
    return {int(p[0]): (int(p[1]), str(p[2])) for p in data.get("par", [])}


# --- client -----------------------------------------------------------------


class TerneoClient:
    """Talks to one device. Requests are serialized and rate limited."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        serial: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize."""
        self._session = session
        self.host = host
        self.serial = serial
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    @property
    def url(self) -> str:
        """API endpoint."""
        return f"http://{self.host}/api.cgi"

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            wait = self._last_request + MIN_REQUEST_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                async with asyncio.timeout(self._timeout):
                    async with self._session.post(
                        self.url,
                        data=json.dumps(payload),
                        headers={"Content-Type": "application/json"},
                    ) as resp:
                        text = await resp.text()
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                raise TerneoConnectionError(
                    f"{self.host}: {err.__class__.__name__}: {err}"
                ) from err
            finally:
                self._last_request = time.monotonic()

        try:
            data = json.loads(text)
        except ValueError as err:
            raise TerneoConnectionError(
                f"{self.host}: invalid response {text[:100]!r}"
            ) from err
        if not isinstance(data, dict):
            raise TerneoConnectionError(f"{self.host}: unexpected response {data!r}")
        if data.get("status") == "timeout":
            raise TerneoConnectionError(f"{self.host}: device reported timeout")
        if data.get("success") == "block":
            raise TerneoBlockedError(f"{self.host}: change blocked by device (bLc)")
        return data

    async def _cmd(self, cmd: Cmd) -> dict[str, Any]:
        payload: dict[str, Any] = {"cmd": int(cmd)}
        if self.serial:
            payload["sn"] = self.serial
        return await self._post(payload)

    async def get_params(self) -> Params:
        """All parameters (cmd 1). Also learns the serial number."""
        data = await self._cmd(Cmd.PARAMS)
        if "par" not in data:
            raise TerneoConnectionError(f"{self.host}: no parameters in response")
        if not self.serial and data.get("sn"):
            self.serial = str(data["sn"])
        return parse_params(data)

    async def get_telemetry(self) -> dict[str, Any]:
        """Current state (cmd 4)."""
        data = await self._cmd(Cmd.TELEMETRY)
        if not self.serial and data.get("sn"):
            self.serial = str(data["sn"])
        return data

    async def get_schedule(self) -> Schedule:
        """Weekly schedule (cmd 2)."""
        data = await self._cmd(Cmd.SCHEDULE)
        return {
            int(day): [(int(m), int(t) / 10) for m, t in periods]
            for day, periods in data.get("tt", {}).items()
        }

    async def get_time(self) -> datetime | None:
        """Device clock (cmd 3, firmware 2.4+)."""
        data = await self._cmd(Cmd.TIME)
        if "time" not in data:
            return None
        return seconds2000_to_datetime(int(data["time"]))

    async def set_params(
        self, changes: list[tuple[int, int, str]], verify: bool = True
    ) -> Params | None:
        """Write parameters [(num, type, raw)].

        Firmware 2.5+ answers with the full parameter list. With the local network
        block on, firmware 2.3+ ignores the write but still answers, so the answer is
        compared to what was written.
        """
        if not self.serial:
            raise TerneoError("serial number unknown")
        data = await self._post(
            {"sn": self.serial, "par": [[n, t, v] for n, t, v in changes]}
        )
        if "par" not in data:
            return None  # older firmware: no echo
        params = parse_params(data)
        if verify:
            for num, _ptype, raw in changes:
                got = params.get(num)
                if got is not None and got[1] != raw:
                    raise TerneoBlockedError(
                        f"{self.host}: parameter {num} stayed {got[1]!r} after writing"
                        f" {raw!r}; is local control blocked (bLc)?"
                    )
        return params

    async def set_schedule_day(
        self, weekday: int, periods: list[tuple[int, float]]
    ) -> None:
        """Replace the schedule of one day (0=Monday): [(minute of day, °C)]."""
        if not self.serial:
            raise TerneoError("serial number unknown")
        if not 0 <= weekday <= 6:
            raise ValueError("weekday must be 0..6")
        if not periods:
            raise ValueError("at least one period is required")
        await self._post(
            {
                "sn": self.serial,
                "tt": {str(weekday): [[int(m), round(t * 10)] for m, t in periods]},
            }
        )


# --- discovery --------------------------------------------------------------


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, found: dict[str, Discovered]) -> None:
        self.found = found

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            msg = json.loads(data.decode(errors="replace"))
        except ValueError:
            return
        if isinstance(msg, dict) and msg.get("sn"):
            self.found[str(msg["sn"])] = Discovered(
                host=addr[0], serial=str(msg["sn"]), hardware=msg.get("hw"), raw=msg
            )


async def discover(timeout: float = 5.0) -> dict[str, Discovered]:
    """Listen for device broadcasts (sent several times a minute)."""
    found: dict[str, Discovered] = {}
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.bind(("", DISCOVERY_PORT))
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _DiscoveryProtocol(found), sock=sock
    )
    try:
        await asyncio.sleep(timeout)
    finally:
        transport.close()
    return found
