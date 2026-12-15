"""جدول الأسعار وحساب التكلفة (دينار أردني). عدّل الأرقام حسب سوقك."""

PRICES = {
    "crack_repair":       {"unit": "متر طولي", "price": 8},
    "damp_treatment":     {"unit": "م²",       "price": 12},
    "mold_treatment":     {"unit": "م²",       "price": 10},
    "repaint":            {"unit": "م²",       "price": 4},
    "plaster_repair":     {"unit": "م²",       "price": 9},
    "roof_waterproofing": {"unit": "م²",       "price": 15},
    "tile_replace":       {"unit": "م²",       "price": 25},
    "plumbing_repair":    {"unit": "عمل",      "price": 60},
    "electrical_repair":  {"unit": "عمل",      "price": 50},
    "window_door_repair": {"unit": "عمل",      "price": 70},
}

# أقل أجرة للعمل الواحد (نزول عامل + مواد بسيطة). اجعلها 0 لو ما تبيها.
MIN_JOB_COST = 20


def estimate_cost(work_type, quantity) -> dict:
    """يرجع dict فيه التكلفة، أو error إذا المدخلات غير صالحة."""
    item = PRICES.get(work_type)
    if item is None:
        return {"ok": False, "error": f"نوع عمل غير معروف: {work_type}", "valid_types": list(PRICES)}
    try:
        qty = float(quantity)
    except (TypeError, ValueError):
        return {"ok": False, "error": "الكمية يجب أن تكون رقماً"}
    if qty <= 0:
        return {"ok": False, "error": "الكمية يجب أن تكون أكبر من صفر"}
    raw = item["price"] * qty
    total = max(raw, MIN_JOB_COST)
    return {
        "ok": True,
        "work_type": work_type,
        "quantity": qty,
        "unit": item["unit"],
        "unit_price_jod": item["price"],
        "total_jod": round(total, 2),
        "minimum_charge_applied": total > raw,
    }
