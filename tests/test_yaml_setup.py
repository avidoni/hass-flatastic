"""Tests for the YAML-configured 1.x integration."""
import time
from datetime import timedelta

from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.flatastic.flatastic_api import BASE_URL

CONFIG = {"platform": "flatastic", "api_key": "secret"}


async def _setup(hass):
    assert await async_setup_component(hass, "sensor", {"sensor": [CONFIG]})
    assert await async_setup_component(hass, "todo", {"todo": [CONFIG]})
    await hass.async_block_till_done()


async def test_entities_created(hass, mock_api):
    await _setup(hass)

    kitchen = hass.states.get("sensor.flatastic_kitchen")
    assert kitchen.state == "Overdue"
    assert kitchen.attributes["next_person"] == "Anna"
    assert kitchen.attributes["overdue"] is True

    assert hass.states.get("sensor.flatastic_plants").state == "If needed"

    anna = hass.states.get("sensor.flatastic_user_anna")
    assert anna.state == "1 overdue task"
    assert anna.attributes["balance"] == "12.50 €"
    assert anna.attributes["assigned_tasks"] == ["Kitchen"]
    assert hass.states.get("sensor.flatastic_user_ben").state == "No overdue tasks"

    assert hass.states.get("todo.flatastic_shopping_list").state == "1"


async def test_completed_chore_updates_without_restart(hass, mock_api, api_data, aioclient_mock):
    """Issue #2: completing a chore must show up after the next poll."""
    await _setup(hass)
    assert hass.states.get("sensor.flatastic_kitchen").state == "Overdue"

    kitchen = api_data["/chores"][0]
    kitchen["lastDoneDate"] = int(time.time())
    kitchen["currentUser"] = 2
    api_data["/wg"]["flatmates"][0]["chorePoints"] = "13"
    mock_api()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done()

    state = hass.states.get("sensor.flatastic_kitchen")
    assert state.state == "Upcoming"
    assert state.attributes["next_person"] == "Ben"
    anna = hass.states.get("sensor.flatastic_user_anna")
    assert anna.state == "No overdue tasks"
    assert anna.attributes["chore_points"] == "13"

    # Sensors and todo share one poll: 5 endpoints, not 5 per entity.
    assert aioclient_mock.call_count == 5


async def test_api_error_marks_unavailable_then_recovers(hass, mock_api, aioclient_mock):
    await _setup(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(BASE_URL + "/wg", status=500)

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.flatastic_kitchen").state == "unavailable"

    mock_api()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=4))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.flatastic_kitchen").state == "Overdue"


async def test_setup_retries_when_api_down(hass, aioclient_mock):
    aioclient_mock.get(BASE_URL + "/wg", status=500)
    await _setup(hass)
    assert hass.states.get("sensor.flatastic_kitchen") is None


def _toggle_calls(aioclient_mock):
    return [c for c in aioclient_mock.mock_calls if "toggle_item" in str(c[1])]


async def test_todo_rename_does_not_toggle(hass, mock_api, aioclient_mock):
    await _setup(hass)
    await hass.services.async_call(
        "todo", "update_item",
        {"item": "Milk", "rename": "Oat milk"},
        target={"entity_id": "todo.flatastic_shopping_list"},
        blocking=True,
    )
    assert _toggle_calls(aioclient_mock) == []


async def test_todo_status_change_toggles(hass, mock_api, aioclient_mock):
    await _setup(hass)
    await hass.services.async_call(
        "todo", "update_item",
        {"item": "Milk", "status": "completed"},
        target={"entity_id": "todo.flatastic_shopping_list"},
        blocking=True,
    )
    calls = _toggle_calls(aioclient_mock)
    assert len(calls) == 1
    assert "item_id=100" in str(calls[0][1])


async def test_todo_add_and_delete(hass, mock_api, aioclient_mock):
    await _setup(hass)
    await hass.services.async_call(
        "todo", "add_item", {"item": "Bread"},
        target={"entity_id": "todo.flatastic_shopping_list"}, blocking=True,
    )
    await hass.services.async_call(
        "todo", "remove_item", {"item": "Milk"},
        target={"entity_id": "todo.flatastic_shopping_list"}, blocking=True,
    )
    methods = [(c[0], str(c[1])) for c in aioclient_mock.mock_calls]
    assert ("POST", BASE_URL + "/shoppinglist") in methods
    assert ("DELETE", BASE_URL + "/shoppinglist/item/100") in methods


async def test_unexpected_response_is_an_error_not_empty_data(hass, mock_api, api_data):
    """An error object instead of a list must not look like 'no chores'."""
    await _setup(hass)
    api_data["/chores"] = {"error": "something"}
    mock_api()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.flatastic_kitchen").state == "unavailable"
    assert hass.states.get("sensor.flatastic_user_anna").state == "unavailable"
