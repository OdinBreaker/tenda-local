"""Is each router, and the internet, up?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant

from .coordinator import TendaEntry
from .entity import MeshEntity, NodeEntity, add_for_new_nodes


async def async_setup_entry(hass: HomeAssistant, entry: TendaEntry, async_add_entities) -> None:
    """Add the entities."""
    async_add_entities([Internet(entry, "internet")])
    add_for_new_nodes(entry, async_add_entities, lambda sn: [Online(entry, sn, "online")])


class Internet(MeshEntity, BinarySensorEntity):
    """Whether the main router says it's online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data.internet.lower()
        return None if state == "unknown" else state == "connected"

    @property
    def extra_state_attributes(self):
        return {"router_says": self.coordinator.data.internet}


class Online(NodeEntity, BinarySensorEntity):
    """Whether this router is part of the mesh right now."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self) -> bool:
        return bool(self.node and self.node.online)
