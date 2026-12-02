# todo.py

import logging
import uuid
from datetime import date, datetime, timedelta

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .flatastic_api import FlatasticDataFetcher
import voluptuous as vol
from homeassistant.components.todo import DOMAIN as TODO_DOMAIN
from homeassistant.const import CONF_API_KEY
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv


PLATFORM_SCHEMA = vol.Schema({
    vol.Required(CONF_API_KEY): cv.string,
}, extra=vol.ALLOW_EXTRA)

_LOGGER = logging.getLogger(__name__)

# Show chores that are overdue or due within this many days
DUE_DAYS_AHEAD = 2


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    api_key = config.get("api_key")
    session = async_get_clientsession(hass)
    fetcher = FlatasticDataFetcher(api_key, session)

    try:
        await fetcher.update_all(force=True)
        entities = [
            FlatasticShoppingListEntity(fetcher),
            FlatasticChoreListEntity(fetcher, None),
        ]
        for user in fetcher.users:
            entities.append(FlatasticChoreListEntity(fetcher, user))
        async_add_entities(entities, True)
    except Exception as e:
        _LOGGER.error("Error setting up flatastic todo: %s", e)


class FlatasticChoreListEntity(TodoListEntity):
    """Read-only to-do list with the chores that are due (all or per flatmate)."""

    def __init__(self, data_fetcher, user):
        self._data_fetcher = data_fetcher
        self._user_id = str(user["id"]) if user else None
        if user:
            self._attr_name = f"Flatastic Aufgaben {user['firstName']}"
            self._attr_unique_id = f"flatastic_chores_{user['id']}"
            self._attr_icon = "mdi:account-check"
        else:
            self._attr_name = "Flatastic Aufgaben"
            self._attr_unique_id = "flatastic_chores_all"
            self._attr_icon = "mdi:broom"
        # Checking an item off marks the chore as done in Flatastic
        self._attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM
        self._attr_todo_items = []

    async def async_update(self):
        await self._data_fetcher.update_all()
        horizon = date.today() + timedelta(days=DUE_DAYS_AHEAD)
        items = []
        for task in self._data_fetcher.tasks:
            rotation_time = int(task.get("rotationTime", 0) or 0)
            if rotation_time <= 0:  # "if needed" chores have no due date
                continue
            assignee_id = str(task.get("currentUser"))
            if self._user_id and assignee_id != self._user_id:
                continue
            due = datetime.fromtimestamp(
                int(task.get("lastDoneDate", 0) or 0) + rotation_time
            ).date()
            if due > horizon:
                continue
            user = self._data_fetcher.get_user_by_id(assignee_id)
            person = user.get("firstName") if user else "Unbekannt"
            title = task.get("title", "?")
            items.append(
                TodoItem(
                    summary=title if self._user_id else f"{title} ({person})",
                    uid=str(task.get("id")),
                    status=TodoItemStatus.NEEDS_ACTION,
                    due=due,
                    description=f"{person} · {int(task.get('points', 0) or 0)} Punkte",
                )
            )
        items.sort(key=lambda i: i.due)
        self._attr_todo_items = items

    async def async_get_todo_items(self) -> list[TodoItem]:
        return self._attr_todo_items or []

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Checking an item off marks the chore as done in Flatastic."""
        if item.status == TodoItemStatus.COMPLETED:
            if not await self._data_fetcher.complete_chore(item.uid):
                raise HomeAssistantError(
                    f"Flatastic: Aufgabe {item.summary} konnte nicht erledigt werden"
                )
        # Other edits (or un-checking) are not supported; the refresh restores the list
        await self._data_fetcher.update_all(force=True)
        await self.async_update()
        self.async_write_ha_state()

class FlatasticShoppingListEntity(TodoListEntity):
    def __init__(self, data_fetcher):
        self._data_fetcher = data_fetcher
        self._attr_name = "Flatastic Shopping List"
        self._attr_unique_id = "flatastic_shopping_list"
        self._attr_icon = "mdi:cart"
        self._attr_has_entity_name = True
        self._attr_supported_features = (
            TodoListEntityFeature.CREATE_TODO_ITEM |
            TodoListEntityFeature.DELETE_TODO_ITEM |
            TodoListEntityFeature.UPDATE_TODO_ITEM
        )
        self._attr_todo_items = []

    @property
    def state(self):
        if self._attr_todo_items is None:
            return "unknown"
        return f"{len(self._attr_todo_items)} items"
    

    async def async_update(self, force=False):
        await self._data_fetcher.update_all(force=force)
        raw_items = self._data_fetcher.get_shopping_list(include_data=True)

        items = []
        for item in raw_items:
            uid = str(item["id"])
            summary = item.get("itemName", "")
            if not summary:
                _LOGGER.warning("Skipping item with empty summary: %s", item)
                continue
            
            status = "needs_action" if item.get("bought", 1) == 0 else "completed"
            items.append(TodoItem(summary=summary, uid=uid, status=status))

        self._attr_todo_items = items

    async def async_get_todo_items(self) -> list[TodoItem]:
        return self._attr_todo_items or []
    
    async def async_create_todo_item(self, item: TodoItem) -> str:
        new_item = {
            "name": item.summary,
            "amount": "1",
            "priority": 3,
            "bought": 0,
            "date": int(datetime.now().timestamp()),
        }

        created = await self._data_fetcher.add_shopping_item(new_item)

        await self.async_update(force=True)
        self.async_write_ha_state()

        return str(created.get("id")) if created else str(uuid.uuid4())

    async def async_update_todo_item(self, item: TodoItem):
        result = await self._data_fetcher.toggle_shopping_item(item.uid)
        if result is None:
            _LOGGER.error(f"Failed to toggle shopping item with ID {item.uid}")
            return

        await self.async_update(force=True)
        self.async_write_ha_state()



    async def async_delete_todo_item(self, uid: str):
        await self._data_fetcher.delete_shopping_item(uid)
        await self.async_update(force=True)
        self.async_write_ha_state()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete todo items by their UID."""
        for uid in uids:
            try:
                await self.async_delete_todo_item(uid)
            except Exception as e:
                _LOGGER.error("Failed to delete shopping item ID %s: %s", uid, e)

        # Refresh list
        await self.async_update(force=True)
        self.async_write_ha_state()

    