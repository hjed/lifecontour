"""Unit tests for GeminiDecisionSimilarityAssessor.

The real ``genai.Client`` is driven through an ``httpx.MockTransport`` so the
SDK's own request serialisation, response parsing and retry run unpatched.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest
from google.genai import types

# The SDK raises its Decisions transport errors from this module without a
# public re-export; the assessor never catches them, only the test names them.
from google.genai._interactions_errors import APIStatusError

from app.core.journal.services.title_similarity_assessor import (
    SAME_EVENT_CRITERIA,
    ComparableEvent,
    GeminiDecisionSimilarityAssessor,
    SimilarityAssessmentError,
)

DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
SYDNEY = "Australia/Sydney"

Handler = Callable[[httpx.Request], httpx.Response]


def _event(
    title: str,
    content: str = "",
    start: datetime = datetime(2026, 11, 24, 21, 0, tzinfo=UTC),
    end: datetime = datetime(2026, 11, 24, 22, 0, tzinfo=UTC),
) -> ComparableEvent:
    return ComparableEvent(title=title, content=content, start=start, end=end)


def _noul(value: float) -> dict[str, object]:
    return {"type": "noul", "noul": value, "confidence": value}


class _RecordingTransport:
    """Records every request and answers with the given handler."""

    def __init__(self, handler: Handler) -> None:
        self.requests: list[httpx.Request] = []
        self._handler = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._handler(request)

    def last_body(self) -> dict[str, object]:
        body: dict[str, object] = json.loads(self.requests[-1].content)
        return body


def _assessor(transport: _RecordingTransport) -> GeminiDecisionSimilarityAssessor:
    return GeminiDecisionSimilarityAssessor(
        api_key="test-key",
        model="gemini-decision-1",
        timezone=SYDNEY,
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=10_000,
            retry_options=types.HttpRetryOptions(
                attempts=3, initial_delay=0.01, max_delay=0.02
            ),
            httpx_async_client=httpx.AsyncClient(
                transport=httpx.MockTransport(transport)
            ),
        ),
    )


def _answers(answers: dict[str, object]) -> Handler:
    return lambda _request: httpx.Response(200, json={"answers": answers})


def _questions(body: dict[str, object]) -> dict[str, dict[str, object]]:
    questions = body["questions"]
    assert isinstance(questions, dict)
    return questions


class TestRequestShape:
    """The request sent to the Decisions API."""

    async def test_sends_one_request_with_a_noul_question_per_candidate(
        self,
    ) -> None:
        transport = _RecordingTransport(
            _answers({"c11": _noul(0.9), "c12": _noul(0.1)})
        )

        await _assessor(transport).assess_candidates(
            _event("Morning Ride"),
            {11: _event("Ride to work"), 12: _event("Standup")},
        )

        assert len(transport.requests) == 1
        request = transport.requests[0]
        assert request.method == "POST"
        assert str(request.url).startswith(DECISIONS_URL)
        body = transport.last_body()
        assert body["model"] == "gemini-decision-1"
        questions = _questions(body)
        assert set(questions) == {"c11", "c12"}
        for question in questions.values():
            assert question["type"] == "noul"
            assert question["criteria"] == SAME_EVENT_CRITERIA

    async def test_input_holds_the_incoming_event_in_the_owner_timezone(
        self,
    ) -> None:
        transport = _RecordingTransport(_answers({"c1": _noul(0.5)}))

        await _assessor(transport).assess_candidates(
            _event("Morning Ride", content="Loop of the bay"),
            {1: _event("Standup")},
        )

        body_input = transport.last_body()["input"]
        assert isinstance(body_input, str)
        assert "Morning Ride" in body_input
        assert "Loop of the bay" in body_input
        # 21:00 UTC on 24 Nov is 08:00 AEDT (+11:00) on the 25th.
        assert "2026-11-25T08:00:00+11:00" in body_input
        assert "2026-11-25T09:00:00+11:00" in body_input
        assert "Standup" not in body_input

    async def test_question_holds_the_candidate_and_its_local_times(self) -> None:
        transport = _RecordingTransport(_answers({"c7": _noul(0.5)}))
        candidate = _event(
            "Ride to work",
            content="Commute",
            start=datetime(2026, 11, 24, 21, 30, tzinfo=UTC),
            end=datetime(2026, 11, 24, 22, 15, tzinfo=UTC),
        )

        await _assessor(transport).assess_candidates(
            _event("Morning Ride"), {7: candidate}
        )

        instructions = _questions(transport.last_body())["c7"]["instructions"]
        assert isinstance(instructions, str)
        assert "same real-world event" in instructions
        assert "Ride to work" in instructions
        assert "Commute" in instructions
        assert "2026-11-25T08:30:00+11:00" in instructions
        assert "2026-11-25T09:15:00+11:00" in instructions

    async def test_truncates_long_content_and_marks_empty_content(self) -> None:
        transport = _RecordingTransport(_answers({"c1": _noul(0.5)}))

        await _assessor(transport).assess_candidates(
            _event("Incoming", content="x" * 2500), {1: _event("Candidate")}
        )

        body = transport.last_body()
        body_input = body["input"]
        assert isinstance(body_input, str)
        assert "x" * 2000 + "... [truncated]" in body_input
        assert "x" * 2001 not in body_input
        instructions = _questions(body)["c1"]["instructions"]
        assert isinstance(instructions, str)
        assert "(no description)" in instructions


class TestResponseHandling:
    """How the Decisions response becomes scores."""

    async def test_maps_answers_back_to_journal_ids(self) -> None:
        transport = _RecordingTransport(
            _answers({"c11": _noul(0.93), "c12": _noul(0.04)})
        )

        scores = await _assessor(transport).assess_candidates(
            _event("Morning Ride"),
            {11: _event("Ride to work"), 12: _event("Standup")},
        )

        assert scores == {11: 0.93, 12: 0.04}

    async def test_leaves_out_missing_and_non_noul_answers(self) -> None:
        transport = _RecordingTransport(
            _answers(
                {
                    "c1": _noul(0.8),
                    "c2": {"type": "mystery", "value": 3},
                }
            )
        )

        scores = await _assessor(transport).assess_candidates(
            _event("Incoming"),
            {1: _event("A"), 2: _event("B"), 3: _event("C")},
        )

        assert scores == {1: 0.8}

    async def test_blocked_request_raises_with_the_reason(self) -> None:
        transport = _RecordingTransport(
            lambda _request: httpx.Response(
                200, json={"prompt_feedback": {"block_reason": "safety"}}
            )
        )

        with pytest.raises(SimilarityAssessmentError, match="safety"):
            await _assessor(transport).assess_candidates(
                _event("Incoming"), {1: _event("A")}
            )

    async def test_no_candidates_makes_no_request(self) -> None:
        transport = _RecordingTransport(_answers({}))

        scores = await _assessor(transport).assess_candidates(_event("Incoming"), {})

        assert scores == {}
        assert transport.requests == []


class TestRetries:
    """Transport failures use the SDK's retry, then propagate."""

    async def test_server_error_is_retried_three_times_then_propagates(
        self,
    ) -> None:
        transport = _RecordingTransport(
            lambda _request: httpx.Response(
                503,
                json={"error": {"code": 503, "message": "x", "status": "UNAVAILABLE"}},
            )
        )

        with pytest.raises(APIStatusError):
            await _assessor(transport).assess_candidates(
                _event("Incoming"), {1: _event("A")}
            )

        assert len(transport.requests) == 3

    async def test_recovers_when_a_retry_succeeds(self) -> None:
        responses = iter(
            [
                httpx.Response(503, json={"error": {"code": 503, "message": "x"}}),
                httpx.Response(200, json={"answers": {"c1": _noul(0.7)}}),
            ]
        )
        transport = _RecordingTransport(lambda _request: next(responses))

        scores = await _assessor(transport).assess_candidates(
            _event("Incoming"), {1: _event("A")}
        )

        assert scores == {1: 0.7}
        assert len(transport.requests) == 2


class TestDefaults:
    """Production client options."""

    def test_default_options_use_v1beta_with_a_bounded_sdk_retry(self) -> None:
        options = GeminiDecisionSimilarityAssessor.DEFAULT_HTTP_OPTIONS

        assert options.api_version == "v1beta"
        assert options.timeout == 10_000
        assert options.retry_options is not None
        assert options.retry_options.attempts == 3
