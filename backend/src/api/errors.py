"""Domain error types shared by every route module.

Routes raise these instead of constructing `HTTPException` directly, so
the status-code mapping required by contracts/api.md (404/409/422 per
endpoint) lives in exactly one place (`main.py`'s exception handlers).
"""

import uuid


class DomainError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    """Maps to HTTP 404."""


class ConflictError(DomainError):
    """Maps to HTTP 409."""


class AuthenticationError(DomainError):
    """Maps to HTTP 401 (spec 010) -- missing/invalid session, or a
    login attempt with the wrong email/password. Deliberately the same
    error for both an unknown email and a wrong password (contracts/api.md:
    no account enumeration)."""


class ForbiddenError(DomainError):
    """Maps to HTTP 403 (spec 010) -- an authenticated session that
    isn't authorized for this specific resource (e.g. another
    instructor's roster, contracts/api.md's `PATCH /api/rosters/
    {roster_id}`). Distinct from `AuthenticationError`: the session
    itself is valid, it just isn't the right one for this resource."""


class UnprocessableError(DomainError):
    """Maps to HTTP 422."""


class TooLongError(DomainError):
    """Maps to HTTP 422 (spec 007 FR-015): `{"error": "answer_too_long",
    "max_length": ...}`, a distinct shape from `UnprocessableError`'s
    generic `{"detail": ...}` -- contracts/api.md's free-text rejection
    responses are structured, not free-text messages."""

    def __init__(self, max_length: int):
        super().__init__("answer_too_long")
        self.max_length = max_length


class RateLimitedError(DomainError):
    """Maps to HTTP 429 (spec 007 FR-016)."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("rate_limited")
        self.retry_after_seconds = retry_after_seconds


class ModerationRejectedError(DomainError):
    """Maps to HTTP 422 (spec 007 FR-012). Deliberately carries no detail
    about which rule was tripped (contracts/api.md) -- the reason is
    still logged server-side via `free_text_submission_rejected`."""

    def __init__(self):
        super().__init__("moderation_rejected")


class StepCountMismatchError(DomainError):
    """Maps to HTTP 422 (spec 018 FR-012): `{"error": "step_count_mismatch",
    "expected_step_count": ..., "submitted_step_count": ...}` -- checked
    before any other rejection, since it's the cheapest (one length
    comparison against the question's own `answer_key`, contracts/
    api.md's error-state ordering)."""

    def __init__(self, expected_step_count: int, submitted_step_count: int):
        super().__init__("step_count_mismatch")
        self.expected_step_count = expected_step_count
        self.submitted_step_count = submitted_step_count


class GradingUnavailableError(DomainError):
    """Maps to HTTP 503 (spec 007 FR-010/FR-014) -- the Grading Agent was
    unreachable, timed out, or its response repeatedly failed rubric-shape
    validation after all retries were exhausted."""

    def __init__(self):
        super().__init__("grading_unavailable")


class QuestionTooLongError(DomainError):
    """Maps to HTTP 422 (spec 012 contracts/api.md): `{"error":
    "question_too_long", "max_length": ...}` -- the Tutor Agent's own
    distinct error string from `TooLongError`'s `answer_too_long`
    (different submission kind, spec 007 vs spec 012), same shape."""

    def __init__(self, max_length: int):
        super().__init__("question_too_long")
        self.max_length = max_length


class StillAnsweringError(DomainError):
    """Maps to HTTP 409 (spec 012 FR-015): `{"error": "still_answering",
    "exchange_id": "..."}` -- a distinct shape from `ConflictError`'s
    generic `{"detail": ...}`, carrying the in-flight exchange's id so
    the caller can identify which question is still being answered."""

    def __init__(self, exchange_id: uuid.UUID):
        super().__init__("still_answering")
        self.exchange_id = exchange_id


class DeletionAlreadyPendingError(DomainError):
    """Maps to HTTP 409 (spec 020 contracts/api.md): `{"error":
    "deletion_already_pending", "deletion_request_id": "..."}` -- a
    distinct shape from `ConflictError`'s generic `{"detail": ...}`,
    carrying the id of the already-pending request targeting the same
    `(target_type, target_id)`."""

    def __init__(self, deletion_request_id: uuid.UUID):
        super().__init__("deletion_already_pending")
        self.deletion_request_id = deletion_request_id


class AlreadyAnsweredError(DomainError):
    """Maps to HTTP 409: `{"error": "already_answered", "question_id":
    "..."}` -- a distinct shape from `ConflictError`'s generic
    `{"detail": ...}` (PR feedback, spec 022). `POST /api/questions/
    {question_id}/answer` also returns a generic `ConflictError` 409
    when a *timed* session has ended (`_reject_if_timed_session_ended`)
    -- every frontend caller of this endpoint treats any 409 as "the
    timed session ended" and navigates to the summary/ended screen.
    Without this distinction, a duplicate/double-submit 409 (which can
    happen for any question, timed or not, and doesn't mean the session
    ended) would incorrectly trigger that same navigation for a session
    that's actually still `in_progress`."""

    def __init__(self, question_id: uuid.UUID):
        super().__init__("already_answered")
        self.question_id = question_id


class PlacementRequiredError(DomainError):
    """Maps to HTTP 404 (spec 041 FR-016): `{"error": "placement_required",
    "subject_id": "..."}` -- a distinct shape from `NotFoundError`'s generic
    `{"detail": ...}` (PR #123 review finding) so a caller can route on a
    stable code instead of matching the English message, which the demo
    learner's placement-first gate previously required (`questions.py`'s
    `get_next_question`, `practice_sessions.py`'s `start_practice_session`)."""

    def __init__(self, subject_id: str):
        super().__init__(
            f"no placement data for subject {subject_id!r} yet -- complete placement first"
        )
        self.subject_id = subject_id


class TutorUnavailableError(DomainError):
    """Maps to HTTP 503 (spec 012 contracts/api.md) -- either retrieval
    failed after its own internal retry (`services/retrieval/
    passage_search.py`'s `EmbeddingUnavailableError`), or every attempt
    to open the Tutor Agent's A2A stream failed, before any content
    streamed back. Raised only pre-first-byte; a failure *after*
    streaming has begun is a distinct case
    (`tutor_agent_client.client.TutorStreamInterruptedError`) with no
    single HTTP status left to return, since the response has already
    started (contracts/api.md's `503` section)."""

    def __init__(self):
        super().__init__("tutor_unavailable")
