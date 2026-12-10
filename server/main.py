from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timedelta
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders

app = FastAPI(title="Factory Inventory Management System")

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str
    # Restocking fields; defaulted so older data without them still validates
    category: Optional[str] = None
    unit_cost: float = 0.0
    current_stock: int = 0

class RestockRecommendation(BaseModel):
    sku: str
    name: str
    category: Optional[str] = None
    shortfall: int
    unit_cost: float
    recommended_quantity: int
    line_total: float
    lead_time_days: int

class RestockRecommendationResponse(BaseModel):
    budget: float
    items: List[RestockRecommendation]
    total_cost: float
    remaining_budget: float

class RestockOrderItem(BaseModel):
    sku: str
    quantity: int = Field(gt=0)

class RestockOrderRequest(BaseModel):
    items: List[RestockOrderItem] = Field(min_length=1)

class SubmittedOrder(BaseModel):
    id: str
    order_number: str
    items: List[dict]
    total_value: float
    order_date: str
    lead_time_days: int
    expected_delivery: str
    status: str

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    notes: Optional[str] = None

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        has_po = any(po["backlog_item_id"] == item["id"] for po in purchase_orders)
        item_dict["has_purchase_order"] = has_po
        result.append(item_dict)
    return result

# Restocking
# Demo assumption: supplier lead times by category (days). Unknown categories use the default.
CATEGORY_LEAD_TIME_DAYS = {
    "Actuators": 21,
    "Circuit Boards": 10,
    "Controllers": 14,
    "Power Supplies": 12,
    "Sensors": 7,
}
DEFAULT_LEAD_TIME_DAYS = 14

# Orders placed via the Restocking tab. In-memory only, reset on restart.
submitted_orders: list = []

def lead_time_for(category: Optional[str]) -> int:
    return CATEGORY_LEAD_TIME_DAYS.get(category or "", DEFAULT_LEAD_TIME_DAYS)

@app.get("/api/restocking/recommendations", response_model=RestockRecommendationResponse)
def get_restock_recommendations(budget: float = Query(..., ge=0)):
    """Recommend restock quantities from the demand forecast within a budget"""
    # Greedy fill: items with the largest shortfall (forecast demand minus stock) get budget first,
    # each capped at its shortfall and at what the remaining budget can afford. Items with no
    # shortfall or no price are skipped. This is a heuristic, not an optimal knapsack solution.
    candidates = []
    for f in demand_forecasts:
        shortfall = f["forecasted_demand"] - f.get("current_stock", 0)
        if shortfall > 0 and f.get("unit_cost", 0) > 0:
            candidates.append((shortfall, f))
    candidates.sort(key=lambda c: c[0], reverse=True)

    remaining = budget
    items = []
    for shortfall, f in candidates:
        qty = min(shortfall, int(remaining // f["unit_cost"]))
        if qty <= 0:
            continue
        line_total = round(qty * f["unit_cost"], 2)
        remaining = round(remaining - line_total, 2)
        items.append({
            "sku": f["item_sku"],
            "name": f["item_name"],
            "category": f.get("category"),
            "shortfall": shortfall,
            "unit_cost": f["unit_cost"],
            "recommended_quantity": qty,
            "line_total": line_total,
            "lead_time_days": lead_time_for(f.get("category")),
        })

    total_cost = round(sum(i["line_total"] for i in items), 2)
    return {"budget": budget, "items": items, "total_cost": total_cost, "remaining_budget": round(budget - total_cost, 2)}

@app.post("/api/restocking/orders", response_model=SubmittedOrder, status_code=201)
def create_restock_order(request: RestockOrderRequest):
    """Submit a restocking order"""
    forecasts = {f["item_sku"]: f for f in demand_forecasts}
    order_items = []
    for item in request.items:
        forecast = forecasts.get(item.sku)
        if not forecast:
            raise HTTPException(status_code=404, detail=f"SKU {item.sku} not found in demand forecast")
        order_items.append({
            "sku": item.sku,
            "name": forecast["item_name"],
            "quantity": item.quantity,
            "unit_price": forecast["unit_cost"],
            "category": forecast.get("category"),
            "lead_time_days": lead_time_for(forecast.get("category")),
        })

    # The order arrives when its slowest item does
    lead_time_days = max(i["lead_time_days"] for i in order_items)
    now = datetime.now()
    order = {
        "id": f"SO-{len(submitted_orders) + 1}",
        "order_number": f"RST-{now.year}-{len(submitted_orders) + 1:04d}",
        "items": order_items,
        "total_value": round(sum(i["quantity"] * i["unit_price"] for i in order_items), 2),
        "order_date": now.isoformat(timespec="seconds"),
        "lead_time_days": lead_time_days,
        "expected_delivery": (now + timedelta(days=lead_time_days)).isoformat(timespec="seconds"),
        "status": "Submitted",
    }
    submitted_orders.append(order)
    return order

@app.get("/api/restocking/orders", response_model=List[SubmittedOrder])
def get_submitted_orders():
    """Get submitted restocking orders, newest first"""
    return list(reversed(submitted_orders))

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

def filter_report_orders(warehouse: Optional[str], category: Optional[str],
                         status: Optional[str], month: Optional[str]) -> list:
    """Orders for the report endpoints, narrowed by the same global filters as /api/orders"""
    filtered = apply_filters(orders, warehouse, category, status)
    return filter_by_month(filtered, month)

def quarter_of(order_date: str) -> Optional[str]:
    """Map an ISO order_date (YYYY-MM-DD...) to a 'Q<n>-<year>' label, or None if it is malformed"""
    # Parse the YYYY-MM prefix instead of substring-matching month strings, so a malformed or
    # missing date is skipped rather than silently landing in the wrong quarter
    try:
        year, month = int(order_date[:4]), int(order_date[5:7])
    except (ValueError, TypeError):
        return None
    if not 1 <= month <= 12:
        return None
    return f"Q{(month - 1) // 3 + 1}-{year}"

@app.get("/api/reports/quarterly")
def get_quarterly_reports(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get quarterly performance reports with optional filtering"""
    quarters = {}

    for order in filter_report_orders(warehouse, category, status, month):
        quarter = quarter_of(order.get('order_date') or '')
        if quarter is None:
            continue

        if quarter not in quarters:
            quarters[quarter] = {
                'quarter': quarter,
                'total_orders': 0,
                'total_revenue': 0,
                'delivered_orders': 0,
                'avg_order_value': 0,
                'fulfillment_rate': 0
            }

        quarters[quarter]['total_orders'] += 1
        quarters[quarter]['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            quarters[quarter]['delivered_orders'] += 1

    # Calculate averages and fulfillment rate
    result = []
    for data in quarters.values():
        data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
        data['fulfillment_rate'] = round((data['delivered_orders'] / data['total_orders']) * 100, 1)
        result.append(data)

    # Sort by year, then quarter ('Q1-2025' sorts by quarter first as a string, which breaks across years)
    result.sort(key=lambda x: (x['quarter'].split('-')[1], x['quarter']))
    return result

@app.get("/api/reports/monthly-trends")
def get_monthly_trends(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get month-over-month trends with optional filtering"""
    months = {}

    for order in filter_report_orders(warehouse, category, status, month):
        order_date = order.get('order_date', '')
        if not order_date:
            continue

        # Extract month (format: YYYY-MM-DD)
        order_month = order_date[:7]  # Gets YYYY-MM

        if order_month not in months:
            months[order_month] = {
                'month': order_month,
                'order_count': 0,
                'revenue': 0,
                'delivered_count': 0
            }

        months[order_month]['order_count'] += 1
        months[order_month]['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            months[order_month]['delivered_count'] += 1

    # Convert to list and sort
    result = list(months.values())
    result.sort(key=lambda x: x['month'])
    return result

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
