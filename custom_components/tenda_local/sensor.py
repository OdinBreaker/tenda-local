"""Who is connected where, how each router is linked, and the reserved addresses."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant

from .api import Client
from .coordinator import TendaEntry
from .entity import MeshEntity, NodeEntity, add_for_new_nodes


async def async_setup_entry(hass: HomeAssistant, entry: TendaEntry, async_add_entities) -> None:
    """Add the entities."""
    async_add_entities([Total(entry, "devices"), Reservations(entry, "reservations")])
    add_for_new_nodes(
        entry, async_add_entities, lambda sn: [NodeDevices(entry, sn, "devices"), NodeLink(entry, sn, "link")]
    )


def _row(c: Client) -> dict:
    row = {"name": c.name, "ip": c.ip, "mac": c.mac, "band": c.band, "rate_mbps": c.rate, "up": c.up,
           "down": c.down, "signal": c.signal, "connected_seconds": c.seconds, "guest": c.guest or None}
    return {k: v for k, v in row.items() if v is not None}


class Total(MeshEntity, SensorEntity):
    """Devices on the whole mesh."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:devices"

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.clients)


class Reservations(MeshEntity, SensorEntity):
    """Reserved addresses."""

    _attr_icon = "mdi:ip-network"
    _unrecorded_attributes = frozenset({"list"})

    @property
    def native_value(self) -> int | None:
        rows = self.coordinator.data.reservations
        return None if rows is None else len(rows)

    @property
    def extra_state_attributes(self):
        return {"list": self.coordinator.data.reservations}


class NodeDevices(NodeEntity, SensorEntity):
    """Devices on one router."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:access-point"
    _unrecorded_attributes = frozenset({"list"})

    @property
    def native_value(self) -> int | None:
        return len(self.node.clients) if self.node else None

    @property
    def extra_state_attributes(self):
        return {"list": [_row(c) for c in sorted(self.node.clients, key=lambda c: c.name.lower())]} if self.node else {}


class NodeLink(NodeEntity, SensorEntity):
    """How this router reaches the main one: by cable or which Wi-Fi band."""

    _attr_icon = "mdi:transit-connection-variant"

    @property
    def native_value(self) -> str | None:
        if not self.node:
            return None
        return "main" if self.node.main else self.node.link or None

    @property
    def extra_state_attributes(self):
        n = self.node
        if not n:
            return {}
        parent = self.coordinator.data.nodes.get(n.parent) if n.parent else None
        return {"signal": n.signal, "hops": n.hop, "through": parent.name if parent else None, "ip": n.ip}
