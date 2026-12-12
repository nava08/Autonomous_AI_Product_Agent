from collections_app.payments import payments_on


def total_collected(day: str) -> dict:
    """Total amount collected on an IST calendar day (shown on the supervisor dashboard)."""
    payments = payments_on(day)
    total = sum(p["amount"] for p in payments)
    return {"date": day, "total_collected": total, "payment_count": len(payments)}
