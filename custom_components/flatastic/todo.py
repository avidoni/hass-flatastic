# todo.py

import logging
from datetime import datetime

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import async_get_coordinator

PLATFORM_SCHEMA = vol.Schema({
    vol.Required(CONF_API_KEY): cv.string,
}, extra=vol.ALLOW_EXTRA)

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    coordinator = await async_get_coordinator(hass, config[CONF_API_KEY])
    async_add_entities([FlatasticShoppingListEntity(coordinator)])


class FlatasticShoppingListEntity(CoordinatorEntity, TodoListEntity):
    _attr_name = "Flatastic Shopping List"
    _attr_unique_id = "flatastic_shopping_list"
    _attr_icon = "mdi:cart"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
    )

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_todo_items = self._build_items()

    def _build_items(self):
        items = []
        for item in self.coordinator.fetcher.get_shopping_list(include_data=True):
            summary = item.get("itemName", "")
            if not summary:
                _LOGGER.debug("Skipping item with empty summary: %s", item)
                continue
            bought = str(item.get("bought", 1)) not in ("0", "False", "false")
            items.append(
                TodoItem(
                    summary=summary,
                    uid=str(item["id"]),
                    status=TodoItemStatus.COMPLETED if bought else TodoItemStatus.NEEDS_ACTION,
                )
            )
        return items

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_todo_items = self._build_items()
        super()._handle_coordinator_update()

    async def async_create_todo_item(self, item: TodoItem) -> None:
        new_item = {
            "name": item.summary,
            "amount": "1",
            "priority": 3,
            "bought": 0,
            "date": int(datetime.now().timestamp()),
        }
        await self.coordinator.fetcher.add_shopping_item(new_item)
        await self.coordinator.async_refresh()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        current = next((i for i in self._attr_todo_items or [] if i.uid == item.uid), None)
        if current is None:
            _LOGGER.warning("Shopping item %s not found", item.uid)
            return
        if item.summary != current.summary:
            _LOGGER.warning("Renaming Flatastic shopping items is not supported")
        # The API only offers a toggle, so only call it when the status really
        # changed; otherwise e.g. editing an item would flip its bought state.
        if item.status is not None and item.status != current.status:
            if await self.coordinator.fetcher.toggle_shopping_item(item.uid) is None:
                _LOGGER.error("Failed to toggle shopping item with ID %s", item.uid)
        await self.coordinator.async_refresh()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        for uid in uids:
            await self.coordinator.fetcher.delete_shopping_item(uid)
        await self.coordinator.async_refresh()
