from collections_app.payments import payments_on


def refs(day):
    return {p["ref"] for p in payments_on(day)}


def test_explicit_ist_offset_late_evening():
    # Field-app payment recorded at 23:45 IST belongs to the same IST day.
    assert "P4" in refs("2026-12-02")


def test_explicit_ist_offset_early_morning():
    assert "P5" in refs("2026-12-02")


def test_midday_utc_payment():
    assert "P2" in refs("2026-12-02")
