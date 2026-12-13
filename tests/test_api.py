"""Tests for the HA-independent API client.

Run: python3 tests/test_api.py   (needs aiohttp; pytest optional)
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import sys

from aiohttp import ClientSession, web

_spec = importlib.util.spec_from_file_location(
    "terneo_api", Path(__file__).parents[1] / "custom_components/terneo/api.py"
)
api = importlib.util.module_from_spec(_spec)
sys.modules["terneo_api"] = api
_spec.loader.exec_module(api)
api.MIN_REQUEST_INTERVAL = 0  # no rate limiting against the fake device

SN = "8856A65D2348C075FBFB7500000143"


# --- pure conversions ---------------------------------------------------------


def test_celsius_scale_follows_reported_type():
    # firmware 2.x: int8 whole degrees
    assert api.par_to_celsius(5, api.ParType.INT8, "27") == 27.0
    assert api.celsius_to_par(5, api.ParType.INT8, 27.4) == "27"
    # sx firmware 24.x: int16 tenths
    assert api.par_to_celsius(5, api.ParType.INT16, "300") == 30.0
    assert api.celsius_to_par(5, api.ParType.INT16, 22.5) == "225"
    # always tenths
    assert api.par_to_celsius(19, api.ParType.UINT8, "10") == 1.0
    assert api.celsius_to_par(21, api.ParType.INT8, -1.5) == "-15"


def test_power_formula():
    assert api.power_to_watts(175) == 1500 + 175 * 20
    assert api.power_to_watts(150) == 1500
    assert api.watts_to_power(1500) == 150
    assert api.watts_to_power(2000) == 151  # nearest representable above 1500 W
    assert api.watts_to_power(5000) == 175
    for raw in (0, 1, 99, 150, 151, 500):
        assert api.watts_to_power(api.power_to_watts(raw)) == raw


def test_time_epoch():
    dt = api.seconds2000_to_datetime(850395755)
    assert dt.year == 2026 and dt.tzinfo is not None
    assert api.datetime_to_seconds2000(dt) == 850395755


def test_telemetry_helpers():
    t = {"t.1": "291", "f.0": "1", "m.1": "3"}
    assert api.telemetry_temperature(t, "t.1") == 291 / 16
    assert api.telemetry_temperature(t, "t.5") is None  # absent while powered off
    assert api.telemetry_flag(t, "f.0") is True
    assert api.telemetry_flag(t, "f.16") is None
    assert api.telemetry_int(t, "m.1") == api.OperatingMode.MANUAL


# --- client against a fake device -----------------------------------------------


class FakeDevice:
    """Behaves like an sx on firmware 24.x."""

    def __init__(self, lan_block: bool = False, echo: bool = True) -> None:
        self.params = {2: (2, "1"), 5: (3, "300"), 18: (2, "2"), 114: (7, "1" if lan_block else "0"), 125: (7, "1")}
        self.schedule = {"0": [[360, 300], [480, 250]]}
        self.echo = echo
        self.requests: list[dict] = []

    def par_list(self):
        return [[n, t, v] for n, (t, v) in self.params.items()]

    async def handler(self, request: web.Request) -> web.Response:
        body = json.loads(await request.text())
        self.requests.append(body)
        if body.get("cmd") == 1:
            return web.json_response({"sn": SN, "par": self.par_list()})
        if body.get("cmd") == 4:
            return web.json_response({"sn": SN, "t.1": "291", "f.0": "0", "f.16": "1", "m.3": "2" if self.params[114][1] == "1" else "0"})
        if body.get("cmd") == 2:
            return web.json_response({"sn": SN, "tt": self.schedule})
        if "par" in body:
            if self.params[114][1] != "1":  # LAN block: silently ignored
                for n, t, v in body["par"]:
                    self.params[n] = (t, v)
            return web.json_response({"sn": SN, "par": self.par_list()} if self.echo else {"success": "true"})
        if "tt" in body:
            if self.params[114][1] != "1":
                self.schedule.update(body["tt"])
            return web.json_response({"success": "true"})
        return web.Response(text="")


async def _with_device(device: FakeDevice, fn):
    app = web.Application()
    app.router.add_post("/api.cgi", device.handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as session:
            await fn(api.TerneoClient(session, f"127.0.0.1:{port}"))
    finally:
        await runner.cleanup()


def test_client_reads_and_writes():
    device = FakeDevice()

    async def run(client):
        params = await client.get_params()
        assert client.serial == SN
        assert params[5] == (3, "300")
        assert device.requests[0] == {"cmd": 1}  # serial not yet known
        telemetry = await client.get_telemetry()
        assert device.requests[1] == {"cmd": 4, "sn": SN}
        assert api.telemetry_flag(telemetry, "f.16") is True
        new = await client.set_params([(18, 2, "4")])
        assert new[18] == (2, "4")
        schedule = await client.get_schedule()
        assert schedule[0] == [(360, 30.0), (480, 25.0)]
        await client.set_schedule_day(2, [(480, 28), (1080, 18.5)])
        assert device.schedule["2"] == [[480, 280], [1080, 185]]

    asyncio.run(_with_device(device, run))


def test_client_detects_silently_ignored_write():
    device = FakeDevice(lan_block=True)

    async def run(client):
        await client.get_params()
        try:
            await client.set_params([(18, 2, "4")])
        except api.TerneoBlockedError:
            pass
        else:
            raise AssertionError("blocked write not detected")

    asyncio.run(_with_device(device, run))


def test_client_without_echo_does_not_fail():
    device = FakeDevice(echo=False)

    async def run(client):
        await client.get_params()
        assert await client.set_params([(18, 2, "4")]) is None
        assert device.params[18] == (2, "4")

    asyncio.run(_with_device(device, run))


def test_connection_error():
    async def run():
        async with ClientSession() as session:
            client = api.TerneoClient(session, "127.0.0.1:9", timeout=2)
            try:
                await client.get_params()
            except api.TerneoConnectionError:
                return
            raise AssertionError("expected TerneoConnectionError")

    asyncio.run(run())


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as err:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {err!r}")
    sys.exit(1 if failed else 0)
