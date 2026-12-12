import pytest

from collections_app.dialer import can_call


@pytest.mark.parametrize("hhmm, allowed", [
    ("07:59", False), ("08:00", True), ("12:30", True), ("18:59", True), ("19:00", False), ("19:30", False),
])
def test_calling_window(hhmm, allowed):
    assert can_call(hhmm)["allowed"] is allowed
