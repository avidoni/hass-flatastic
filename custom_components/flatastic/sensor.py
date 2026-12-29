# sensor.py

import logging

import homeassistant.helpers.config_validation as cv
import homeassistant.util.dt as dt_util
import voluptuous as vol
from homeassistant.components.sensor import PLATFORM_SCHEMA as SENSOR_PLATFORM_SCHEMA
from homeassistant.components.sensor import SensorEntity
from homeassistant.const import CONF_API_KEY
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import async_get_coordinator

PLATFORM_SCHEMA = SENSOR_PLATFORM_SCHEMA.extend({vol.Required(CONF_API_KEY): cv.string})

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    coordinator = await async_get_coordinator(hass, config[CONF_API_KEY])
    fetcher = coordinator.fetcher

    sensors = [FlatasticUserSensor(coordinator, user) for user in fetcher.users]
    sensors += [FlatasticTaskSensor(coordinator, task) for task in fetcher.tasks]
    sensors.append(FlatasticGenericSensor(coordinator, "Recent Cashflow", fetcher.get_recent_cashflow))

    async_add_entities(sensors)


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _is_overdue(task, now_ts):
    rotation_time = int(task.get("rotationTime", 0) or 0)
    if rotation_time == -1:
        return False
    last_done = int(task.get("lastDoneDate", 0) or 0)
    return now_ts > last_done + rotation_time


class FlatasticUserSensor(CoordinatorEntity, SensorEntity):
    _attr_icon = "mdi:account"

    def __init__(self, coordinator, user_data):
        super().__init__(coordinator)
        self._user_id = str(user_data["id"])
        self._attr_name = f"Flatastic User {user_data['firstName']}"
        self._attr_unique_id = f"flatastic_user_{self._user_id}"

    @property
    def _user(self):
        # Always read the latest data, not the snapshot from setup time.
        return self.coordinator.fetcher.get_user_by_id(self._user_id)

    @property
    def available(self):
        return super().available and self._user is not None

    def _user_tasks(self):
        return [
            t for t in self.coordinator.fetcher.tasks
            if str(t.get("currentUser")) == self._user_id
        ]

    @property
    def native_value(self):
        now_ts = dt_util.utcnow().timestamp()
        overdue_count = sum(1 for t in self._user_tasks() if _is_overdue(t, now_ts))

        if overdue_count == 0:
            return "No overdue tasks"
        if overdue_count == 1:
            return "1 overdue task"
        return f"{overdue_count} overdue tasks"

    @property
    def extra_state_attributes(self):
        fetcher = self.coordinator.fetcher
        currency = fetcher.currency
        user = self._user or {}

        user_paid_flows = [f for f in fetcher.cashflow if str(f.get("paidBy")) == self._user_id]
        recent_flows = sorted(user_paid_flows, key=lambda f: int(f.get("date", 0) or 0), reverse=True)[:3]
        flow_info = [f"{f.get('name')}: {f.get('totalSum')} {currency}" for f in recent_flows]

        balance_entry = next((s for s in fetcher.statistics if str(s.get("id")) == self._user_id), {})
        balance = _to_float(balance_entry.get("balance", 0.0))

        return {
            "chore_points": user.get("chorePoints", 0),
            "balance": f"{balance:.2f} {currency}",
            "assigned_tasks": [t.get("title") for t in self._user_tasks()],
            "recent_cashflow": flow_info,
        }


class FlatasticTaskSensor(CoordinatorEntity, SensorEntity):
    _attr_icon = "mdi:clipboard-check"

    def __init__(self, coordinator, task_data):
        super().__init__(coordinator)
        self._task_id = str(task_data["id"])
        self._attr_name = f"Flatastic {task_data.get('title', 'Unknown')}"
        self._attr_unique_id = f"flatastic_task_{self._task_id}"

    @property
    def _task(self):
        # Look the chore up by ID on every read so completions, rotations and
        # point changes from the latest poll are reflected (issue #2).
        return self.coordinator.fetcher.get_task_by_id(self._task_id)

    @property
    def available(self):
        return super().available and self._task is not None

    @property
    def native_value(self):
        task = self._task
        if task is None:
            return None
        if int(task.get("rotationTime", 0) or 0) == -1:
            return "If needed"
        return "Overdue" if _is_overdue(task, dt_util.utcnow().timestamp()) else "Upcoming"

    @property
    def extra_state_attributes(self):
        task = self._task
        if task is None:
            return {}

        user = self.coordinator.fetcher.get_user_by_id(task.get("currentUser"))
        rotation_time = int(task.get("rotationTime", 0) or 0)
        attributes = {
            "title": task.get("title"),
            "next_person": user.get("firstName") if user else "Unknown",
            "overdue": False,
            "periodicity_days": None,
            "points": int(task.get("points", 0) or 0),
        }

        if rotation_time != -1:
            last_done = int(task.get("lastDoneDate", 0) or 0)
            due_date = dt_util.as_local(dt_util.utc_from_timestamp(last_done + rotation_time))
            attributes.update(
                due_date=due_date.isoformat(),
                overdue=_is_overdue(task, dt_util.utcnow().timestamp()),
                periodicity_days=round(rotation_time / 86400, 2) if rotation_time > 0 else None,
            )
        return attributes


class FlatasticGenericSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, name, data_getter):
        super().__init__(coordinator)
        self._attr_name = f"Flatastic {name}"
        self._attr_unique_id = f"flatastic_generic_{self._attr_name.lower().replace(' ', '_')}"
        self._getter = data_getter

    @property
    def native_value(self):
        data = self._getter()
        return str(len(data)) if isinstance(data, list) else "ok"

    @property
    def extra_state_attributes(self):
        return {"items": self._getter()}
