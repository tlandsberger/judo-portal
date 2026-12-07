"""Datumsfelder: Obergrenze, damit Chrome das Jahr bei vier Stellen hält (Issue #105)."""

from portal.events.forms import DateTimeInput
from portal.members.forms import DateInput


def test_date_inputs_limit_year_to_four_digits():
    assert 'max="9999-12-31"' in DateInput().render("d", None)
    assert 'max="9999-12-31T23:59"' in DateTimeInput().render("dt", None)
    assert 'max="2030-01-01"' in DateInput(attrs={"max": "2030-01-01"}).render("d", None)
