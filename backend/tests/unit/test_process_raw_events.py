"""Unit test: `tutor_agent_client/client.py`'s `_process_raw_events()`
aggregation loop -- the FR-016 rewrite's riskier half, since
`test_extract_cite_passages_ids.py` only covers the extraction helper
in isolation (`/speckit-analyze` finding C1, 2026-08-28). Covers the
status_update/artifact_update dedup rule this module has carried since
before FR-016 (its own docstring: treating every response type as new
content would double-count the final chunk) now that it applies to
parts, not just flattened text.
"""

import logging
import uuid
from collections.abc import AsyncIterator

from a2a.helpers import new_data_part, new_message, new_text_artifact_update_event, new_text_part
from a2a.types import Role, StreamResponse, TaskState, TaskStatus, TaskStatusUpdateEvent
from google.protobuf import struct_pb2
from google.protobuf.json_format import ParseDict

from src.services.tutor_agent_client.client import (
    _ADK_USAGE_METADATA_KEY,
    TutorAnswerDelta,
    TutorAnswerResult,
    _process_raw_events,
)

_TASK_ID = "task-1"
_CONTEXT_ID = "ctx-1"


def _status_update(*, state: int, parts: list, final_aggregate: bool = False) -> StreamResponse:
    """`final_aggregate=True` mirrors google-adk's `adk_usage_metadata`
    key (event_converter.py's `_get_context_metadata`), present only on
    the one aggregated, non-partial event per turn -- see
    `_is_final_aggregate_event`'s own docstring in client.py."""
    message = new_message(parts, context_id=_CONTEXT_ID, task_id=_TASK_ID, role=Role.ROLE_AGENT)
    metadata = (
        ParseDict({"adk_usage_metadata": "{}"}, struct_pb2.Struct()) if final_aggregate else None
    )
    return StreamResponse(
        status_update=TaskStatusUpdateEvent(
            task_id=_TASK_ID,
            context_id=_CONTEXT_ID,
            status=TaskStatus(state=state, message=message),
            metadata=metadata,
        )
    )


def _cite_part(passage_ids: list[str]):
    part = new_data_part(
        {"name": "cite_passages", "args": {"passage_ids": passage_ids}, "id": "call-1"}
    )
    part.metadata.MergeFrom(ParseDict({"adk_type": "function_call"}, struct_pb2.Struct()))
    return part


async def _events(*responses: StreamResponse) -> AsyncIterator[StreamResponse]:
    for response in responses:
        yield response


async def _collect(raw_events, offered_passage_ids, exchange_id=None, session_id=None):
    events = []
    async for event in _process_raw_events(
        raw_events,
        offered_passage_ids=offered_passage_ids,
        exchange_id=exchange_id or uuid.uuid4(),
        session_id=session_id or uuid.uuid4(),
    ):
        events.append(event)
    return events


async def test_multiple_text_parts_across_separate_chunks_yield_in_order():
    events = await _collect(
        _events(
            _status_update(state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("Light ")]),
            _status_update(
                state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("provides energy.")]
            ),
            _status_update(state=TaskState.TASK_STATE_COMPLETED, parts=[]),
        ),
        offered_passage_ids=set(),
    )
    deltas = [e for e in events if isinstance(e, TutorAnswerDelta)]
    result = events[-1]
    assert [d.text for d in deltas] == ["Light ", "provides energy."]
    assert isinstance(result, TutorAnswerResult)
    assert result.answer_text == "Light provides energy."
    assert result.grounded_passage_ids == []


async def test_adk_aggregated_final_text_event_does_not_duplicate_the_answer():
    """Issue #121: google-adk's LiteLlm streaming path always emits one
    final non-partial event repeating the complete aggregated answer
    after the incremental partial chunks that summed to it, and
    `convert_event_to_a2a_events` forwards it as an ordinary
    status_update -- marked here with `final_aggregate=True`
    (`adk_usage_metadata`), the real signal `_is_final_aggregate_event`
    checks (PR #123 review finding: pure content equality alone
    misidentifies a genuine repeated chunk too, see the next test).
    Without this guard the learner saw the full answer twice."""
    events = await _collect(
        _events(
            _status_update(state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("Light ")]),
            _status_update(
                state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("provides energy.")]
            ),
            # The duplicate aggregated event: same shape as a real delta,
            # its text is everything accumulated so far, and it carries
            # the usage_metadata marker real partial chunks never do.
            _status_update(
                state=TaskState.TASK_STATE_WORKING,
                parts=[new_text_part("Light provides energy.")],
                final_aggregate=True,
            ),
            _status_update(state=TaskState.TASK_STATE_COMPLETED, parts=[]),
        ),
        offered_passage_ids=set(),
    )
    deltas = [e for e in events if isinstance(e, TutorAnswerDelta)]
    result = events[-1]
    assert [d.text for d in deltas] == ["Light ", "provides energy."]
    assert isinstance(result, TutorAnswerResult)
    assert result.answer_text == "Light provides energy."


async def test_a_genuine_repeated_chunk_is_not_mistaken_for_the_final_aggregate():
    """PR #123 review finding: a pure text-equality guard would drop a
    *real* delta that happens to repeat everything accumulated so far
    (e.g. two identical tokens in a row) -- silent truncation, not just
    a UX nit, since the persisted `answer_text` would be short too
    (Constitution Principle V). Neither partial chunk here carries the
    `adk_usage_metadata` marker real partials never have, so both must
    survive even though the second's text equals the first's."""
    events = await _collect(
        _events(
            _status_update(state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("ha")]),
            _status_update(state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("ha")]),
            _status_update(state=TaskState.TASK_STATE_COMPLETED, parts=[]),
        ),
        offered_passage_ids=set(),
    )
    deltas = [e for e in events if isinstance(e, TutorAnswerDelta)]
    result = events[-1]
    assert [d.text for d in deltas] == ["ha", "ha"]
    assert isinstance(result, TutorAnswerResult)
    assert result.answer_text == "haha"


async def test_text_and_citation_in_the_same_message():
    passage_id = uuid.uuid4()
    events = await _collect(
        _events(
            _status_update(
                state=TaskState.TASK_STATE_COMPLETED,
                parts=[new_text_part("Light provides energy."), _cite_part([str(passage_id)])],
            ),
        ),
        offered_passage_ids={passage_id},
    )
    result = events[-1]
    assert isinstance(result, TutorAnswerResult)
    assert result.answer_text == "Light provides energy."
    assert result.grounded_passage_ids == [passage_id]


async def test_trailing_artifact_update_does_not_duplicate_text_or_reprocess_citation():
    passage_id = uuid.uuid4()
    artifact_update = StreamResponse(
        artifact_update=new_text_artifact_update_event(
            task_id=_TASK_ID, context_id=_CONTEXT_ID, name="answer", text="Light provides energy."
        )
    )
    events = await _collect(
        _events(
            _status_update(
                state=TaskState.TASK_STATE_COMPLETED,
                parts=[new_text_part("Light provides energy."), _cite_part([str(passage_id)])],
            ),
            artifact_update,
        ),
        offered_passage_ids={passage_id},
    )
    deltas = [e for e in events if isinstance(e, TutorAnswerDelta)]
    result = events[-1]
    assert len(deltas) == 1
    assert result.answer_text == "Light provides energy."
    assert result.grounded_passage_ids == [passage_id]


async def test_no_citation_call_yields_empty_grounded_ids_and_logs_a_warning(caplog):
    # PR #45 review: the warning must identify *which* exchange hit
    # the compliance failure, the same correlation this file's own
    # X-Tutor-Exchange-Id/X-Tutor-Session-Id headers exist to provide.
    exchange_id, session_id = uuid.uuid4(), uuid.uuid4()
    with caplog.at_level(logging.WARNING):
        events = await _collect(
            _events(
                _status_update(
                    state=TaskState.TASK_STATE_COMPLETED,
                    parts=[new_text_part("An ungrounded answer.")],
                ),
            ),
            offered_passage_ids=set(),
            exchange_id=exchange_id,
            session_id=session_id,
        )
    result = events[-1]
    assert any(str(exchange_id) in record.message for record in caplog.records)
    assert any(str(session_id) in record.message for record in caplog.records)
    assert isinstance(result, TutorAnswerResult)
    assert result.grounded_passage_ids == []
    assert any("cite_passages" in record.message for record in caplog.records)


def test_usage_metadata_key_matches_the_installed_google_adk_version():
    """PR #123 review finding: `_ADK_USAGE_METADATA_KEY` is a private
    google-adk string with no compatibility guarantee -- pinned against
    the actually-installed version so a future google-adk upgrade that
    renames it fails this test loudly, instead of silently bringing
    back #121's duplicate answer with no test ever catching it."""
    from google.adk.a2a.converters.utils import _get_adk_metadata_key

    assert _get_adk_metadata_key("usage_metadata") == _ADK_USAGE_METADATA_KEY


async def test_a_final_aggregate_event_with_no_usage_metadata_is_not_deduped():
    """PR #123 review finding: if a provider/streaming mode returns no
    usage data at all, `_is_final_aggregate_event` never matches and the
    duplicate aggregated event is *not* caught -- there is no other
    signal available on the A2A wire to detect it (the real `partial`
    flag never reaches it either, the exact gap #121's fix works around
    for the common case). This documents that accepted, known behavior
    rather than leaving it undiscovered."""
    events = await _collect(
        _events(
            _status_update(state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("Light ")]),
            _status_update(
                state=TaskState.TASK_STATE_WORKING, parts=[new_text_part("provides energy.")]
            ),
            # The duplicate aggregated event, but without the
            # usage_metadata marker this time -- e.g. a provider that
            # returned no usage stats for this call.
            _status_update(
                state=TaskState.TASK_STATE_WORKING,
                parts=[new_text_part("Light provides energy.")],
            ),
            _status_update(state=TaskState.TASK_STATE_COMPLETED, parts=[]),
        ),
        offered_passage_ids=set(),
    )
    deltas = [e for e in events if isinstance(e, TutorAnswerDelta)]
    assert [d.text for d in deltas] == ["Light ", "provides energy.", "Light provides energy."]
