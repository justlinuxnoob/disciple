"""Deterministic organizer intents and short pending continuations.

This module handles high-confidence local requests before ordinary chat or a
model-based action parser. It deliberately covers a small organizer grammar;
uncertain requests continue through the validated action controller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Final

from disciple.action_types import ActionCall, ActionResult
from disciple.control import (
    ControlActionService,
    ControlResult,
    PendingAction,
    control_result_from_action_result,
    validate_action_call,
)
from disciple.db import CalendarEventDraft, Database, Project
from disciple.language import (
    extract_clock_reply,
    extract_ordinal,
    is_acceptance as is_short_acceptance,
    is_delegation,
    is_rejection as is_short_rejection,
)
from disciple.pending import (
    PendingState,
    clear_pending,
    load_pending,
    new_pending,
    save_pending,
)
from disciple.proposals import (
    ProposedAction,
    apply_modification,
    durable_preference,
    extract_proposal,
    is_acceptance,
    is_rejection,
)
from disciple.references import RecentReference, load_reference_snapshot
from disciple.undo import UndoAction


_CANCEL_RE = re.compile(
    r"^(?:actually\s+)?(?:cancel|never mind|nevermind|no|nope|don't|do not)"
    r"(?:\s+(?:it|that))?[.!]?$",
    re.IGNORECASE,
)
_YES_RE = re.compile(
    r"^(?:yes|yep|yeah|sure|ok(?:ay)?|do it|go ahead|please do|confirm|"
    r"put it in my calendar)[.!]?$",
    re.IGNORECASE,
)
_DELEGATE_RE = re.compile(
    r"\b(?:just choose|choose for me|i trust you|use your judgment|"
    r"you decide|do it|go ahead|put it in my calendar|"
    r"i need it in my calendar)\b",
    re.IGNORECASE,
)
_UNRELATED: Final = object()


@dataclass(frozen=True, slots=True)
class RetryAction:
    message: str
    allowed_tools: tuple[str, ...]


def _execute_call(
    database: Database,
    action_name: str,
    arguments: dict[str, object],
    *,
    now: datetime,
    source: str,
) -> ControlResult:
    call = validate_action_call(
        ActionCall(
            action_name=action_name,
            arguments=arguments,
            source=source,
        )
    )
    result = ControlActionService(database).execute(call, now=now)
    return control_result_from_action_result(database, result, rounds=0)


def handle_local_intent(
    database: Database,
    session_id: int,
    message: str,
    *,
    now: datetime,
    references: tuple[RecentReference, ...] = (),
) -> ControlResult | RetryAction | None:
    """Resolve pending state or a conservative high-confidence local request."""
    pending = load_pending(database, session_id, now=now)
    if pending is not None:
        resumed = _resume_pending(database, pending, message, now=now)
        if resumed is not _UNRELATED:
            return resumed
        clear_pending(database, session_id, reason="unrelated_topic")

    if is_short_acceptance(message) or is_delegation(message):
        recent_events = tuple(
            reference
            for reference in references
            if reference.entity == "event"
        )
        if len(recent_events) >= 2:
            existing = tuple(
                reference
                for reference in recent_events
                if _record_exists(database, reference)
            )
            if len(existing) == len(recent_events):
                return ControlResult(
                    reply=(
                        "That schedule is already in Disciple’s calendar."
                    ),
                    rounds=0,
                    references=recent_events,
                )

    if _is_you_didnt(message):
        verified = _verify_recent_change(
            database, load_reference_snapshot(database, session_id)
        )
        if verified is not None:
            return verified

    memory = _explicit_memory_body(message)
    if memory is not None:
        return _remember(database, memory, now=now)

    # A clearly durable, non-sensitive preference is saved without asking.
    preference = durable_preference(message)
    if preference is not None:
        return _remember(database, preference, now=now, proactive=True)

    project_values = _project_request(message)
    if project_values is not None:
        return _create_project(database, **project_values, now=now)

    habit_values = _habit_request(message)
    if habit_values is not None:
        return _create_habit(database, **habit_values, now=now)

    schedule = _schedule_request(
        database, message, references=references, now=now
    )
    if schedule is not None:
        # More hours than fit in one day: ask instead of guessing or
        # mis-parsing it as a single timed appointment.
        if schedule.get("span") == "day_too_long":
            hours = _format_hours(int(schedule["total_minutes"]))
            return ControlResult(
                reply=(
                    f"{hours} hours is more than one day. Should I spread "
                    "that across next week instead?"
                ),
                rounds=0,
            )
        if "project_id" not in schedule:
            candidate_ids = tuple(
                int(value) for value in schedule.pop("candidate_ids", [])
            )
            if not candidate_ids:
                save_pending(
                    database,
                    new_pending(
                        "missing_argument",
                        {
                            "continuation": "schedule_distribution",
                            "schedule": schedule,
                        },
                        missing_field="project_id",
                        requested_decision="project_name",
                        session_id=session_id,
                        now=now,
                        domain="calendar",
                        intended_action="schedule_work",
                    ),
                )
                return ControlResult(
                    reply="Which existing Disciple project should I schedule?",
                    rounds=0,
                )
            state = new_pending(
                "ambiguous_record_selection",
                {
                    "candidate_ids": candidate_ids,
                    "continuation": "schedule_distribution",
                    "schedule": schedule,
                },
                missing_field="project_id",
                requested_decision="record_selection",
                session_id=session_id,
                now=now,
                referenced_record_ids={"project": candidate_ids},
                domain="calendar",
                intended_action="schedule_work",
            )
            save_pending(database, state)
            labels = [
                database.get_project(project_id).name
                for project_id in candidate_ids
            ]
            return ControlResult(
                reply=(
                    "Which project did you mean—"
                    + ", ".join(
                        f"{index + 1}) {label}"
                        for index, label in enumerate(labels)
                    )
                    + "?"
                ),
                rounds=0,
            )
        # One named day has no distribution choice, so it commits directly.
        if schedule.get("span") == "day":
            return _execute_schedule(
                database, schedule, distribution="all_week"
            )
        state = new_pending(
            "schedule_distribution",
            schedule,
            missing_field="distribution",
            requested_decision="weekdays_or_weekend",
            session_id=session_id,
            now=now,
            referenced_record_ids={
                "project": (int(schedule["project_id"]),)
            },
            domain="calendar",
            intended_action="schedule_work",
        )
        save_pending(database, state)
        hours = _format_hours(int(schedule["total_minutes"]))
        return ControlResult(
            reply=(
                f"How should I spread the {hours} hours—weekdays, "
                "or include the weekend?"
            ),
            rounds=0,
        )

    event = _simple_event_request(message, now=now)
    if event is not None:
        if event["period"] is None:
            state = new_pending(
                "am_pm_clarification",
                event,
                missing_field="period",
                requested_decision="am_or_pm",
                session_id=session_id,
                now=now,
                domain="calendar",
                intended_action="create_event",
            )
            save_pending(database, state)
            return ControlResult(
                reply="What time did you mean—AM or PM?", rounds=0
            )
        return _create_simple_event(database, event, now=now)
    missing_time = _missing_time_event_request(message)
    if missing_time is not None:
        state = new_pending(
            "missing_event_time",
            missing_time,
            missing_field="time",
            requested_decision="event_time",
            session_id=session_id,
            now=now,
            domain="calendar",
            intended_action="create_event",
        )
        save_pending(database, state)
        return ControlResult(reply="What time should I use?", rounds=0)
    return None


def remember_candidate_from_chat(
    database: Database,
    session_id: int,
    user_message: str,
    assistant_message: str,
    *,
    now: datetime,
    originating_assistant_message_id: int | None = None,
) -> PendingState | None:
    """Persist a candidate only when the assistant explicitly asked to save it."""
    if not re.search(
        r"\bshould i remember that for future conversations\??",
        assistant_message,
        flags=re.IGNORECASE,
    ):
        return None
    body = _lasting_preference_body(user_message)
    if body is None:
        return None
    state = new_pending(
        "remember_preference",
        _memory_action_arguments(body),
        missing_field="confirmation",
        requested_decision="yes_or_no",
        session_id=session_id,
        now=now,
        domain="memory",
        intended_action="save_context_note",
        originating_assistant_message_id=originating_assistant_message_id,
    )
    return save_pending(database, state)


def proposal_candidate_from_chat(
    database: Database,
    session_id: int,
    assistant_message: str,
    *,
    now: datetime,
    originating_assistant_message_id: int | None = None,
) -> PendingState | None:
    """Persist an action Disciple proposed itself so acceptance can run it.

    Conversation cannot write, so the proposal is stored with validated
    arguments. A later "ok lets set it" executes the real action locally
    instead of letting the model narrate a change that never happened.
    """
    proposal = extract_proposal(assistant_message)
    if proposal is None:
        return None
    state = new_pending(
        "proposed_action",
        {
            "tool": proposal.tool,
            "arguments": proposal.arguments,
            "question": proposal.question,
        },
        missing_field=proposal.missing_fields[0]
        if proposal.missing_fields
        else "confirmation",
        requested_decision="accept_or_reject",
        session_id=session_id,
        now=now,
        missing_fields=proposal.missing_fields,
        source_message=assistant_message[:500],
        intended_action=proposal.tool,
        originating_assistant_message_id=originating_assistant_message_id,
    )
    return save_pending(database, state)


def project_candidate_from_chat(
    database: Database,
    session_id: int,
    user_message: str,
    assistant_message: str,
    *,
    now: datetime,
    originating_assistant_message_id: int | None = None,
) -> PendingState | None:
    """Persist a clear project proposal if conversation asked for confirmation."""
    if not re.search(
        r"\b(?:should i|do you want me to)\s+create\b.*\bproject\b",
        assistant_message,
        flags=re.IGNORECASE,
    ):
        return None
    values = _project_request(user_message)
    if values is None:
        return None
    state = new_pending(
        "create_project",
        values,
        missing_field="confirmation",
        requested_decision="yes_or_no",
        session_id=session_id,
        now=now,
        domain="projects",
        intended_action="create_project",
        originating_assistant_message_id=originating_assistant_message_id,
    )
    return save_pending(database, state)


def save_action_confirmation(
    database: Database,
    session_id: int,
    pending: PendingAction,
    *,
    now: datetime,
    destructive: bool = False,
) -> PendingState:
    """Persist a prepared, validated action for zero-model yes/no handling."""
    state = new_pending(
        "destructive_confirmation" if destructive else "yes_no_confirmation",
        {
            "tool": pending.tool,
            "arguments": pending.arguments,
            "changes": pending.changes,
        },
        missing_field="confirmation",
        requested_decision="yes_or_no",
        session_id=session_id,
        now=now,
        referenced_record_ids=_record_ids_from_arguments(pending.arguments),
        intended_action=pending.tool,
    )
    return save_pending(database, state)


def save_rate_limited_intent(
    database: Database,
    session_id: int,
    message: str,
    allowed_tools: tuple[str, ...],
    *,
    now: datetime,
) -> PendingState:
    """Preserve a paid request after 429 without automatically retrying it."""
    state = new_pending(
        "retry_action",
        {"message": message, "allowed_tools": allowed_tools},
        missing_field="retry_confirmation",
        requested_decision="retry_or_cancel",
        session_id=session_id,
        now=now,
        domain=_domain_from_allowed_tools(allowed_tools),
        intended_action=(allowed_tools[0] if len(allowed_tools) == 1 else ""),
    )
    return save_pending(database, state)


def _resume_pending(
    database: Database,
    pending: PendingState,
    message: str,
    *,
    now: datetime,
) -> ControlResult | object:
    text = " ".join(message.strip().split())
    if _CANCEL_RE.fullmatch(text) or is_short_rejection(text):
        clear_pending(database, pending.session_id, reason="cancelled")
        return ControlResult(reply="Cancelled. No change was made.", rounds=0)

    if pending.intent_type == "schedule_distribution":
        distribution = _schedule_distribution(text)
        if distribution is None:
            if _looks_like_unrelated_topic(text):
                return _UNRELATED
            return ControlResult(
                reply=(
                    "Should I use weekdays, include the weekend, "
                    "or choose a calm default for you?"
                ),
                rounds=0,
            )
        result = _execute_schedule(
            database, pending.arguments, distribution=distribution
        )
        clear_pending(
            database,
            pending.session_id,
            reason="completed" if result.changed else "already_completed",
        )
        return result

    if pending.intent_type == "proposed_action":
        return _resume_proposal(database, pending, text, now=now)

    if pending.intent_type == "retry_action":
        if not (
            _YES_RE.fullmatch(text)
            or is_short_acceptance(text)
            or is_delegation(text)
            or re.fullmatch(r"retry(?:\s+it)?[.!]?", text, flags=re.IGNORECASE)
        ):
            if _looks_like_unrelated_topic(text):
                return _UNRELATED
            return ControlResult(
                reply="Say “retry” when you want me to try that action again.",
                rounds=0,
            )
        clear_pending(database, pending.session_id, reason="retry_requested")
        return RetryAction(
            message=str(pending.arguments["message"]),
            allowed_tools=tuple(pending.arguments["allowed_tools"]),
        )

    if pending.intent_type == "missing_argument":
        if pending.missing_field != "project_id":
            return _UNRELATED
        projects = database.list_projects()
        matches = [
            project
            for project in projects
            if project.name.casefold() in text.casefold()
            or text.casefold().strip(" .!?") == project.name.casefold()
        ]
        if len(matches) != 1:
            if _looks_like_unrelated_topic(text):
                return _UNRELATED
            return ControlResult(
                reply="Which existing Disciple project should I schedule?",
                rounds=0,
            )
        project = matches[0]
        schedule = dict(pending.arguments["schedule"])
        schedule.update(
            {
                "project_id": project.id,
                "project_name": project.name,
                "event_title": f"{project.name} work",
                "description": f"Planned work for project {project.name}.",
            }
        )
        save_pending(
            database,
            new_pending(
                "schedule_distribution",
                schedule,
                missing_field="distribution",
                requested_decision="weekdays_or_weekend",
                session_id=pending.session_id,
                now=now,
                referenced_record_ids={"project": (project.id,)},
                domain="calendar",
                intended_action="schedule_work",
                originating_assistant_message_id=(
                    pending.originating_assistant_message_id
                ),
            ),
        )
        return ControlResult(
            reply=(
                f"How should I spread the "
                f"{_format_hours(int(schedule['total_minutes']))} hours—"
                "weekdays, or include the weekend?"
            ),
            rounds=0,
        )

    if pending.intent_type in {
        "remember_preference",
        "create_project",
        "yes_no_confirmation",
        "destructive_confirmation",
    }:
        if not (
            _YES_RE.fullmatch(text)
            or is_short_acceptance(text)
            or is_delegation(text)
        ):
            if _looks_like_unrelated_topic(text):
                return _UNRELATED
            return ControlResult(reply="Please answer yes or no.", rounds=0)
        if pending.intent_type == "remember_preference":
            result = _execute_call(
                database,
                "save_context_note",
                pending.arguments,
                now=now,
                source="pending_continuation",
            )
            result = ControlResult(
                reply=_remembered_message(pending.arguments["body"]),
                rounds=0,
                changed=result.changed,
                undo=result.undo,
                references=result.references,
                action_result=result.action_result,
            )
        elif pending.intent_type == "create_project":
            result = _execute_call(
                database,
                "create_project",
                pending.arguments,
                now=now,
                source="pending_continuation",
            )
        else:
            action = PendingAction(
                tool=str(pending.arguments["tool"]),
                arguments=dict(pending.arguments["arguments"]),
                changes=tuple(pending.arguments["changes"]),
            )
            call = validate_action_call(
                ActionCall(
                    action_name=action.tool,
                    arguments=action.arguments,
                    source="pending_continuation",
                    requires_confirmation=True,
                )
            )
            action_result = ControlActionService(database).confirm_call(
                call, action
            )
            result = control_result_from_action_result(
                database, action_result, rounds=0
            )
        clear_pending(database, pending.session_id, reason="completed")
        return result

    if pending.intent_type == "am_pm_clarification":
        period_match = re.search(r"\b(am|pm)\b", text, flags=re.IGNORECASE)
        if period_match is None:
            return ControlResult(reply="Did you mean AM or PM?", rounds=0)
        values = dict(pending.arguments)
        values["period"] = period_match.group(1).upper()
        result = _create_simple_event(database, values, now=now)
        clear_pending(database, pending.session_id, reason="completed")
        return result

    if pending.intent_type == "missing_event_time":
        clock = _clock_answer(text)
        if clock is None:
            if _looks_like_unrelated_topic(text):
                return _UNRELATED
            return ControlResult(reply="What time should I use?", rounds=0)
        values = dict(pending.arguments)
        values.update(clock)
        if values["period"] is None:
            next_state = new_pending(
                "am_pm_clarification",
                values,
                missing_field="period",
                requested_decision="am_or_pm",
                session_id=pending.session_id,
                now=now,
                referenced_record_ids=pending.referenced_record_ids,
                domain=pending.domain,
                intended_action=pending.intended_action,
                originating_assistant_message_id=(
                    pending.originating_assistant_message_id
                ),
            )
            save_pending(database, next_state)
            return ControlResult(reply="Did you mean AM or PM?", rounds=0)
        result = _create_simple_event(database, values, now=now)
        clear_pending(database, pending.session_id, reason="completed")
        return result

    # Record selection is intentionally resolved only from an explicit ordinal.
    if pending.intent_type == "ambiguous_record_selection":
        ordinal = _ordinal_answer(text)
        candidates = list(pending.arguments.get("candidate_ids", []))
        if ordinal is None:
            folded = text.casefold().strip(" .!?")
            labels = [
                database.get_project(int(candidate_id)).name
                for candidate_id in candidates
            ]
            matches = [
                index
                for index, label in enumerate(labels)
                if label.casefold() == folded
                or re.search(
                    rf"(?<!\w){re.escape(label)}(?!\w)",
                    text,
                    flags=re.IGNORECASE,
                )
            ]
            ordinal = matches[0] if len(matches) == 1 else None
        if ordinal is None or ordinal >= len(candidates):
            return ControlResult(
                reply="Which one did you mean? You can say “the first one”.",
                rounds=0,
            )
        if pending.arguments.get("continuation") == "schedule_distribution":
            project = database.get_project(int(candidates[ordinal]))
            schedule = dict(pending.arguments["schedule"])
            schedule["project_id"] = project.id
            schedule["project_name"] = project.name
            schedule["event_title"] = f"{project.name} work"
            schedule["description"] = (
                f"Planned work for project {project.name}."
            )
            next_state = new_pending(
                "schedule_distribution",
                schedule,
                missing_field="distribution",
                requested_decision="weekdays_or_weekend",
                session_id=pending.session_id,
                now=now,
                referenced_record_ids={"project": (project.id,)},
                domain="calendar",
                intended_action="schedule_work",
                originating_assistant_message_id=(
                    pending.originating_assistant_message_id
                ),
            )
            save_pending(database, next_state)
            hours = _format_hours(int(schedule["total_minutes"]))
            return ControlResult(
                reply=(
                    f"How should I spread the {hours} hours—weekdays, "
                    "or include the weekend?"
                ),
                rounds=0,
            )
        values = dict(pending.arguments)
        values["selected_id"] = candidates[ordinal]
        clear_pending(database, pending.session_id, reason="selected")
        return ControlResult(
            reply="Got it. Please repeat the change for that item.",
            rounds=0,
        )
    return _UNRELATED


def _proposal_from_pending(pending: PendingState) -> ProposedAction:
    return ProposedAction(
        tool=str(pending.arguments["tool"]),
        arguments=dict(pending.arguments["arguments"]),
        missing_fields=tuple(pending.missing_fields),
        question=str(pending.arguments.get("question", "")),
    )


def _resume_proposal(
    database: Database,
    pending: PendingState,
    text: str,
    *,
    now: datetime,
) -> ControlResult | object:
    """Accept, reject, or adjust an action Disciple proposed in conversation."""
    proposal = _proposal_from_pending(pending)

    if is_rejection(text):
        clear_pending(database, pending.session_id, reason="rejected")
        return ControlResult(reply="Cancelled. Nothing was saved.", rounds=0)

    adjusted = apply_modification(proposal, text)
    if adjusted is not None:
        proposal = adjusted
        _save_proposal(database, pending, proposal, now=now)
        if not proposal.ready:
            return ControlResult(
                reply=proposal.question or "What should I use?", rounds=0
            )
        # An explicit change that also accepts ("make it 10 minutes and set
        # it") runs now; otherwise wait for confirmation.
        if not is_acceptance(text) and not re.search(
            r"\b(?:then\s+)?(?:set|add|create|save|do)\s+it\b",
            text,
            re.IGNORECASE,
        ):
            return ControlResult(
                reply=_proposal_summary(proposal), rounds=0
            )
        return _execute_proposal(database, pending, proposal, now=now)

    if is_acceptance(text):
        if not proposal.ready:
            return ControlResult(
                reply=proposal.question or "What should I use?", rounds=0
            )
        return _execute_proposal(database, pending, proposal, now=now)

    # A missing field can be answered directly, e.g. "monday and thursday".
    if not proposal.ready:
        filled = _fill_missing_field(proposal, text)
        if filled is not None:
            _save_proposal(database, pending, filled, now=now)
            return _execute_proposal(database, pending, filled, now=now)

    if _looks_like_unrelated_topic(text):
        return _UNRELATED
    return _UNRELATED


def _save_proposal(
    database: Database,
    pending: PendingState,
    proposal: ProposedAction,
    *,
    now: datetime,
) -> None:
    save_pending(
        database,
        new_pending(
            "proposed_action",
            {
                "tool": proposal.tool,
                "arguments": proposal.arguments,
                "question": proposal.question,
            },
            missing_field=proposal.missing_fields[0]
            if proposal.missing_fields
            else "confirmation",
            requested_decision="accept_or_reject",
            session_id=pending.session_id,
            now=now,
            missing_fields=proposal.missing_fields,
            source_message=pending.source_message,
            domain=pending.domain,
            intended_action=proposal.tool,
            originating_assistant_message_id=(
                pending.originating_assistant_message_id
            ),
        ),
    )


def _fill_missing_field(
    proposal: ProposedAction, text: str
) -> ProposedAction | None:
    """Resolve a single outstanding field from a direct answer."""
    if "schedule" in proposal.missing_fields:
        from disciple.proposals import _schedule_from_text

        schedule = _schedule_from_text(text)
        if schedule is not None and schedule.schedule:
            arguments = dict(proposal.arguments)
            arguments["schedule"] = schedule.schedule
            return replace(
                proposal,
                arguments=arguments,
                missing_fields=(),
                question="",
            )
    return None


def _proposal_summary(proposal: ProposedAction) -> str:
    name = proposal.arguments.get("name") or proposal.arguments.get("title")
    schedule = proposal.arguments.get("schedule")
    if proposal.tool == "create_habit" and name:
        detail = f" ({schedule})" if schedule else ""
        return f'Updated to “{name}”{detail}. Say the word and I’ll set it.'
    return "Updated. Say the word and I’ll set it."


def _execute_proposal(
    database: Database,
    pending: PendingState,
    proposal: ProposedAction,
    *,
    now: datetime,
) -> ControlResult:
    """Commit the proposal, then report only the committed result."""
    try:
        result = _execute_call(
            database,
            proposal.tool,
            dict(proposal.arguments),
            now=now,
            source="pending_proposal",
        )
    except Exception:
        clear_pending(database, pending.session_id, reason="failed")
        raise
    clear_pending(database, pending.session_id, reason="completed")
    if proposal.tool == "save_context_note":
        return ControlResult(
            reply=_remembered_message(
                str(proposal.arguments.get("body", "")), proactive=True
            ),
            rounds=0,
            changed=result.changed,
            undo=result.undo,
            references=result.references,
            action_result=result.action_result,
        )
    return result


def _remember(
    database: Database,
    body: str,
    *,
    now: datetime,
    proactive: bool = False,
) -> ControlResult:
    normalized = _normalize_sentence(body)
    for note in database.list_notes(context_only=True):
        if note.body.casefold().rstrip(".") == normalized.casefold().rstrip("."):
            return ControlResult(
                reply=_remembered_message(
                    normalized, already=True, proactive=proactive
                ),
                rounds=0,
            )
    arguments = _memory_action_arguments(normalized)
    result = _execute_call(
        database,
        "save_context_note",
        arguments,
        now=now,
        source="local_deterministic",
    )
    return ControlResult(
        reply=_remembered_message(normalized, proactive=proactive),
        rounds=0,
        changed=result.changed,
        undo=result.undo,
        references=result.references,
        action_result=result.action_result,
    )


def _create_project(
    database: Database,
    *,
    name: str,
    description: str,
    now: datetime,
) -> ControlResult:
    existing = next(
        (
            project
            for project in database.list_projects(include_archived=True)
            if project.name.casefold() == name.casefold()
        ),
        None,
    )
    if existing is not None:
        return ControlResult(
            reply=f'Project “{existing.name}” already exists.',
            rounds=0,
            references=(
                RecentReference("project", existing.id, existing.name),
            ),
        )
    return _execute_call(
        database,
        "create_project",
        {"name": name, "description": description},
        now=now,
        source="local_deterministic",
    )


def _execute_schedule(
    database: Database,
    arguments: dict[str, object],
    *,
    distribution: str,
) -> ControlResult:
    start_date = date.fromisoformat(str(arguments["week_start"]))
    end_date = date.fromisoformat(str(arguments["week_end"]))
    if distribution == "weekdays":
        days = [
            start_date + timedelta(days=offset)
            for offset in range((end_date - start_date).days + 1)
            if (start_date + timedelta(days=offset)).weekday() < 5
        ]
        distribution_label = "Monday through Friday"
    else:
        days = [
            start_date + timedelta(days=offset)
            for offset in range((end_date - start_date).days + 1)
        ]
        distribution_label = "across the week"
    if len(days) == 1:
        distribution_label = f"on {days[0].strftime('%A, %B %-d')}"
    if not days or len(days) > 14:
        raise ValueError("The requested schedule is outside the batch limit.")

    total_minutes = int(arguments["total_minutes"])
    base, remainder = divmod(total_minutes, len(days))
    zone = datetime.fromisoformat(str(arguments["created_in_zone"])).tzinfo
    if zone is None:
        raise ValueError("The pending schedule lost its timezone.")
    drafts: list[CalendarEventDraft] = []
    for index, day in enumerate(days):
        duration = base + (1 if index < remainder else 0)
        start = datetime.combine(day, time(hour=9), zone)
        drafts.append(
            CalendarEventDraft(
                title=str(arguments["event_title"]),
                description=str(arguments.get("description", "")),
                start_datetime=start,
                end_datetime=start + timedelta(minutes=duration),
                project_id=int(arguments["project_id"]),
            )
        )

    batch = database.create_event_batch(drafts)
    project_name = str(arguments["project_name"])
    hours = _format_hours(total_minutes)
    when = distribution_label if len(days) == 1 else (
        f"next week, {distribution_label}"
    )
    if not batch.changed:
        return ControlResult(
            reply=(
                f"{hours} hours for {project_name} are already scheduled "
                f"{when}."
            ),
            rounds=0,
            references=tuple(
                RecentReference("event", event.id, event.title)
                for event in batch.events
            ),
        )
    event_ids = batch.created_ids
    undo = UndoAction(
        f"scheduling {hours} hours for {project_name}",
        lambda current, event_ids=event_ids: current.delete_events(event_ids),
    )
    result = ActionResult(
        action_name="schedule_work",
        committed=True,
        affected_record_ids=event_ids,
        visible_message=(
            f"Scheduled {hours} hours for {project_name} {when}."
        ),
        undo_operation=undo,
        refresh_domains=("calendar", "today"),
    )
    # Batch creation is one database transaction; verify every reported row
    # before allowing the success text to leave the local pipeline.
    for event_id in result.affected_record_ids:
        database.get_event(event_id)
    return ControlResult(
        reply=result.visible_message,
        rounds=0,
        changed=True,
        undo=undo,
        references=tuple(
            RecentReference("event", event.id, event.title)
            for event in batch.events
        ),
        action_result=result,
    )


_WEEKDAY_NUMBERS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
MAX_SINGLE_DAY_MINUTES = 16 * 60


def _schedule_request(
    database: Database,
    message: str,
    *,
    references: tuple[RecentReference, ...],
    now: datetime,
) -> dict[str, object] | None:
    """Recognize an hours-of-work block for next week or one named day."""
    text = " ".join(message.strip().split())
    hours_match = re.search(
        r"\b(\d{1,3}(?:\.\d+)?)\s*hours?\b", text, flags=re.IGNORECASE
    )
    if hours_match is None or not re.search(
        r"\b(?:schedule|calendar|work|plan|block)\b", text, flags=re.IGNORECASE
    ):
        return None
    minutes = round(float(hours_match.group(1)) * 60)
    if minutes <= 0:
        return None
    today = now.date()
    span = "week"
    if "next week" in text.casefold():
        days_until_monday = (7 - today.weekday()) % 7 or 7
        week_start = today + timedelta(days=days_until_monday)
        week_end = week_start + timedelta(days=6)
    else:
        weekday_match = re.search(
            r"\b(?:next\s+|on\s+|this\s+)?"
            r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
            text,
            flags=re.IGNORECASE,
        )
        if weekday_match is None:
            return None
        target = _WEEKDAY_NUMBERS[weekday_match.group(1).casefold()]
        offset = (target - today.weekday()) % 7 or 7
        week_start = today + timedelta(days=offset)
        week_end = week_start
        span = "day_too_long" if minutes > MAX_SINGLE_DAY_MINUTES else "day"
    result: dict[str, object] = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "total_minutes": minutes,
        "span": span,
        "constraints": [],
        "created_in_zone": now.isoformat(),
    }
    project = _project_for_schedule(database, text, references)
    if project is None:
        result["candidate_ids"] = [
            candidate.id for candidate in database.list_projects()
        ]
        return result
    result.update(
        {
            "project_id": project.id,
            "project_name": project.name,
            "event_title": f"{project.name} work",
            "description": f"Planned work for project {project.name}.",
        }
    )
    return result


def _project_for_schedule(
    database: Database,
    text: str,
    references: tuple[RecentReference, ...],
) -> Project | None:
    projects = database.list_projects()
    mentioned = [
        project
        for project in projects
        if re.search(
            rf"(?<!\w){re.escape(project.name)}(?!\w)",
            text,
            flags=re.IGNORECASE,
        )
    ]
    if len(mentioned) == 1:
        return mentioned[0]
    recent_id = next(
        (
            reference.record_id
            for reference in references
            if reference.entity == "project"
        ),
        None,
    )
    if recent_id is not None and re.search(
        r"\b(?:this|the)\s+project\b", text, flags=re.IGNORECASE
    ):
        try:
            return database.get_project(recent_id)
        except KeyError:
            pass
    if len(projects) == 1:
        return projects[0]
    return None


def _explicit_memory_body(message: str) -> str | None:
    if (
        "?" in message
        and not re.search(
            r"\b(?:can|could)\s+you\s+remember\s+that\b",
            message,
            flags=re.IGNORECASE,
        )
    ):
        return None
    match = re.search(
        r"(?:^|\b)(?:hey[,\s]+)?(?:can you\s+|could you\s+|please\s+)?"
        r"remember(?:\s+that)?\s+(?P<body>.+?)\s*[.!?]*$",
        message.strip(),
        flags=re.IGNORECASE,
    )
    if match is None or re.search(
        r"\b(?:do|did)\s+you\s+remember\b", message, flags=re.IGNORECASE
    ):
        return None
    return _normalize_sentence(match.group("body"))


def _lasting_preference_body(message: str) -> str | None:
    match = re.search(
        r"\b(?P<body>i\s+(?:like|love|prefer|dislike|hate|need)\b.+|"
        r"my\s+favo(?:u)?rite\b.+)\s*[.!?]*$",
        message.strip(),
        flags=re.IGNORECASE,
    )
    return _normalize_sentence(match.group("body")) if match else None


def _memory_action_arguments(body: str) -> dict[str, object]:
    return {
        "title": "Preference",
        "body": _normalize_sentence(body),
        "tags": "preference",
        "always_include": True,
    }


def _remembered_message(
    body: str, *, already: bool = False, proactive: bool = False
) -> str:
    statement = _second_person(body).rstrip(".")
    if already:
        return f"I already remember that {statement}."
    if proactive:
        return f"Remembered: {statement}."
    return f"Remembered that {statement}."


def _second_person(value: str) -> str:
    text = value.strip()
    substitutions = (
        (r"^I\b", "you"),
        (r"\bmy\b", "your"),
        (r"\bme\b", "you"),
        (r"\bI'm\b", "you’re"),
        (r"\bI am\b", "you are"),
    )
    for pattern, replacement in substitutions:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text[:1].lower() + text[1:] if text else text


def _normalize_sentence(value: str) -> str:
    text = " ".join(value.strip().strip("\"'“”‘’").split()).rstrip(".!?")
    if not text:
        raise ValueError("There is nothing to remember.")
    return text[:1].upper() + text[1:] + "."


def _project_request(message: str) -> dict[str, str] | None:
    text = " ".join(message.strip().split()).rstrip(".")
    if re.search(
        r"\band\s+(?:link|attach|add)\b", text, flags=re.IGNORECASE
    ):
        return None
    if not re.search(
        r"\b(?:create|start|starting)\b.*\bproject\b",
        text,
        flags=re.IGNORECASE,
    ):
        return None
    match = re.search(
        r"\bproject\s+(?:called|named)\s+"
        r"(?P<name>.+?)(?:\s+(?:about|for)\s+(?P<description>.+))?$",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    name = match.group("name").strip().strip("\"'“”‘’")
    description = (match.group("description") or "").strip()
    if not name:
        return None
    return {"name": name, "description": description}


def _habit_request(message: str) -> dict[str, str] | None:
    """Extract only a clear habit name plus an explicit recurrence."""
    text = " ".join(message.strip().split()).rstrip(".")
    patterns = (
        re.compile(
            r"i\s+need\s+to\s+(?P<name>.+?)\s+"
            r"(?P<schedule>every\s+weekday|every\s+day|daily)$",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?:create|add|make)\s+(?:a\s+)?(?:habit\s+to\s+)?"
            r"(?P<name>.+?)\s+"
            r"(?P<schedule>every\s+weekday|every\s+day|daily)"
            r"(?:\s+as\s+(?:a\s+)?habit)?$",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?:create|add|make)\s+(?P<name>.+?)\s+"
            r"(?:as\s+)?(?:a\s+)?(?P<schedule>daily|weekday)\s+habit$",
            re.IGNORECASE,
        ),
    )
    for pattern in patterns:
        match = pattern.fullmatch(text)
        if match is None:
            continue
        name = " ".join(match.group("name").split())
        name = re.sub(r"^(?:a|an|the)\s+", "", name, flags=re.IGNORECASE)
        if not name or len(name) > 80:
            return None
        schedule = match.group("schedule").casefold()
        normalized_schedule = (
            "weekdays" if "weekday" in schedule else "daily"
        )
        return {
            "name": name[:1].upper() + name[1:],
            "schedule": normalized_schedule,
        }
    return None


def _create_habit(
    database: Database,
    *,
    name: str,
    schedule: str,
    now: datetime,
) -> ControlResult:
    existing = next(
        (
            habit
            for habit in database.list_habits(include_archived=True)
            if habit.name.casefold() == name.casefold()
        ),
        None,
    )
    if existing is not None:
        return ControlResult(
            reply=f'Habit “{existing.name}” already exists.',
            rounds=0,
            references=(
                RecentReference("habit", existing.id, existing.name),
            ),
        )
    return _execute_call(
        database,
        "create_habit",
        {"name": name, "schedule": schedule},
        now=now,
        source="local_deterministic",
    )


def _schedule_distribution(message: str) -> str | None:
    if re.search(r"\bweekdays?\b|8\s*hours?\s+each\s+weekday", message, re.I):
        return "weekdays"
    if re.search(r"\b(?:include\s+the\s+weekend|weekend|all\s+week)\b", message, re.I):
        return "all_week"
    if (
        _DELEGATE_RE.search(message)
        or _YES_RE.fullmatch(message.strip())
        or is_short_acceptance(message)
        or is_delegation(message)
    ):
        return "weekdays"
    return None


def _format_hours(total_minutes: int) -> str:
    hours = total_minutes / 60
    return str(int(hours)) if hours.is_integer() else f"{hours:g}"


def _simple_event_request(
    message: str, *, now: datetime
) -> dict[str, object] | None:
    text = " ".join(message.strip().split()).rstrip(".")
    match = re.fullmatch(
        r"i\s+have\s+(?:a|an)\s+(?P<title>.+?)\s+"
        r"(?:next\s+|this\s+|on\s+)?"
        r"(?P<day>monday|tuesday|wednesday|thursday|friday|"
        r"saturday|sunday)\s+at\s+"
        r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?"
        r"\s*(?P<period>am|pm)?",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        match = re.fullmatch(
        r"(?:this\s+)?(?P<day>monday|tuesday|wednesday|thursday|friday|"
        r"saturday|sunday)\s+i\s+have\s+(?:a|an)\s+(?P<title>.+?)\s+at\s+"
        r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<period>am|pm)",
        text,
        flags=re.IGNORECASE,
        )
    if match is None:
        match = re.fullmatch(
            r"(?:please\s+)?(?:put|schedule|add)\s+(?P<title>.+?)\s+"
            r"(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
            r"(?:\s+at)?\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?"
            r"\s*(?P<period>am|pm)?",
            text,
            flags=re.IGNORECASE,
        )
    if match is None:
        return None
    title = _clean_event_title(match.group("title"))
    if not title:
        return None
    return {
        "title": title,
        "day": match.group("day").casefold(),
        "hour": int(match.group("hour")),
        "minute": int(match.group("minute") or "0"),
        "period": (
            match.group("period").upper() if match.group("period") else None
        ),
    }


def _clean_event_title(value: str) -> str:
    """Drop a leading article and a trailing day qualifier from a title.

    "add a dentist appointment next Tuesday at 3 pm" should title the event
    "dentist appointment", not "a dentist appointment next".
    """
    title = " ".join(value.strip().split()).strip("\"'“”‘’")
    title = re.sub(r"^(?:a|an|the)\s+", "", title, flags=re.IGNORECASE)
    title = re.sub(
        r"\s+(?:next|this|on|coming|for)$", "", title, flags=re.IGNORECASE
    )
    return title.strip()


def _missing_time_event_request(message: str) -> dict[str, object] | None:
    text = " ".join(message.strip().split()).rstrip(".")
    match = re.fullmatch(
        r"(?:please\s+)?(?:put|schedule|add)\s+(?P<title>.+?)\s+"
        r"(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)",
        text,
        flags=re.IGNORECASE,
    )
    # A duration ("6 hours") is a work block, not an appointment missing a
    # start time; those are resolved by the schedule parser instead.
    if (
        match is None
        or re.search(r"\bevery\b", text, flags=re.IGNORECASE)
        or re.search(r"\b\d{1,3}(?:\.\d+)?\s*hours?\b", text, flags=re.IGNORECASE)
    ):
        return None
    title = _clean_event_title(match.group("title"))
    if not title:
        return None
    return {"title": title, "day": match.group("day").casefold()}


def _create_simple_event(
    database: Database,
    values: dict[str, object],
    *,
    now: datetime,
) -> ControlResult:
    hour = int(values["hour"])
    minute = int(values["minute"])
    period = str(values["period"]).upper()
    if not 1 <= hour <= 12 or not 0 <= minute <= 59:
        raise ValueError("The event time is invalid.")
    hour24 = hour % 12 + (12 if period == "PM" else 0)
    weekdays = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    offset = (weekdays[str(values["day"])] - now.weekday()) % 7
    if offset == 0:
        offset = 7
    target = now.date() + timedelta(days=offset)
    start = datetime.combine(target, time(hour24, minute), now.tzinfo)
    return _execute_call(
        database,
        "create_event",
        {
            "title": str(values["title"]),
            "when": start.isoformat(timespec="minutes"),
            "duration_minutes": 60,
        },
        now=now,
        source="local_deterministic",
    )


def _clock_answer(message: str) -> dict[str, object] | None:
    return extract_clock_reply(message)


def _ordinal_answer(message: str) -> int | None:
    return extract_ordinal(message)


def _looks_like_unrelated_topic(message: str) -> bool:
    return bool(
        re.search(
            r"(?:^|\b)(?:hello|hi|hey|new topic|explain|what|why|how|"
            r"tell me|another thing|instead)\b",
            message,
            flags=re.IGNORECASE,
        )
    )


def _is_you_didnt(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(?:but\s+)?you\s+did(?:\s+not|n't)(?:\s+do\s+it)?[.!]?",
            " ".join(message.casefold().split()),
        )
    )


def _verify_recent_change(
    database: Database,
    references: tuple[RecentReference, ...],
) -> ControlResult | None:
    events = [reference for reference in references if reference.entity == "event"]
    if not events:
        return None
    existing = []
    for reference in events:
        try:
            existing.append(database.get_event(reference.record_id))
        except KeyError:
            continue
    if len(existing) == len(events):
        return ControlResult(
            reply=(
                f"I checked the calendar: all {len(existing)} scheduled "
                "events are saved."
            ),
            rounds=0,
            references=references,
        )
    return ControlResult(
        reply=(
            "You’re right—the complete schedule is not in the calendar. "
            "Please repeat the scheduling request and I’ll retry it safely."
        ),
        rounds=0,
    )


def _record_exists(database: Database, reference: RecentReference) -> bool:
    getter = {
        "note": database.get_note,
        "habit": database.get_habit,
        "project": database.get_project,
        "event": database.get_event,
    }.get(reference.entity)
    if getter is None:
        return False
    try:
        getter(reference.record_id)
    except KeyError:
        return False
    return True


def _record_ids_from_arguments(
    arguments: dict[str, object],
) -> dict[str, tuple[int, ...]]:
    result: dict[str, tuple[int, ...]] = {}
    for entity in ("note", "habit", "project", "event"):
        key = f"{entity}_id"
        if key in arguments and arguments[key] is not None:
            result[entity] = (int(arguments[key]),)
    return result


def _domain_from_allowed_tools(allowed_tools: tuple[str, ...]) -> str:
    names = " ".join(allowed_tools)
    if "context" in names:
        return "memory"
    if "note" in names:
        return "notes"
    if "habit" in names:
        return "habits"
    if "project" in names:
        return "projects"
    if "event" in names or "schedule" in names:
        return "calendar"
    return ""
