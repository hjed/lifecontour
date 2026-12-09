"""Title similarity assessment protocol and Gemini implementation.

Defines the protocol for scoring same-day candidates against an incoming event,
and its gemini-decision-1 implementation.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

import structlog
from google import genai
from google.genai import types
from google.genai.decisions import (
    NoulAnswer,
    NoulCriteriaParam,
    NoulQuestionParam,
    QuestionParam,
)

from app.core.settings.timezone_utils import DEFAULT_TIMEZONE, isoformat_in_tz

logger = structlog.get_logger()


class SimilarityAssessmentError(Exception):
    """Raised when the model's response cannot be used at all.

    This is a non-transient error, such as a blocked or unparseable response.
    Callers should catch this to skip the affected candidates while allowing
    transport/API errors to propagate for outbox retry.
    """


@dataclass(frozen=True)
class ComparableEvent:
    """The parts of a journal entry that decide whether two entries are one event."""

    title: str
    content: str
    start: datetime
    end: datetime


@runtime_checkable
class TitleSimilarityAssessor(Protocol):
    """Protocol for scoring candidates against one incoming event.

    Implementations compare events using their titles, content/descriptions,
    and date/time ranges to determine if they likely refer to the same
    real-world event.
    """

    async def assess_candidates(
        self,
        incoming: ComparableEvent,
        candidates: Mapping[int, ComparableEvent],
    ) -> Mapping[int, float]:
        """Score each candidate against the incoming event.

        Args:
            incoming: The newly synced event
            candidates: Candidate journals keyed by journal id

        Returns:
            Probability (0.0-1.0) per journal id that it is the same real-world
            event. Ids without a usable answer are absent.

        Raises:
            SimilarityAssessmentError: The response as a whole is unusable.
        """
        ...


# Generic same-event criteria for the noul question, validated against prod
# merges and same-day non-duplicates before adoption.
SAME_EVENT_CRITERIA: NoulCriteriaParam = {
    "true_description": (
        "Both entries record the same single real-world occurrence: the same "
        "activity, meeting or gathering at the same time, even when the titles "
        "are worded differently or one entry comes from a fitness tracker and "
        "the other from a calendar."
    ),
    "false_description": (
        "They are different occurrences, or they are merely related or happen "
        "at overlapping times without being the same occurrence."
    ),
}

_INPUT_PREAMBLE = (
    "A personal journal holds calendar events and fitness-tracker activities. "
    "All times are shown in the user's local timezone with an explicit UTC offset."
)
_QUESTION_PREFIX = (
    "Does Event B below refer to the same real-world event as Event A in the input?"
)
_MAX_CONTENT_CHARS = 2000


class GeminiDecisionSimilarityAssessor:
    """Scores same-day candidates against one event with gemini-decision-1.

    One Decisions API request per incoming event: the incoming event is the
    shared input and each candidate is a ``noul`` question whose answer is the
    probability that it is the same real-world event.
    """

    # 10s per attempt, 3 attempts in total, using the SDK's own retry for
    # 408/409/429/5xx. Adding a retry loop on top would multiply attempts.
    DEFAULT_HTTP_OPTIONS = types.HttpOptions(
        api_version="v1beta",
        timeout=10_000,
        retry_options=types.HttpRetryOptions(attempts=3),
    )

    def __init__(
        self,
        api_key: str,
        model: str,
        timezone: str = DEFAULT_TIMEZONE,
        http_options: types.HttpOptions | None = None,
    ) -> None:
        """Initialize with Gemini API credentials.

        Args:
            api_key: Google API key for Gemini access
            model: Decisions model to use, e.g. gemini-decision-1
            timezone: IANA timezone used to render event datetimes
            http_options: Client options; defaults to DEFAULT_HTTP_OPTIONS
        """
        self._api_key = api_key
        self._model = model
        self._timezone = timezone
        self._http_options = http_options or self.DEFAULT_HTTP_OPTIONS

    async def assess_candidates(
        self,
        incoming: ComparableEvent,
        candidates: Mapping[int, ComparableEvent],
    ) -> Mapping[int, float]:
        """Score each candidate's probability of being the incoming event.

        Args:
            incoming: The newly synced event
            candidates: Same-day journals keyed by journal id

        Returns:
            Probability per journal id. Ids without a usable answer are absent.

        Raises:
            SimilarityAssessmentError: The request was blocked.
            Exception: Transport/API errors propagate, after the SDK's retries,
                so the outbox can retry the event.
        """
        if not candidates:
            return {}

        keys = {f"c{journal_id}": journal_id for journal_id in candidates}
        questions: dict[str, QuestionParam] = {
            key: NoulQuestionParam(
                type="noul",
                instructions=f"{_QUESTION_PREFIX}\n\n"
                + self._render("Event B", candidates[journal_id]),
                criteria=SAME_EVENT_CRITERIA,
            )
            for key, journal_id in keys.items()
        }
        model_input = f"{_INPUT_PREAMBLE}\n\n{self._render('Event A', incoming)}"

        async with genai.Client(
            api_key=self._api_key, http_options=self._http_options
        ).aio as client:
            response = await client.decisions.create(
                model=self._model, input=model_input, questions=questions
            )

        feedback = response.prompt_feedback
        if feedback is not None and feedback.block_reason is not None:
            raise SimilarityAssessmentError(
                f"Decision request blocked: {feedback.block_reason}"
                + (
                    f" ({feedback.block_reason_message})"
                    if feedback.block_reason_message
                    else ""
                )
            )

        answers = response.answers or {}
        scores: dict[int, float] = {}
        for key, journal_id in keys.items():
            answer = answers.get(key)
            if isinstance(answer, NoulAnswer):
                scores[journal_id] = answer.noul
            else:
                logger.warning(
                    "Decision returned no usable answer for candidate",
                    journal_id=journal_id,
                    answer_type=type(answer).__name__,
                )
        return scores

    def _render(self, label: str, event: ComparableEvent) -> str:
        """Render an event block with times in the owner's timezone."""
        description = _truncate(event.content) if event.content else "(no description)"
        tz = self._timezone
        return (
            f"{label}:\n"
            f"- Title: {event.title}\n"
            f"- Description: {description}\n"
            f"- Start: {isoformat_in_tz(event.start, tz)}\n"
            f"- End: {isoformat_in_tz(event.end, tz)}"
        )


def _truncate(content: str) -> str:
    """Bound content length to limit tokens and sensitive-data exposure."""
    if len(content) <= _MAX_CONTENT_CHARS:
        return content
    return content[:_MAX_CONTENT_CHARS] + "... [truncated]"
