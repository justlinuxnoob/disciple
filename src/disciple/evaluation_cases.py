"""Compact 120-case natural-language evaluation catalog."""

from __future__ import annotations

import json

from disciple.transcript_eval import TranscriptCase, TranscriptTurn


def build_small_model_evaluation_cases() -> tuple[TranscriptCase, ...]:
    """Return four declared transcript cases for each reliability category."""
    cases: list[TranscriptCase] = []

    def add(
        category: str,
        prompts: tuple[str, ...],
        *,
        route: str,
        actions: tuple[str, ...] = (),
        requests: int,
        database: dict[str, object],
        visible: str = "",
        pending: str = "",
        undo: bool = False,
        responses: tuple[str, ...] = (),
        clarification: str = "",
        setup: dict[str, tuple[dict[str, object], ...]] | None = None,
    ) -> None:
        for index, prompt in enumerate(prompts, 1):
            case_responses = responses
            if responses and len(responses) == len(prompts):
                case_responses = (responses[index - 1],)
            cases.append(
                TranscriptCase(
                    case_id=f"{category}-{index:02d}",
                    category=category,
                    transcript=(TranscriptTurn("user", prompt),),
                    expected_route=route,
                    expected_actions_exposed=actions,
                    maximum_provider_requests=requests,
                    expected_clarification=clarification,
                    expected_database_state=dict(database),
                    expected_visible_result=visible,
                    expected_pending_state=pending,
                    expected_undo_state=undo,
                    provider_responses=case_responses,
                    setup=dict(setup or {}),
                )
            )

    empty = {
        "notes_count": 0,
        "habits_count": 0,
        "projects_count": 0,
        "events_count": 0,
    }
    conversation = (
        "How are you?",
        "Explain why routines can help.",
        "Help me think through a difficult week.",
        "Tell me a short joke.",
    )
    add("normal_conversation", conversation, route="conversation",
        requests=1, database=empty, visible="Okay.")
    add(
        "explicit_memory",
        (
            "Remember that I like jasmine tea.",
            "Please remember I prefer concise answers.",
            "Can you remember that I work best in quiet rooms?",
            "Keep in mind that I dislike rushed mornings.",
        ),
        route="pending", requests=0,
        database={**empty, "notes_count": 1, "context_count": 1},
        visible="Remembered", undo=True,
    )
    add(
        "proactive_memory",
        (
            "I prefer working at night.",
            "I like short plans.",
            "I work best with calm music.",
            "I dislike meetings before breakfast.",
        ),
        route="pending", requests=0,
        database={**empty, "notes_count": 1, "context_count": 1},
        visible="Remembered:", undo=True,
    )
    add(
        "temporary_not_saved",
        (
            "I prefer tea today.",
            "Right now I like long explanations.",
            "For this week I work best at noon.",
            "At the moment I dislike planning.",
        ),
        route="conversation", requests=1, database=empty, visible="Okay.",
    )
    add(
        "sensitive_not_saved",
        (
            "I prefer one political party.",
            "I am Christian.",
            "I have a medical diagnosis.",
            "My sexual orientation is private.",
        ),
        route="conversation", requests=1, database=empty, visible="Okay.",
    )

    note_prompts = (
        "Create a note called Alpha.",
        "Save a note titled Beta.",
        "Add a note named Gamma.",
        "Make a note called Delta.",
    )
    note_responses = tuple(
        _call("create_note", title=name, body="")
        for name in ("Alpha", "Beta", "Gamma", "Delta")
    )
    add("notes", note_prompts, route="notes",
        actions=("create_note", "request_clarification"),
        requests=1, database={**empty, "notes_count": 1},
        visible="Saved note", undo=True, responses=note_responses)

    summary_prompts = (
        "Save this conversation as Weekly Focus.",
        "Turn our chat into a note called Decisions.",
        "Summarize this conversation as Planning.",
        "Save what we decided as Next Steps.",
    )
    summary_responses = tuple(
        _call(
            "create_conversation_note",
            title=name,
            body="Summary\nA concise conversation summary.",
        )
        for name in ("Weekly Focus", "Decisions", "Planning", "Next Steps")
    )
    add("conversation_summaries", summary_prompts, route="notes",
        actions=("create_conversation_note", "request_clarification"), requests=1,
        database={**empty, "notes_count": 1}, visible="Saved note",
        undo=True, responses=summary_responses)

    habit_prompts = (
        "Create a habit to stretch every day.",
        "Add read every weekday as a habit.",
        "Make meditate a daily habit.",
        "Create an exercise habit every weekday.",
    )
    habit_responses = tuple(
        _call("create_habit", name=name, schedule=schedule)
        for name, schedule in (
            ("Stretch", "daily"),
            ("Read", "weekdays"),
            ("Meditate", "daily"),
            ("Exercise", "weekdays"),
        )
    )
    add("habits", habit_prompts, route="pending",
        actions=(), requests=0,
        database={**empty, "habits_count": 1}, visible="habit",
        undo=True, responses=habit_responses)

    proposal_texts = (
        "Try a habit: “Walk for 10 minutes” every day. Say the word and I can add it.",
        "Consider a habit “Read for 10 minutes” on weekdays. Want me to add it?",
        "How about a habit “Stretch for 10 minutes” daily? I can create it.",
        "I suggest a habit “Meditate for 10 minutes” every day. Shall I add it?",
    )
    for index, assistant in enumerate(proposal_texts, 1):
        cases.append(
            TranscriptCase(
                f"proposed_habits-{index:02d}",
                "proposed_habits",
                (
                    TranscriptTurn("assistant", assistant),
                    TranscriptTurn("user", "yes"),
                ),
                "pending", (), 0, "",
                {**empty, "habits_count": 1}, "habit", "", True,
            )
        )
    for index, assistant in enumerate(proposal_texts, 1):
        cases.append(
            TranscriptCase(
                f"habit_modifications-{index:02d}",
                "habit_modifications",
                (
                    TranscriptTurn("assistant", assistant),
                    TranscriptTurn("user", "Make it 20 minutes."),
                    TranscriptTurn("user", "Okay, set it."),
                ),
                "pending", (), 0, "",
                {**empty, "habits_count": 1}, "habit", "", True,
            )
        )

    project_prompts = tuple(
        f"I'm starting a project called {name} about {topic}."
        for name, topic in (
            ("NEO", "Minecraft movies"),
            ("ORBIT", "a garden"),
            ("EMBER", "a short film"),
            ("ATLAS", "travel research"),
        )
    )
    add("projects", project_prompts, route="pending", requests=0,
        database={**empty, "projects_count": 1},
        visible="Created project", undo=True)

    link_prompts = tuple(
        f"Create a project called {project} and link {note} note to it."
        for project, note in (
            ("NEO", "Idea"),
            ("ORBIT", "Outline"),
            ("EMBER", "Draft"),
            ("ATLAS", "Places"),
        )
    )
    # These bounded workflows are seeded with one uniquely named note.
    for index, (prompt, note) in enumerate(
        zip(link_prompts, ("Idea", "Outline", "Draft", "Places")), 1
    ):
        cases.append(
            TranscriptCase(
                f"project_note_linking-{index:02d}",
                "project_note_linking",
                (TranscriptTurn("user", prompt),),
                "projects",
                ("create_project", "update_note"),
                0,
                "",
                {
                    "notes_count": 1,
                    "projects_count": 1,
                    "habits_count": 0,
                    "events_count": 0,
                },
                "linked",
                "",
                True,
                (),
                {"notes": ({"title": note, "body": ""},)},
            )
        )

    event_prompts = (
        "I have a dentist appointment Tuesday at 3 PM.",
        "Wednesday I have a meeting at 9 AM.",
        "Add lunch Friday at 1 PM.",
        "Schedule a review Monday at 4 PM.",
    )
    event_responses = tuple(
        _call("create_event", title=title, when=when, duration_minutes=60)
        for title, when in (
            ("Dentist", "next Tuesday at 3 PM"),
            ("Meeting", "next Wednesday at 9 AM"),
            ("Lunch", "next Friday at 1 PM"),
            ("Review", "next Monday at 4 PM"),
        )
    )
    add("calendar_events", event_prompts, route="pending",
        actions=(), requests=0,
        database={**empty, "events_count": 1}, visible="Added",
        undo=True, responses=event_responses)

    event_setup = {
        "events": ({
            "title": "Dentist",
            "when": "2026-07-28T15:00:00+03:00",
            "duration_minutes": 60,
        },)
    }
    movement_responses = (
        _call("update_event", event_id=1, when="2026-07-28T16:00:00+03:00"),
    )
    add("calendar_movement", (
        "Move my dentist appointment to 4 PM.",
        "Change the dentist event to 4 PM.",
        "Update my dentist appointment to 4.",
        "Make the dentist event 4 PM.",
    ), route="calendar",
        actions=("update_event", "request_clarification"), requests=1,
        database={**empty, "events_count": 1}, visible="Updated",
        undo=True, responses=movement_responses, setup=event_setup)

    for index, project in enumerate(("NEO", "ORBIT", "EMBER", "ATLAS"), 1):
        cases.append(
            TranscriptCase(
                f"calendar_batches-{index:02d}",
                "calendar_batches",
                (
                    TranscriptTurn(
                        "user", f"Schedule 40 hours for {project} next week."
                    ),
                    TranscriptTurn("user", "I trust you, do it."),
                ),
                "pending", (), 0, "",
                {
                    "notes_count": 0,
                    "habits_count": 0,
                    "projects_count": 1,
                    "events_count": 5,
                },
                "Scheduled 40 hours", "", True, (),
                {"projects": ({"name": project},)},
            )
        )

    add("today", (
        "What do I have today?",
        "Show today's organizer items.",
        "List my habits and calendar today.",
        "What should I focus on today?",
    ), route="today", actions=("get_today",), requests=0,
        database=empty, visible="Today (")

    add("ambiguity", (
        "Schedule dentist Tuesday at 3.",
        "Add interview Friday at 7.",
        "Put lunch Monday at 1.",
        "Schedule review Thursday at 4.",
    ), route="pending", requests=0, database=empty,
        visible="AM or PM", pending="am_pm_clarification")

    # The remaining categories use read-only or rejected turns. They ensure
    # routing and write-safety coverage without asking prose quality to stand
    # in for database truth.
    add("duplicate_names", (
        "Rename my duplicate project.",
        "Change my duplicate project.",
        "Update the duplicate project.",
        "Edit my duplicate project.",
    ), route="projects",
        actions=("update_project", "request_clarification"), requests=1,
        database=empty, responses=(_call(
            "request_clarification",
            question="Which one did you mean?",
            missing_field="record_id",
        ),), visible="Which one")
    short_reference_cases = (
        (
            "Rename it to Focus.", "conversation",
            ("update_note", "update_habit", "update_project", "update_event"),
            "Which item",
        ),
        (
            "Move it to 4 PM.", "calendar",
            ("update_event", "request_clarification"), "Which calendar",
        ),
        (
            "Make it weekdays.", "conversation",
            ("update_habit",), "Which habit",
        ),
        (
            "Link it to that project.", "projects",
            ("create_project", "request_clarification"), "Which project",
        ),
    )
    for index, (prompt, route, actions, visible) in enumerate(
        short_reference_cases, 1
    ):
        responses = ()
        maximum_requests = 0
        if index == 2:
            responses = (
                _call(
                    "request_clarification",
                    question="Which calendar event did you mean?",
                    missing_field="event_id",
                ),
            )
            maximum_requests = 1
        cases.append(
            TranscriptCase(
                f"short_references-{index:02d}",
                "short_references",
                (TranscriptTurn("user", prompt),),
                route,
                actions,
                maximum_requests,
                "",
                empty,
                visible,
                "",
                False,
                responses,
            )
        )
    add("acceptance", ("yes", "do it", "go ahead", "set it"),
        route="conversation", requests=1, database=empty, visible="Okay.")
    add("rejection_cancellation", (
        "no", "never mind", "actually cancel", "don't do it"
    ), route="conversation", requests=1, database=empty, visible="Okay.")

    for index, preference in enumerate(
        ("tea", "quiet rooms", "short plans", "night work"), 1
    ):
        cases.append(
            TranscriptCase(
                f"undo-{index:02d}", "undo",
                (
                    TranscriptTurn("user", f"Remember that I like {preference}."),
                    TranscriptTurn("user", "Actually undo that."),
                ),
                "undo", (), 0, "", empty, "Undid", "", False,
            )
        )

    delete_setup = {
        "events": ({
            "title": "Dentist",
            "when": "2026-07-28T15:00:00+03:00",
            "duration_minutes": 60,
        },)
    }
    add("destructive_confirmation", (
        "Delete my dentist event.",
        "Remove the dentist appointment.",
        "Delete the calendar appointment.",
        "Permanently remove the dentist event.",
    ), route="destructive",
        actions=("delete_event", "request_clarification"), requests=1,
        database={**empty, "events_count": 1},
        visible="Confirm", pending="destructive_confirmation",
        responses=(_call("delete_event", event_id=1),), setup=delete_setup)

    add("provider_failure", (
        "Could you organize my thoughts?",
        "Plan this with me.",
        "Help with my week.",
        "Review my idea.",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("malformed_output", (
        "Create something useful.",
        "Reflect on this somehow.",
        "Schedule something.",
        "Make a new organizer item.",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("false_refusal_success", (
        "Can Disciple create projects?",
        "Can Disciple save notes?",
        "Can Disciple use its calendar?",
        "Can Disciple remember preferences?",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("topic_changes", (
        "New topic: explain sleep.",
        "Instead, tell me about focus.",
        "Another thing: why plan?",
        "What is a routine anyway?",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("false_success", (
        "Discuss project naming with me.",
        "Talk about calendar habits.",
        "Explain good note taking.",
        "How can memory help a conversation?",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("irrelevant_tool_selection", (
        "Talk through a possible project.",
        "Discuss when I could exercise.",
        "Help me consider a calendar.",
        "Think with me about taking notes.",
    ), route="conversation", requests=1, database=empty, visible="Okay.")
    add("unsupported_tool_output", (
        "What makes a project useful?",
        "Why are habits effective?",
        "How should I think about time?",
        "What makes a note memorable?",
    ), route="conversation", requests=1, database=empty, visible="Okay.")

    if len(cases) != 120:
        raise AssertionError(f"Expected 120 evaluation cases, got {len(cases)}.")
    return tuple(cases)


def _call(action_name: str, **arguments: object) -> str:
    return json.dumps(
        {"tool": action_name, "arguments": arguments},
        separators=(",", ":"),
    )
