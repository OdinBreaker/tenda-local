"""Shared parts of the entities."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Node
from .const import DOMAIN
from .coordinator import TendaCoordinator, TendaEntry


class MeshEntity(CoordinatorEntity[TendaCoordinator]):
    """Something about the mesh as a whole."""

    _attr_has_entity_name = True

    def __init__(self, entry: TendaEntry, key: str) -> None:
        super().__init__(entry.runtime_data)
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Whole network", manufacturer="Tenda"
        )


class NodeEntity(CoordinatorEntity[TendaCoordinator]):
    """Something about one router."""

    _attr_has_entity_name = True

    def __init__(self, entry: TendaEntry, sn: str, key: str) -> None:
        super().__init__(entry.runtime_data)
        self._sn = sn
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{sn}_{key}"
        node = entry.runtime_data.data.nodes[sn]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, sn)},
            name=f"Router {node.name}",
            manufacturer="Tenda",
            serial_number=sn,
            via_device=(DOMAIN, entry.entry_id),
        )

    @property
    def node(self) -> Node | None:
        """The router, if the mesh still lists it."""
        return self.coordinator.data.nodes.get(self._sn)


def add_for_new_nodes(entry: TendaEntry, add: Callable, make: Callable[[str], list]) -> None:
    """Create entities for every router now, and for any added later."""
    seen: set[str] = set()

    def check() -> None:
        new = set(entry.runtime_data.data.nodes) - seen
        seen.update(new)
        if new:
            add([e for sn in sorted(new) for e in make(sn)])

    check()
    entry.async_on_unload(entry.runtime_data.async_add_listener(check))
