from collections_app.dashboard import total_collected


def test_total_for_a_day_with_successful_payments():
    assert total_collected("2026-12-06") == {"date": "2026-12-06", "total_collected": 1500, "payment_count": 2}


def test_day_without_payments_is_zero():
    assert total_collected("2026-11-30")["total_collected"] == 0
