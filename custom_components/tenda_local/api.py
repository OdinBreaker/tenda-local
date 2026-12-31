"""Client for the web page built into Tenda mesh routers (seen on Mesh21XEP, V16.03.40).

The page logs in with POST /login/Auth (MD5 of the password) and gets back a
`sign` and a `stok`. Replies and saved settings are AES-CBC with the sign as key.

The login handling (checking the lockout counter first, never repeating a refused
password, reusing an open session) follows RemyRoux/ha-tenda-mesh, MIT licence.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
import logging
import random
import re
from typing import Any

import aiohttp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import AES_IV, MAX_RESERVATIONS, MIN_LOGIN_ATTEMPTS_LEFT, MODULES

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=15)


class TendaError(Exception):
    """The router couldn't be reached or answered something unexpected."""


class TendaLockedError(TendaError):
    """The router has locked its login for a while."""


class TendaAuthError(Exception):
    """The password was refused, or trying it could lock the router's login."""


class TendaRequestError(Exception):
    """A change that shouldn't be sent to the router, with the reason."""


@dataclass
class Client:
    """A device using the mesh."""

    mac: str
    name: str
    ip: str
    node_sn: str
    band: str
    rate: int | None = None
    up: float | None = None
    down: float | None = None
    signal: int | None = None
    seconds: int | None = None
    guest: bool = False


@dataclass
class Node:
    """One router in the mesh."""

    sn: str
    name: str
    main: bool = False
    online: bool = True
    ip: str = ""
    mac: str = ""
    link: str = ""
    signal: int | None = None
    hop: int = 0
    parent: str | None = None
    seconds: int | None = None
    clients: list[Client] = field(default_factory=list)


@dataclass
class Mesh:
    """Everything one poll returns."""

    nodes: dict[str, Node]
    clients: dict[str, Client]
    internet: str
    wan_ip: str
    reservations: list[dict[str, str]] | None  # None: the router didn't say
    lan_ip: str
    lan_mask: str


def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def norm_mac(mac: str) -> str:
    """Return aa:bb:cc:dd:ee:ff, or raise if it isn't a MAC address."""
    digits = re.sub(r"[^0-9a-fA-F]", "", str(mac)).lower()
    if len(digits) != 12:
        raise TendaRequestError(f"'{mac}' isn't a MAC address")
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def parse(raw: dict[str, Any]) -> Mesh:
    """Turn the router's answer into nodes and clients."""
    nodes: dict[str, Node] = {}
    clients: dict[str, Client] = {}

    def walk(item: dict[str, Any], hop: int, parent: str | None) -> None:
        sn = str(item.get("sn") or item.get("mac") or "")
        if sn:
            nodes[sn] = Node(
                sn=sn,
                name=item.get("nodeName") or sn,
                main=item.get("nodeType") == "controller" or hop == 0,
                online=str(item.get("connectStatus", "")).lower() not in ("disconnected", "offline")
                and item.get("connectType") != "offline",
                ip=item.get("ip") or "",
                mac=item.get("mac") or "",
                link=item.get("connectType") or "",
                signal=_int(item.get("signal")),
                hop=hop,
                parent=parent,
                seconds=_int(item.get("connectTime")),
            )
        for child in item.get("childNode") or []:
            walk(child, hop + 1, sn or parent)

    topo = raw.get("meshTopo") or {}
    for top in topo if isinstance(topo, list) else [topo]:
        walk(top, 0, None)

    for group in raw.get("deviceList") or []:
        group_sn = str(group.get("sn") or "")
        if group_sn and group_sn not in nodes:
            nodes[group_sn] = Node(
                sn=group_sn,
                name=group.get("nodeName") or group_sn,
                main=group.get("nodeType") == "controller",
            )
        for key in ("onlineList", "guestList"):
            for item in group.get(key) or []:
                if not item.get("mac"):
                    continue
                mac = str(item["mac"]).lower()
                access = item.get("accessNode") or {}
                sn = str(access.get("sn") or group_sn)
                client = Client(
                    mac=mac,
                    name=item.get("hostname") or item.get("devName") or mac,
                    ip=item.get("ip") or "",
                    node_sn=sn,
                    band=item.get("connectType") or "",
                    rate=_int(item.get("deviceRate")),
                    up=_float(item.get("upSpeed")),
                    down=_float(item.get("downSpeed")),
                    signal=_int(item.get("signal")),
                    seconds=_int(item.get("connectTime")),
                    guest=key == "guestList",
                )
                clients[mac] = client
                if sn in nodes:
                    node = nodes[sn]
                    node.ip = node.ip or access.get("ip") or ""
                    node.mac = node.mac or access.get("mac") or ""
    for client in clients.values():
        if client.node_sn in nodes:
            nodes[client.node_sn].clients.append(client)

    wan = raw.get("wanStatus") or {}
    if isinstance(wan, list):
        wan = wan[0] if wan else {}
    lan = raw.get("lanCfg") or {}
    return Mesh(
        nodes=nodes,
        clients=clients,
        internet=str(wan.get("connectStatus") or "unknown"),
        wan_ip=wan.get("wanIP") or wan.get("wanIp") or "",
        reservations=[dict(r) for r in raw["staticIPList"]] if isinstance(raw.get("staticIPList"), list) else None,
        lan_ip=lan.get("lanIP") or "",
        lan_mask=lan.get("lanMask") or "",
    )


def with_reservation(mesh: Mesh, mac: str, ip: str, name: str | None) -> list[dict[str, str]]:
    """Return the reservation list with this one added or changed, or say why not."""
    mac = norm_mac(mac)
    try:
        address = ipaddress.IPv4Address(ip.strip())
        network = ipaddress.IPv4Network(f"{mesh.lan_ip}/{mesh.lan_mask}", strict=False)
    except ValueError as err:
        raise TendaRequestError(f"'{ip}' isn't an address this network can use") from err
    if address not in network or address in (network.network_address, network.broadcast_address):
        raise TendaRequestError(f"{address} isn't on this network ({network})")
    used = {n.ip: n.name for n in mesh.nodes.values() if n.ip}
    used[mesh.lan_ip] = "the main router"
    if str(address) in used:
        raise TendaRequestError(f"{address} belongs to {used[str(address)]}")
    out, done = [], False
    for row in mesh.reservations:
        same = norm_mac(row.get("mac", "")) == mac
        if not same and row.get("ip") == str(address):
            raise TendaRequestError(f"{address} is already reserved for {row.get('hostname') or row.get('mac')}")
        if same:
            row = {**row, "ip": str(address), **({"hostname": name} if name else {})}
            done = True
        out.append(row)
    if not done:
        if len(out) >= MAX_RESERVATIONS:
            raise TendaRequestError(f"The router only holds {MAX_RESERVATIONS} reservations")
        holder = next((c for c in mesh.clients.values() if c.ip == str(address) and c.mac != mac), None)
        if holder:
            raise TendaRequestError(f"{address} is in use by {holder.name} right now")
        known = mesh.clients.get(mac)
        out.append({"hostname": name or (known.name if known else mac), "ip": str(address), "mac": mac})
    return out


def without_reservation(mesh: Mesh, mac: str) -> list[dict[str, str]]:
    """Return the reservation list with this device taken out."""
    mac = norm_mac(mac)
    out = [r for r in mesh.reservations if norm_mac(r.get("mac", "")) != mac]
    if len(out) == len(mesh.reservations):
        raise TendaRequestError(f"There's no reservation for {mac}")
    return out


def _key(rows: list[dict[str, str]]) -> set[tuple[str, str]]:
    return {(norm_mac(r.get("mac", "")), str(r.get("ip"))) for r in rows}


class TendaApi:
    """Talks to the main router. Owns its session, so call close()."""

    def __init__(self, host: str, password: str) -> None:
        host = host.strip().rstrip("/")
        self._base = host if host.startswith("http") else f"http://{host}"
        self._password = password
        self._session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
        self._sign: str | None = None
        self._stok: str | None = None
        self._refused = False
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        """Close the session."""
        await self._session.close()

    # -- encryption --------------------------------------------------------
    def _cipher(self) -> Cipher:
        key = (self._sign or "").encode()
        if len(key) not in (16, 24, 32):
            raise TendaError("The router's session key isn't the kind expected")
        return Cipher(algorithms.AES(key), modes.CBC(AES_IV))

    def _decrypt(self, text: str) -> Any:
        step = self._cipher().decryptor()
        padded = step.update(base64.b64decode(text)) + step.finalize()
        plain = padding.PKCS7(128).unpadder()
        return json.loads((plain.update(padded) + plain.finalize()).decode("utf-8", "replace"))

    def _encrypt(self, data: Any) -> str:
        pad = padding.PKCS7(128).padder()
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
        step = self._cipher().encryptor()
        return base64.b64encode(step.update(pad.update(text) + pad.finalize()) + step.finalize()).decode()

    # -- requests ----------------------------------------------------------
    async def _send(self, method: str, path: str, body: Any = None) -> Any:
        """Return the JSON answer, or None if the router sent a page instead."""
        try:
            async with self._session.request(
                method,
                self._base + path,
                data=None if body is None else json.dumps(body),
                headers={"Content-Type": "application/json; charset=UTF-8"},
                timeout=_TIMEOUT,
                allow_redirects=False,
            ) as resp:
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TendaError(f"Can't reach the router: {err}") from err
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    async def _adopt(self) -> bool:
        answer = await self._send("GET", f"/goform/stokCfg?rand={random.random()}")
        cfg = (answer or {}).get("stokCfg") if isinstance(answer, dict) else None
        if not cfg or not cfg.get("sign") or not cfg.get("stok"):
            return False
        self._sign, self._stok = cfg["sign"], cfg["stok"]
        return True

    async def _login(self, adopt: bool) -> None:
        if self._refused:
            raise TendaAuthError("The password was refused earlier")
        if adopt and await self._adopt():
            return
        answer = await self._send("GET", f"/goform/loginInfo?rand={random.random()}")
        info = (answer or {}).get("loginInfo") or {} if isinstance(answer, dict) else {}
        if info.get("isLocked") in (True, 1, "1", "true"):
            raise TendaLockedError(f"The router has locked its login for {info.get('time', '?')} s")
        left = _int(info.get("leftTimes"))
        if left is not None and left < MIN_LOGIN_ATTEMPTS_LEFT:
            raise TendaAuthError("Too few login attempts left to risk one")
        answer = await self._send(
            "POST",
            "/login/Auth",
            {"userName": "admin", "password": hashlib.md5(self._password.encode()).hexdigest().upper()},
        )
        if answer is None:
            if await self._adopt():
                return
            raise TendaError("The router didn't offer a session. Is its web page open somewhere?")
        if _int(answer.get("errCode")) != 0:
            self._refused = True
            raise TendaAuthError("The router refused the password")
        self._sign, self._stok = answer.get("sign"), answer.get("stok")
        if not self._sign or not self._stok:
            raise TendaError("The router's login answer was incomplete")

    async def _call(self, method: str, action: str, wanted: list[str], body: Any = None) -> dict[str, Any]:
        for attempt in range(2):
            if not self._stok:
                await self._login(adopt=attempt == 0)
            query = f"rand={random.random()}&modules={','.join(wanted)}" if method == "GET" else f"modules={','.join(wanted)}"
            answer = await self._send(
                method,
                f"/;stok={self._stok}/goform/{action}?{query}",
                None if body is None else {"data": self._encrypt(body)},
            )
            if isinstance(answer, dict):
                if not isinstance(answer.get("data"), str):
                    return answer
                try:
                    return self._decrypt(answer["data"])
                except (ValueError, UnicodeError) as err:
                    if method != "GET":  # it may have been saved: never send a change twice
                        raise TendaError("The router's answer to the change couldn't be read") from err
            self._stok = self._sign = None
        raise TendaError("The router kept ending the session")

    # -- what the integration uses -------------------------------------------
    async def fetch(self) -> Mesh:
        """Read the whole mesh."""
        async with self._lock:
            return parse(await self._call("GET", "getModules", MODULES))

    async def _save(self, payload: dict[str, Any]) -> None:
        answer = await self._call("POST", "setModules", list(payload), payload)
        if _int(answer.get("errCode")) not in (0, 100):
            raise TendaError(f"The router didn't save that (code {answer.get('errCode')})")

    async def change_reservations(self, change) -> Mesh:
        """Read the list fresh, apply one change, save it and check it took."""
        async with self._lock:
            before = parse(await self._call("GET", "getModules", MODULES))
            if before.reservations is None:  # saving replaces the whole list, so never guess it
                raise TendaError("The router didn't send its reservation list, so nothing was changed")
            wanted = change(before)
            await self._save({"staticIPList": wanted})
            after = parse(await self._call("GET", "getModules", MODULES))
        if after.reservations is None or _key(after.reservations) != _key(wanted):
            raise TendaError("The router's list doesn't match what was saved. Check it in the Tenda app")
        return after

    async def restart(self, node: Node) -> None:
        """Restart one router."""
        if not (node.sn and node.mac and node.ip):
            raise TendaRequestError(f"Not enough is known about {node.name} to restart only that one")
        async with self._lock:
            await self._save({"systemReboot": {"sn": node.sn, "mac": node.mac, "ip": node.ip}})
