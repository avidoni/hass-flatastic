"""Shared fixtures: fake Flatastic API responses."""
import time

import pytest

from custom_components.flatastic.flatastic_api import BASE_URL

DAY = 86400


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def make_data():
    now = int(time.time())
    return {
        "/wg": {
            "id": 42,
            "name": "Test WG",
            "currency": "€",
            "flatmates": [
                {"id": 1, "firstName": "Anna", "chorePoints": "10"},
                {"id": 2, "firstName": "Ben", "chorePoints": "5"},
            ],
        },
        "/chores": [
            {"id": 10, "title": "Kitchen", "currentUser": 1, "rotationTime": 7 * DAY,
             "lastDoneDate": now - 8 * DAY, "points": 3},
            {"id": 11, "title": "Plants", "currentUser": 2, "rotationTime": -1,
             "lastDoneDate": 0, "points": 1},
        ],
        "/cashflow": [
            {"id": 5, "name": "Pizza", "paidBy": 1, "totalSum": "20.00", "date": now - DAY},
        ],
        "/cashflow/statistics": [{"id": 1, "balance": "12.5"}, {"id": 2, "balance": -12.5}],
        "/shoppinglist": [
            {"id": 100, "itemName": "Milk", "bought": 0},
            {"id": 101, "itemName": "Eggs", "bought": 1},
        ],
    }


@pytest.fixture
def api_data():
    return make_data()


@pytest.fixture
def mock_api(aioclient_mock, api_data):
    """Serve api_data; call mock_api() again after changing api_data."""

    def register():
        aioclient_mock.clear_requests()
        for path, payload in api_data.items():
            aioclient_mock.get(BASE_URL + path, json=payload)
        aioclient_mock.get(BASE_URL + "/shoppinglist/toggle_item", json={"success": True})
        aioclient_mock.post(BASE_URL + "/shoppinglist", json={"id": 102})
        aioclient_mock.delete(BASE_URL + "/shoppinglist/item/100", status=200)

    register()
    return register
