"""Deterministic reading of actions Disciple proposed in conversation.

When the assistant recommends a concrete organizer change ("Try a simple
habit: Walk for 20 minutes after dinner, 5 days a week"), this module turns
that sentence into validated structured arguments. Plain acceptance ("ok
lets set it") can then execute the real action locally, so a conversational
reply can never be mistaken for a committed write.

Everything here is local text analysis: no provider request is made.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """A concrete action Disciple offered, with validated arguments."""

    tool: str
    arguments: dict[str, object]
    missing_fields: tuple[str, ...] = ()
    question: str = ""

    @property
    def ready(self) -> bool:
        return not self.missing_fields


# The assistant must actually be offering the change, not just mentioning it.
_OFFER = re.compile(
    r"(?:would you like me to|want me to|shall i|should i|"
    r"let me know if you(?:'d| would) like me to|i can (?:add|create|save|"
    r"set up|schedule)|say the word|just say)",
    re.IGNORECASE,
)
_RECOMMENDS = re.compile(
    r"(?:\btry\b|\bconsider\b|how about|i suggest|i(?:'d| would) suggest|"
    r"i recommend|start with|what about)",
    re.IGNORECASE,
)

# A short acknowledgement, optionally followed by an explicit go-ahead:
# "ok", "okay, set it", "yes please", "sure — go ahead", "alright do it".
_ACK = re.compile(
    r"^(?:y(?:es|ep|eah|up)|sure|ok(?:ay)?|alright|righto?|fine|cool|"
    r"great|perfect|awesome|nice|"
    r"(?:that\s+)?sounds?\s+(?:good|great|right|perfect|fine))"
    r"[\s,.!—–-]*",
    re.IGNORECASE,
)
_ACCEPT_ACTION = re.compile(
    r"^(?:"
    r"(?:lets?|let'?s|please)?\s*"
    r"(?:go\s+ahead|do|set|add|create|save|schedule|make)\s*"
    r"(?:it|that|this|them)?(?:\s+up)?"
    r"|please(?:\s+do)?|confirm|make it so"
    r"|i\s+trust\s+you|you\s+decide|your\s+call|up\s+to\s+you"
    r")"
    r"[\s,.!]*$",
    re.IGNORECASE,
)
_REJECTION = re.compile(
    r"^(?:"
    r"no|nope|nah|not (?:that|this|now|that one|right now)|"
    r"never ?mind|nevermind|cancel|forget it|skip it|"
    r"don'?t|do not|no thanks?|not yet|maybe later"
    r")"
    r"[\s,.!]*$",
    re.IGNORECASE,
)

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7,
}
_WEEKDAY_NAMES = (
    "monday", "tuesday", "wednesday", "thursday", "friday",
    "saturday", "sunday",
)


def is_acceptance(message: str) -> bool:
    """Return whether a short reply plainly accepts a pending proposal.

    Handles a bare acknowledgement ("ok"), an explicit go-ahead ("set it"),
    and the two combined ("okay, set it").
    """
    text = " ".join(message.strip().split())
    if not text or len(text) > 60:
        return False
    remainder = text
    acknowledged = False
    match = _ACK.match(remainder)
    if match is not None:
        acknowledged = True
        remainder = remainder[match.end() :].strip()
    if not remainder.strip(" ,.!"):
        return acknowledged
    return bool(_ACCEPT_ACTION.match(remainder))


def is_rejection(message: str) -> bool:
    """Return whether a short reply plainly rejects a pending proposal."""
    return bool(_REJECTION.match(" ".join(message.strip().split())))


def extract_proposal(assistant_message: str) -> ProposedAction | None:
    """Read one concrete proposed action out of an assistant reply."""
    text = " ".join(assistant_message.strip().split())
    if not text:
        return None
    offered = bool(_OFFER.search(text)) or bool(_RECOMMENDS.search(text))
    if not offered:
        return None
    for builder in (
        _proposed_habit,
        _proposed_event,
        _proposed_project,
        _proposed_context,
        _proposed_note,
    ):
        proposal = builder(text)
        if proposal is not None:
            return proposal
    return None


def apply_modification(
    proposal: ProposedAction, message: str
) -> ProposedAction | None:
    """Adjust a pending proposal from a short correction.

    "Make it 10 minutes" keeps the recurrence and only changes the duration.
    Returns None when the message is not a recognized modification.
    """
    text = " ".join(message.strip().split())
    if not re.search(
        r"\b(?:make|change|set|use|instead|rather)\b", text, re.IGNORECASE
    ):
        return None
    arguments = dict(proposal.arguments)
    missing = list(proposal.missing_fields)
    changed = False

    minutes = re.search(
        r"\b(\d{1,3})\s*(?:minute|minutes|min|mins)\b", text, re.IGNORECASE
    )
    if minutes is not None and isinstance(arguments.get("name"), str):
        updated = _replace_duration(str(arguments["name"]), minutes.group(1))
        if updated != arguments["name"]:
            arguments["name"] = updated
            changed = True

    schedule = _schedule_from_text(text)
    if schedule is not None and "schedule" in arguments:
        arguments["schedule"] = schedule.schedule
        if schedule.schedule:
            missing = [item for item in missing if item != "schedule"]
        changed = True

    if re.search(r"\bnon[- ]negotiable\b", text, re.IGNORECASE):
        arguments["non_negotiable"] = True
        changed = True

    if not changed:
        return None
    return replace(
        proposal, arguments=arguments, missing_fields=tuple(missing)
    )


# --- individual proposal readers -------------------------------------------


@dataclass(frozen=True, slots=True)
class _Schedule:
    schedule: str
    question: str = ""


def _schedule_from_text(text: str) -> _Schedule | None:
    """Map proposal wording onto a schedule Disciple can parse."""
    lowered = text.casefold()
    named = [day for day in _WEEKDAY_NAMES if re.search(rf"\b{day}s?\b", lowered)]
    if re.search(r"\bmon(?:day)?s?\s*(?:-|–|to|through)\s*fri(?:day)?s?\b", lowered):
        return _Schedule("weekdays")
    if re.search(r"\b(?:every\s+)?weekdays?\b", lowered):
        return _Schedule("weekdays")
    if re.search(r"\b(?:every\s*day|everyday|daily|each\s+day)\b", lowered):
        return _Schedule("daily")
    if named:
        return _Schedule(" ".join(dict.fromkeys(named)))
    count = re.search(
        r"\b(\d|one|two|three|four|five|six|seven)\s*(?:days?|x)\s*"
        r"(?:a|per|each)\s*week\b",
        lowered,
    )
    if count is not None:
        raw = count.group(1)
        number = int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]
        if number == 7:
            return _Schedule("daily")
        if number == 5:
            # A five-day-a-week routine Disciple proposed itself means the
            # working week; any other count needs the user to pick the days.
            return _Schedule("weekdays")
        return _Schedule(
            "", f"Which {_spell(number)} days should I use?"
        )
    return None


def _spell(number: int) -> str:
    for word, value in _NUMBER_WORDS.items():
        if value == number:
            return word
    return str(number)


def _proposed_habit(text: str) -> ProposedAction | None:
    named_domain = re.search(r"\bhabits?\b|\broutine\b", text, re.IGNORECASE)
    # Models often propose a routine without the word "habit"; a recurrence
    # plus an explicit offer identifies it well enough to keep the proposal.
    recurring_offer = _schedule_from_text(text) is not None and bool(
        _OFFER.search(text)
    )
    if not named_domain and not recurring_offer:
        return None
    name = _habit_name(text)
    if not name:
        return None
    schedule = _schedule_from_text(text)
    arguments: dict[str, object] = {"name": name}
    missing: tuple[str, ...] = ()
    question = ""
    if schedule is None:
        arguments["schedule"] = "daily"
    elif schedule.schedule:
        arguments["schedule"] = schedule.schedule
    else:
        arguments["schedule"] = ""
        missing = ("schedule",)
        question = schedule.question
    if re.search(r"\bnon[- ]negotiable\b", text, re.IGNORECASE):
        arguments["non_negotiable"] = True
    return ProposedAction(
        "create_habit", arguments, missing_fields=missing, question=question
    )


def _habit_name(text: str) -> str:
    """Pull the habit itself out of a recommendation sentence."""
    candidates: list[str] = []
    quoted = re.findall(r"[\"“]([^\"”]{3,80})[\"”]", text)
    candidates.extend(quoted)
    marked = re.search(
        r"\bhabits?\b\s*(?:of|:|—|-|like|could be|would be|is)?\s*"
        r"(?P<body>[A-Za-z][^.!?;]{2,90})",
        text,
        re.IGNORECASE,
    )
    if marked is not None:
        candidates.append(marked.group("body"))
    recommended = re.search(
        r"(?:\btry\b|\bconsider\b|how about|i suggest|i recommend|"
        r"start with|what about)\s*(?:a|an|the)?\s*"
        r"(?:simple|small|daily|new|good|healthy)?\s*(?:habit)?\s*[:,-]?\s*"
        r"(?P<body>[A-Za-z][^.!?;]{2,90})",
        text,
        re.IGNORECASE,
    )
    if recommended is not None:
        candidates.append(recommended.group("body"))
    for candidate in candidates:
        name = _clean_habit_name(candidate)
        if name:
            return name
    return ""


def _clean_habit_name(value: str) -> str:
    name = " ".join(value.strip().split())
    # Drop an offer that trails the recommendation in the same sentence.
    name = re.split(
        r"\s*(?:—|–|—)?\s*(?:let me know|would you like|want me to|"
        r"shall i|should i|i can (?:add|create|save|set up|schedule))",
        name,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    # Remove the schedule clause; it is captured separately as recurrence.
    name = re.sub(
        r"[,;]?\s*(?:for\s+)?(?:\d|one|two|three|four|five|six|seven)\s*"
        r"(?:days?|x)\s*(?:a|per|each)\s*week\b.*$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    name = re.sub(
        r"[,;]?\s*(?:on\s+)?(?:every\s+)?(?:weekdays?|every\s*day|everyday|"
        r"daily|each\s+day)\b.*$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    name = re.sub(
        rf"[,;]?\s*(?:on\s+)?(?:{'|'.join(_WEEKDAY_NAMES)})s?\b.*$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    name = re.sub(
        r"^(?:a|an|the|simple|small|new|good|healthy|daily)\s+",
        "",
        name,
        flags=re.IGNORECASE,
    )
    name = name.strip(" ,.;:-–—\"'“”")
    if len(name) < 3 or len(name) > 80:
        return ""
    # A whole recommendation sentence is not a habit name.
    if re.search(
        r"\b(?:let me know|would you like|i can|you could consider)\b",
        name,
        re.IGNORECASE,
    ):
        return ""
    return name[:1].upper() + name[1:]


def _proposed_event(text: str) -> ProposedAction | None:
    if not re.search(
        r"\b(?:calendar|event|appointment|meeting|block)\b", text, re.IGNORECASE
    ):
        return None
    title_match = re.search(r"[\"“]([^\"”]{3,80})[\"”]", text)
    if title_match is None:
        return None
    title = " ".join(title_match.group(1).split())
    day = re.search(
        rf"\b(?:next\s+|this\s+|on\s+)?({'|'.join(_WEEKDAY_NAMES)}|"
        r"today|tomorrow)\b",
        text,
        re.IGNORECASE,
    )
    clock = re.search(
        r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.IGNORECASE
    )
    if day is None or clock is None:
        return ProposedAction(
            "create_event",
            {"title": title, "when": ""},
            missing_fields=("when",),
            question=f"When should I put “{title}” on the calendar?",
        )
    minute = clock.group(2) or "00"
    when = (
        f"{day.group(1).lower()} at {clock.group(1)}:{minute} "
        f"{clock.group(3).upper()}"
    )
    return ProposedAction("create_event", {"title": title, "when": when})


def _proposed_project(text: str) -> ProposedAction | None:
    match = re.search(
        r"\bproject\s+(?:called|named)\s+[\"“]?(?P<name>[^\"”.!?;]{2,60})",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return None
    name = " ".join(match.group("name").split()).strip(" ,.;:\"'“”")
    if not name:
        return None
    return ProposedAction("create_project", {"name": name, "description": ""})


def _proposed_context(text: str) -> ProposedAction | None:
    match = re.search(
        r"\bremember\s+(?:that\s+)?(?P<body>[^.!?;]{4,160})",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return None
    body = " ".join(match.group("body").split()).strip(" ,.;:\"'“”")
    if len(body) < 4 or re.search(
        r"\bfor future conversations\b", body, re.IGNORECASE
    ):
        return None
    return ProposedAction(
        "save_context_note",
        {
            "title": "Preference",
            "body": _sentence(body),
            "tags": "preference",
            "always_include": True,
        },
    )


def _proposed_note(text: str) -> ProposedAction | None:
    match = re.search(
        r"\bnote\s+(?:called|titled|named)\s+[\"“]?(?P<title>[^\"”.!?;]{2,80})",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return None
    title = " ".join(match.group("title").split()).strip(" ,.;:\"'“”")
    if not title:
        return None
    return ProposedAction("create_note", {"title": title})


def _replace_duration(name: str, minutes: str) -> str:
    return re.sub(
        r"\b\d{1,3}\s*(minute|minutes|min|mins)\b",
        lambda match: f"{minutes} {match.group(1)}",
        name,
        count=1,
        flags=re.IGNORECASE,
    )


def _sentence(value: str) -> str:
    text = " ".join(value.strip().split()).rstrip(".!?")
    if not text:
        return ""
    return text[:1].upper() + text[1:] + "."


# --- proactive memory ------------------------------------------------------

_DURABLE = (
    re.compile(
        r"\bi\s+(?:really\s+|generally\s+|usually\s+)?"
        r"(?:prefer|like|love|hate|dislike|enjoy|avoid)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bi\s+work\s+(?:better|best)\b", re.IGNORECASE),
    re.compile(
        r"\bi(?:'m| am)\s+(?:a\s+)?(?:morning|night|evening)\s+person\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bi\s+(?:always|never)\b", re.IGNORECASE),
    re.compile(
        r"\bkeep\s+(?:your|the)\s+(?:replies|answers|responses)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bmy\s+favou?rite\b", re.IGNORECASE),
)

_TEMPORARY = re.compile(
    r"\b(?:today|tonight|tomorrow|this\s+(?:morning|afternoon|evening|week|"
    r"weekend|month)|right\s+now|at\s+the\s+moment|currently|lately|"
    r"just\s+now|for\s+now|this\s+once)\b",
    re.IGNORECASE,
)
_UNCERTAIN = re.compile(
    r"\b(?:maybe|perhaps|might|i\s+guess|not\s+sure|unsure|sometimes|"
    r"occasionally|i\s+think\s+i|possibly|probably)\b",
    re.IGNORECASE,
)
_SENSITIVE = re.compile(
    r"\b(?:doctor|diagnos\w*|medication|meds|therapy|therapist|depress\w*|"
    r"anxiety|illness|disease|symptom|cancer|pregnan\w*|disabilit\w*|adhd|"
    r"blood pressure|prescription|"
    r"salary|income|debt|loan|mortgage|bank|credit\s+card|net\s+worth|"
    r"paycheck|rent\s+i\s+pay|"
    r"sex|sexual|orientation|gay|lesbian|bisexual|straight|"
    r"religio\w*|christian|muslim|jewish|hindu|buddhist|atheist|church|"
    r"mosque|synagogue|pray\w*|"
    r"gender|transgender|ethnicit\w*|\brace\b|racial|immigrant|nationalit\w*|"
    r"politic\w*|vot(?:e|ed|es|ing)|election|party)\b",
    re.IGNORECASE,
)


def durable_preference(message: str) -> str | None:
    """Return a saveable preference sentence, or None if it must not be saved.

    Only clearly stable, non-sensitive self-statements qualify. Temporary
    moods, uncertain wording, questions, and sensitive categories are never
    saved automatically.
    """
    text = " ".join(message.strip().split())
    if not text or "?" in text:
        return None
    if len(text) > 200:
        return None
    if _TEMPORARY.search(text) or _UNCERTAIN.search(text):
        return None
    if _SENSITIVE.search(text):
        return None
    if not any(pattern.search(text) for pattern in _DURABLE):
        return None
    # Keep it to the statement itself; a compound request is not a memory.
    if re.search(
        r"\b(?:and\s+(?:also\s+)?(?:can|could|please|add|create|schedule)|"
        r"so\s+(?:can|could|please))\b",
        text,
        re.IGNORECASE,
    ):
        return None
    return _sentence(text)
