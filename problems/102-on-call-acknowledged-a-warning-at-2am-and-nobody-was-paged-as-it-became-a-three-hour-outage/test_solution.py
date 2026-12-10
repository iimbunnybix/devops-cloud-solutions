import unittest
from datetime import datetime, timedelta

from solution import PRIMARY, SECONDARY, Incident, NaiveIncident

START = datetime(2026, 12, 10, 2, 0)
ONE_MINUTE = timedelta(minutes=1)


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 10, hour, minute)


def incident_severity(now: datetime) -> str:
    """The night of the outage: warning, then critical from 02:40, over at 05:10."""
    if now < at(2, 40):
        return "warning"
    if now < at(5, 10):
        return "critical"
    return "resolved"


def replay(incident, ack_times: list[datetime], end: datetime = at(5, 15)) -> list:
    """Tick every minute; acknowledge at the given times; return the pages."""
    now = START
    while now <= end:
        severity = incident_severity(now)
        incident.tick(now, severity)
        if now in ack_times:
            if isinstance(incident, NaiveIncident):
                incident.acknowledge(now)
            else:
                incident.acknowledge(now, severity)
        now += ONE_MINUTE
    return incident.pages


def summary(pages: list) -> list[tuple[str, str, str]]:
    return [(page.at.strftime("%H:%M"), page.recipient, page.reason) for page in pages]


class ReproduceProblem(unittest.TestCase):
    def test_one_ack_silences_a_three_hour_outage(self):
        pages = replay(NaiveIncident(), ack_times=[at(2, 4)])
        self.assertEqual(summary(pages), [("02:00", PRIMARY, "triggered")])


class FixIncident(unittest.TestCase):
    def test_expired_ack_re_pages_and_then_escalates(self):
        pages = replay(Incident(), ack_times=[at(2, 4)])
        self.assertEqual(summary(pages), [
            ("02:00", PRIMARY, "triggered"),
            ("02:34", PRIMARY, "acknowledgement expired"),
            ("02:49", SECONDARY, "primary did not acknowledge"),
        ])

    def test_severity_rise_breaks_a_fresh_ack(self):
        pages = replay(Incident(), ack_times=[at(2, 4), at(2, 30)], end=at(2, 45))
        self.assertIn(("02:40", PRIMARY, "severity rose to critical"), summary(pages))

    def test_renewing_the_ack_keeps_the_engineer_in_charge_without_extra_pages(self):
        acks = [at(2, 4), at(2, 30), at(2, 41), at(3, 5), at(3, 30), at(3, 55), at(4, 20), at(4, 45)]
        pages = replay(Incident(), ack_times=acks)
        self.assertEqual(summary(pages), [
            ("02:00", PRIMARY, "triggered"),
            ("02:40", PRIMARY, "severity rose to critical"),
        ])

    def test_unacknowledged_page_escalates_once(self):
        pages = replay(Incident(), ack_times=[], end=at(3, 30))
        self.assertEqual(summary(pages), [
            ("02:00", PRIMARY, "triggered"),
            ("02:15", SECONDARY, "primary did not acknowledge"),
        ])

    def test_resolved_incident_pages_again_when_it_returns(self):
        incident = Incident()
        incident.tick(at(2, 0), "warning")
        incident.acknowledge(at(2, 1), "warning")
        incident.tick(at(2, 5), "resolved")
        incident.tick(at(2, 6), "warning")
        self.assertEqual([page.reason for page in incident.pages], ["triggered", "triggered"])

    def test_severity_drop_does_not_page(self):
        incident = Incident()
        incident.tick(at(2, 0), "critical")
        incident.acknowledge(at(2, 1), "critical")
        incident.tick(at(2, 2), "warning")
        self.assertEqual(len(incident.pages), 1)


if __name__ == "__main__":
    unittest.main()
