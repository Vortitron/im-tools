"""Tell "nothing planned" from "couldn't be read" when fetching a schedule."""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "infomentor"))

from infomentor.client import InfoMentorClient, is_empty_timetable_answer  # noqa: E402

PUPIL_ID = "1234567"
START, END = datetime(2026, 12, 28), datetime(2027, 1, 10)
HTML = (200, "text/html", "<html></html>")
SERVER_ERROR = (500, "text/plain", "HandleUnauthorizedRequest")


def _json(data):
	return (200, "application/json", json.dumps(data))


class FakeResponse:
	def __init__(self, status, content_type, body) -> None:
		self.status, self.headers, self._body = status, {"content-type": content_type}, body

	async def __aenter__(self):
		return self

	async def __aexit__(self, *args):
		return None

	async def json(self):
		return json.loads(self._body)

	async def text(self):
		return self._body


class FakeSession:
	def __init__(self, timetable, registrations) -> None:
		self._timetable, self._registrations = timetable, registrations

	def get(self, url, **kwargs):
		if "gettimetablelist" in url:
			return FakeResponse(*self._timetable)
		if "GetTimeRegistrations" in url:
			return FakeResponse(*self._registrations)
		return FakeResponse(*HTML)  # the modern API and the calendar fallback

	post = get


def _fetch(monkeypatch, timetable, registrations):
	async def no_wait(_seconds):
		return None

	async def switch(_pupil_id):
		return True

	monkeypatch.setattr("infomentor.client.asyncio.sleep", no_wait)
	client = InfoMentorClient(session=FakeSession(timetable, registrations))
	client.auth = SimpleNamespace(authenticated=True, pupil_ids=[PUPIL_ID])
	client.authenticated = True
	client.switch_pupil = switch
	loop = asyncio.new_event_loop()
	try:
		return client, loop.run_until_complete(client.get_schedule(PUPIL_ID, START, END))
	finally:
		loop.close()


def test_holiday_is_answered(monkeypatch) -> None:
	client, days = _fetch(monkeypatch, _json([]), _json({"days": []}))
	assert (client.timetable_answered, client.registrations_answered) == (True, True)
	assert len(days) == 14
	assert not any(day.has_school or day.has_preschool_or_fritids for day in days)


@pytest.mark.parametrize("timetable", [HTML, SERVER_ERROR, _json({"error": "x"})])
def test_failed_timetable_is_not_answered(monkeypatch, timetable) -> None:
	client, _ = _fetch(monkeypatch, timetable, _json({"days": []}))
	assert (client.timetable_answered, client.registrations_answered) == (False, True)


@pytest.mark.parametrize("registrations", [HTML, SERVER_ERROR, (401, "text/plain", ""), _json({"message": "x"})])
def test_failed_registrations_are_not_answered(monkeypatch, registrations) -> None:
	client, _ = _fetch(monkeypatch, _json([]), registrations)
	assert (client.timetable_answered, client.registrations_answered) == (True, False)


def test_lessons_are_answered(monkeypatch) -> None:
	lesson = {"id": 1, "title": "Ma", "startDate": "2027-01-08", "startTime": "08:00", "endTime": "09:00"}
	client, days = _fetch(monkeypatch, _json([lesson]), _json({"days": []}))
	assert client.timetable_answered
	assert [day.date.day for day in days if day.has_school] == [8]


@pytest.mark.parametrize(("data", "empty"), [
	([], True), ({"entries": []}, True), ([{"id": 1}], False), ({}, False), (None, False), ({"error": "x"}, False),
])
def test_empty_timetable_answer(data, empty) -> None:
	assert is_empty_timetable_answer(data) is empty
