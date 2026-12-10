"""
Tests for restocking API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_submitted_orders():
    """Submitted orders are module-level state; clear them so tests stay independent."""
    main.submitted_orders.clear()
    yield
    main.submitted_orders.clear()


class TestRestockRecommendations:
    """Test suite for the restocking recommendations endpoint."""

    def test_recommendations_structure(self, client):
        """Test the response shape for a normal budget."""
        response = client.get("/api/restocking/recommendations?budget=10000")
        assert response.status_code == 200

        data = response.json()
        assert data["budget"] == 10000
        assert isinstance(data["items"], list)
        assert len(data["items"]) > 0
        for item in data["items"]:
            for field in ["sku", "name", "category", "shortfall", "unit_cost",
                          "recommended_quantity", "line_total", "lead_time_days"]:
                assert field in item

    def test_recommendations_never_exceed_budget(self, client):
        """Test that total cost stays within the budget at several budget levels."""
        for budget in [0, 50, 1000, 10000, 50000, 1000000]:
            data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
            assert data["total_cost"] <= budget
            assert abs(data["total_cost"] + data["remaining_budget"] - budget) < 0.01

    def test_zero_budget_returns_nothing(self, client):
        """Test that a zero budget recommends no items."""
        data = client.get("/api/restocking/recommendations?budget=0").json()
        assert data["items"] == []
        assert data["total_cost"] == 0

    def test_quantity_capped_at_shortfall(self, client):
        """Test that no item is recommended beyond its shortfall."""
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        for item in data["items"]:
            assert 0 < item["recommended_quantity"] <= item["shortfall"]

    def test_items_ordered_by_shortfall(self, client):
        """Test that items are ranked by shortfall, largest first."""
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        shortfalls = [item["shortfall"] for item in data["items"]]
        assert shortfalls == sorted(shortfalls, reverse=True)

    def test_items_without_shortfall_are_skipped(self, client):
        """Test that decreasing-demand items already covered by stock are not recommended."""
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        skus = [item["sku"] for item in data["items"]]
        assert "MTR-304" not in skus

    def test_higher_budget_never_reduces_spend(self, client):
        """Test that a larger budget buys at least as much as a smaller one."""
        low = client.get("/api/restocking/recommendations?budget=2000").json()
        high = client.get("/api/restocking/recommendations?budget=20000").json()
        assert high["total_cost"] >= low["total_cost"]

    def test_negative_budget_rejected(self, client):
        """Test that a negative budget fails validation."""
        response = client.get("/api/restocking/recommendations?budget=-1")
        assert response.status_code == 422

    def test_missing_budget_rejected(self, client):
        """Test that budget is required."""
        response = client.get("/api/restocking/recommendations")
        assert response.status_code == 422


class TestRestockOrders:
    """Test suite for submitting and listing restocking orders."""

    def test_create_order(self, client):
        """Test submitting a valid order."""
        payload = {"items": [{"sku": "WDG-001", "quantity": 10}]}
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert len(order["items"]) == 1
        assert abs(order["total_value"] - 10 * 45.0) < 0.01

    def test_order_lead_time_is_longest_item(self, client):
        """Test that order lead time is the max across its items."""
        # WDG-001 is Actuators (21 days); FLT-405 is Sensors (7 days)
        payload = {"items": [
            {"sku": "FLT-405", "quantity": 5},
            {"sku": "WDG-001", "quantity": 5},
        ]}
        order = client.post("/api/restocking/orders", json=payload).json()
        item_lead_times = [i["lead_time_days"] for i in order["items"]]
        assert order["lead_time_days"] == max(item_lead_times) == 21

    def test_expected_delivery_after_order_date(self, client):
        """Test that expected delivery follows the order date by the lead time."""
        from datetime import datetime
        order = client.post("/api/restocking/orders",
                            json={"items": [{"sku": "FLT-405", "quantity": 1}]}).json()
        delta = datetime.fromisoformat(order["expected_delivery"]) - datetime.fromisoformat(order["order_date"])
        assert delta.days == order["lead_time_days"]

    def test_created_order_appears_in_list(self, client):
        """Test that a submitted order is returned by the list endpoint."""
        created = client.post("/api/restocking/orders",
                              json={"items": [{"sku": "WDG-001", "quantity": 2}]}).json()
        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == [created["id"]]

    def test_orders_listed_newest_first(self, client):
        """Test that the list is ordered newest first."""
        first = client.post("/api/restocking/orders",
                            json={"items": [{"sku": "WDG-001", "quantity": 1}]}).json()
        second = client.post("/api/restocking/orders",
                             json={"items": [{"sku": "WDG-001", "quantity": 1}]}).json()
        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == [second["id"], first["id"]]

    def test_submitted_orders_not_in_regular_orders(self, client):
        """Test that submitted orders do not leak into the historical orders endpoint."""
        before = len(client.get("/api/orders").json())
        client.post("/api/restocking/orders", json={"items": [{"sku": "WDG-001", "quantity": 1}]})
        assert len(client.get("/api/orders").json()) == before

    def test_unknown_sku_rejected(self, client):
        """Test that an unknown SKU returns 404."""
        response = client.post("/api/restocking/orders",
                               json={"items": [{"sku": "NOPE-999", "quantity": 1}]})
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_rejected(self, client, quantity):
        """Test that zero or negative quantities fail validation."""
        response = client.post("/api/restocking/orders",
                              json={"items": [{"sku": "WDG-001", "quantity": quantity}]})
        assert response.status_code == 422

    def test_empty_order_rejected(self, client):
        """Test that an order with no items fails validation."""
        response = client.post("/api/restocking/orders", json={"items": []})
        assert response.status_code == 422
