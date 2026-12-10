"""
Tests for reports API endpoints.
"""
import pytest


class TestReportsEndpoints:
    """Test suite for the quarterly and monthly report endpoints."""

    def test_get_quarterly_reports(self, client):
        """Test getting quarterly reports."""
        response = client.get("/api/reports/quarterly")
        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)
        assert len(data) > 0

        for row in data:
            for field in ["quarter", "total_orders", "total_revenue",
                          "avg_order_value", "fulfillment_rate"]:
                assert field in row, f"Missing field: {field}"
            assert 0 <= row["fulfillment_rate"] <= 100

    def test_get_monthly_trends(self, client):
        """Test getting monthly trends."""
        response = client.get("/api/reports/monthly-trends")
        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)
        assert len(data) > 0

        for row in data:
            for field in ["month", "order_count", "revenue", "delivered_count"]:
                assert field in row, f"Missing field: {field}"

        # Months come back in chronological order
        months = [row["month"] for row in data]
        assert months == sorted(months)

    def test_unfiltered_totals_match_orders(self, client):
        """Test that report totals equal the raw orders totals."""
        orders = client.get("/api/orders").json()
        monthly = client.get("/api/reports/monthly-trends").json()
        quarterly = client.get("/api/reports/quarterly").json()

        assert sum(m["order_count"] for m in monthly) == len(orders)
        assert sum(q["total_orders"] for q in quarterly) == len(orders)
        assert abs(sum(m["revenue"] for m in monthly) - sum(o["total_value"] for o in orders)) < 0.01

    def test_monthly_trends_filter_by_month(self, client):
        """Test that the month filter limits trends to that month."""
        response = client.get("/api/reports/monthly-trends?month=2025-03")
        assert response.status_code == 200

        data = response.json()
        assert len(data) > 0
        for row in data:
            assert row["month"] == "2025-03"

    def test_quarterly_filter_by_month(self, client):
        """Test that the month filter limits quarterly reports to that month's quarter."""
        response = client.get("/api/reports/quarterly?month=2025-03")
        assert response.status_code == 200

        data = response.json()
        assert [row["quarter"] for row in data] == ["Q1-2025"]

    @pytest.mark.parametrize("path", ["/api/reports/quarterly", "/api/reports/monthly-trends"])
    def test_reports_filter_by_warehouse_category_status(self, client, path):
        """Test that report totals match /api/orders for the same combined filters."""
        query = "warehouse=Tokyo&category=Sensors&status=Delivered"
        orders = client.get(f"/api/orders?{query}").json()
        data = client.get(f"{path}?{query}").json()

        count_key = "total_orders" if "quarterly" in path else "order_count"
        assert sum(row[count_key] for row in data) == len(orders)
        revenue_key = "total_revenue" if "quarterly" in path else "revenue"
        assert abs(sum(row[revenue_key] for row in data) - sum(o["total_value"] for o in orders)) < 0.01

    def test_reports_status_filter_changes_fulfillment_rate(self, client):
        """Test that filtering to Delivered orders gives a 100% fulfillment rate."""
        data = client.get("/api/reports/quarterly?status=Delivered").json()
        assert len(data) > 0
        for row in data:
            assert row["fulfillment_rate"] == 100

    @pytest.mark.parametrize("path", ["/api/reports/quarterly", "/api/reports/monthly-trends"])
    def test_reports_no_matching_orders_returns_empty_list(self, client, path):
        """Test that a filter matching nothing returns an empty list, not an error."""
        response = client.get(f"{path}?month=1999-01")
        assert response.status_code == 200
        assert response.json() == []
