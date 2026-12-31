import pytest
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.tenda_local.api import *
from custom_components.tenda_local.const import DOMAIN
from .fake import Fake

NEW = {"mac": "AA-BB-CC-00-00-02", "ip": "192.168.77.80"}

@pytest.fixture(autouse=True)
def _on(enable_custom_integrations, socket_enabled):
    yield

@pytest.fixture
async def router():
    f = Fake(); s = TestServer(f.app()); await s.start_server()
    f.url = str(s.make_url("")).rstrip("/")
    yield f
    await s.close()

@pytest.fixture
async def api(router):
    a = TendaApi(router.url, "right"); yield a; await a.close()

async def setup(hass, router, changes=False, password="right"):
    e = MockConfigEntry(domain=DOMAIN, data={"host": router.url, "password": password}, options={"allow_changes": changes})
    e.add_to_hass(hass); await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    return e

async def test_reads_mesh(api):
    m = await api.fetch()
    assert [(n.name, n.main, n.online, n.hop) for n in m.nodes.values()] == [("Hall", True, True, 0), ("Study", False, True, 1), ("Shed", False, False, 2)]
    assert [c.name for c in m.nodes["S2"].clients] == ["Lamp", "Visitor"]
    assert m.nodes["S2"].ip == "192.168.77.2" and m.internet == "Connected" and len(m.clients) == 3

async def test_wrong_password_tried_once(router):
    a = TendaApi(router.url, "wrong")
    for _ in range(4):
        with pytest.raises(TendaAuthError): await a.fetch()
    assert router.attempts == 1; await a.close()

async def test_never_uses_last_attempt_or_locked(router, api):
    router.left = 1
    with pytest.raises(TendaAuthError): await api.fetch()
    router.left = 5; router.locked = True
    with pytest.raises(TendaLockedError): await api.fetch()
    assert router.attempts == 0

async def test_session_ended_logs_in_again(router, api):
    await api.fetch(); router.stok = "someone-else"
    assert len((await api.fetch()).nodes) == 3 and router.attempts == 2

async def test_add_keeps_the_rest(router, api):
    m = await api.change_reservations(lambda m: with_reservation(m, NEW["mac"], NEW["ip"], None))
    assert m.reservations == [{"hostname": "Screen", "ip": "192.168.77.70", "mac": "AA:BB:CC:00:00:09", "extra": "keep"},
                              {"hostname": "Lamp", "ip": "192.168.77.80", "mac": "aa:bb:cc:00:00:02"}]

async def test_change_existing_and_remove(router, api):
    m = await api.change_reservations(lambda m: with_reservation(m, "aabbcc000009", "192.168.77.71", None))
    assert len(m.reservations) == 1 and m.reservations[0]["ip"] == "192.168.77.71" and m.reservations[0]["extra"] == "keep"
    m = await api.change_reservations(lambda m: without_reservation(m, "aabbcc000009"))
    assert m.reservations == []

@pytest.mark.parametrize("mac,ip", [("nope", "192.168.77.80"), ("aabbcc000002", "10.0.0.5"), ("aabbcc000002", "192.168.77.1"),
    ("aabbcc000002", "192.168.77.2"), ("aabbcc000002", "192.168.77.70"), ("aabbcc000002", "192.168.77.50"),
    ("aabbcc000002", "192.168.77.255"), ("aabbcc000002", "hello")])
async def test_bad_reservations_never_sent(router, api, mac, ip):
    with pytest.raises(TendaRequestError): await api.change_reservations(lambda m: with_reservation(m, mac, ip, None))
    assert router.saves == []

async def test_full_list(router, api):
    router.data["staticIPList"] = [{"hostname": str(i), "ip": f"192.168.77.{100+i}", "mac": f"0200000001{i:02x}"} for i in range(32)]
    with pytest.raises(TendaRequestError): await api.change_reservations(lambda m: with_reservation(m, NEW["mac"], NEW["ip"], None))

async def test_missing_list_is_never_overwritten(router, api):
    del router.data["staticIPList"]
    with pytest.raises(TendaError): await api.change_reservations(lambda m: with_reservation(m, NEW["mac"], NEW["ip"], None))
    assert router.saves == []

async def test_unsaved_is_reported(router, api):
    router.save_code = 1
    with pytest.raises(TendaError): await api.change_reservations(lambda m: with_reservation(m, NEW["mac"], NEW["ip"], None))
    router.save_code = 0; router.ignore_saves = True
    with pytest.raises(TendaError): await api.change_reservations(lambda m: with_reservation(m, NEW["mac"], NEW["ip"], None))

async def test_in_home_assistant(hass, router):
    e = await setup(hass, router)
    assert e.state is ConfigEntryState.LOADED
    got = {s.entity_id: s.state for s in hass.states.async_all()}
    print(got)
    assert got["sensor.router_study_devices"] == "2" and got["binary_sensor.router_shed_online"] == "off"
    assert got["sensor.router_study_link"] == "5G" and got["sensor.router_hall_link"] == "main"
    assert got["binary_sensor.whole_network_internet"] == "on" and got["sensor.whole_network_reserved_addresses"] == "1"
    assert hass.states.get("sensor.router_study_devices").attributes["list"][0]["name"] == "Lamp"
    with pytest.raises(ServiceValidationError): await hass.services.async_call(DOMAIN, "add_reservation", NEW, blocking=True)
    assert router.saves == []
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_actions(hass, router):
    await setup(hass, router, changes=True)
    r = await hass.services.async_call(DOMAIN, "add_reservation", NEW, blocking=True, return_response=True)
    assert len(r["reservations"]) == 2 and hass.states.get("sensor.whole_network_reserved_addresses").state == "2"
    await hass.services.async_call(DOMAIN, "restart_router", {"router": "study"}, blocking=True)
    assert router.saves[-1] == {"systemReboot": {"sn": "S2", "mac": "02:00:00:00:00:20", "ip": "192.168.77.2"}}
    for name in ("Kitchen", "Shed"):
        with pytest.raises(ServiceValidationError): await hass.services.async_call(DOMAIN, "restart_router", {"router": name}, blocking=True)
    assert len(router.saves) == 2

async def test_wrong_password_asks_again(hass, router):
    e = await setup(hass, router, password="wrong")
    assert e.state is ConfigEntryState.SETUP_ERROR and router.attempts == 1
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]
    flow = hass.config_entries.flow.async_progress()[0]
    r = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "right"})
    await hass.async_block_till_done()
    assert r["reason"] == "reauth_successful" and e.state is ConfigEntryState.LOADED

async def test_setup_and_options(hass, router):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": router.url, "password": "wrong"})
    assert r["errors"] == {"base": "invalid_auth"}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": router.url, "password": "right"})
    await hass.async_block_till_done()
    e = r["result"]; assert e.options == {"allow_changes": False} and e.state is ConfigEntryState.LOADED
    o = await hass.config_entries.options.async_init(e.entry_id)
    await hass.config_entries.options.async_configure(o["flow_id"], {"allow_changes": True}); await hass.async_block_till_done()
    assert e.options["allow_changes"] and e.state is ConfigEntryState.LOADED
