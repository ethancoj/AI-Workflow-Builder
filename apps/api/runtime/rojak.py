"""Deterministic Part 1 and 3 logic shared with the standalone prototype."""
from __future__ import annotations
import re, os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Literal
from pydantic import BaseModel, Field

class NluConfig(BaseModel):
    engine: str = "rules"
    services: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    urgencyKeywords: list[str] = Field(default_factory=list)
    serviceAliases: dict[str, list[str]] = Field(default_factory=dict)
    locationAliases: dict[str, list[str]] = Field(default_factory=dict)


class SchedulingConfig(BaseModel):
    timezone: str = "Asia/Kuala_Lumpur"
    travelBufferMinutes: int = Field(default=30, ge=0)
    maxDailyBookings: int = Field(default=4, ge=1)
    softLockMinutes: int = Field(default=15, ge=1)
    defaultDurationMinutes: int = Field(default=90, ge=1)
    blackoutDates: list[str] = Field(default_factory=list)
    workingHours: dict[str, str] = Field(default_factory=dict)
    serviceDurations: dict[str, int] = Field(default_factory=dict)


class RuntimeConfig(BaseModel):
    templateId: str = "service_schedule_pay"
    businessName: str = "CoolBreeze Aircon Services"
    businessType: str = "Aircon servicing"
    replyEngine: Literal["rules", "local_qwen_dialogue_v3"] = "rules"
    nlu: NluConfig = Field(default_factory=NluConfig)
    scheduling: SchedulingConfig = Field(default_factory=SchedulingConfig)


class ConversationContext(BaseModel):
    """Short-lived server-side context for the simulator."""

    intent: str = ""
    enquiryTopic: str = ""
    service: str = ""
    location: str = ""
    date: str = ""
    preferredWindow: str = "anytime"
    preferredTime: str | None = None
    bookingAuthorized: bool = False



def today_anchor() -> date:
    raw = os.getenv("DEMO_ANCHOR_DATE", "").strip()
    if raw:
        return date.fromisoformat(raw)
    return datetime.now(ZoneInfo("Asia/Kuala_Lumpur")).date()


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def contains_phrase(text: str, phrase: str) -> bool:
    words = [re.escape(word) for word in normalize(phrase).split()]
    return bool(words and re.search(r"(?<![a-z0-9])" + r"\s+".join(words) + r"(?![a-z0-9])", normalize(text)))


def configured_alias_match(text: str, options: list[str], aliases: dict[str, list[str]] | None) -> tuple[str, bool]:
    """Only configured canonical values can be matched; conflicts are rejected."""
    hits = {
        option for option in options
        if any(contains_phrase(text, alias) for alias in [option, *(aliases or {}).get(option, [])] if alias.strip())
    }
    return (next(iter(hits)), False) if len(hits) == 1 else ("", len(hits) > 1)


def reports_equipment_fault(text: str) -> bool:
    """Recognise a reported symptom, not an appointment instruction."""
    return bool(re.search(
        r"\b(?:damaged|broken|not cooling|not working|stop(?:s|ped)? working|"
        r"does(?:n't| not) work|won't turn on|tak hidup|tak jalan|tak sejuk|tak sejuk langsung|"
        r"angin\b.{0,22}\bpanas|keluar air|menitik|bocor|leak(?:ing|s)?|noisy|bunyi kuat|"
        r"tak (?:boleh )?on|tak berfungsi|air tak sejuk|blowing (?:hot|warm) air|"
        r"mati sendiri|water (?:running|dripping|leaking)|fan .{0,15}not (?:turning|spinning)|"
        r"(?:room|bilik) (?:still |masih )?(?:hot|panas)|tak dingin|x sejuk|takde angin|complain)\b",
        text,
    ))


def strip_rejected(text, names):
    for name in sorted(set(names), key=len, reverse=True):
        phrase = re.escape(normalize(name))
        text = re.sub(r"\b(?:bkn|bukan|not|tak nak|x nak|wrong)\s+" + phrase + r"\b", " ", text)
        text = re.sub(r"\b" + phrase + r"\s+(?:silap|salah|was wrong)\b", " ", text)
    return text


def best_match(text: str, options: list[str], aliases: dict[str, list[str]] | None = None) -> str:
    text = strip_rejected(text, [v for opt in options for v in [opt, *(aliases or {}).get(opt,[])]])
    explicit, ambiguous = configured_alias_match(text, options, aliases)
    if ambiguous:
        return ""
    if explicit:
        return explicit
    for option in options:
        words = re.findall(r"[a-z0-9]+", option.lower())
        if words and re.search(r"\b" + r"[\s-]*".join(words) + r"\b", text.lower()):
            return option
    for name, pattern in (
        ("Gas Top-Up", r"top[\s-]*up gas|(?:isi|tambah|refill) gas|gas refill"),
        ("Chemical Wash", r"cuci (?:chemical|kimia)|chemical (?:cleaning|service|one)|chem wash"),
        ("Aircon Service", r"(?:servis|service|cuci) biasa|(?:normal|basic|regular) (?:wash|service|servicing)"),
    ):
        if re.search(r"\b(?:" + pattern + r")\b", text):
            return name if name in options else ""
    if reports_equipment_fault(text) or re.search(r"\b(repair|rosak|troubleshoot|problem|technician)\b", text):
        if "Troubleshooting" in options:
            return "Troubleshooting"
    if "Aircon Service" in options and re.search(r"\b(?:air[ -]?cond?|a/?c)\b", text):
        return "Aircon Service"
    return ""


LOCATION_ALIAS_GROUPS = (("pj", "petaling jaya"),)


def location_alias_manifest(options: list[str], aliases: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """Expose the safe, coverage-preserving expansion produced from merchant input."""
    result = []
    for option in options:
        group = next((items for items in LOCATION_ALIAS_GROUPS if normalize(option) in items), None)
        if group and not any(normalize(prior["canonical"]) in group for prior in result):
            result.append({"canonical": option, "acceptedInputs": list(dict.fromkeys([*group, *(aliases or {}).get(option, [])]))})
        elif not group:
            result.append({"canonical": option, "acceptedInputs": list(dict.fromkeys([option, *(aliases or {}).get(option, [])]))})
    return result


def match_location(text: str, options: list[str], aliases: dict[str, list[str]] | None = None) -> str:
    """Match only configured coverage; known names and abbreviations share a value."""
    text = strip_rejected(text,[n for item in location_alias_manifest(options, aliases) for n in item["acceptedInputs"]])
    matches = {item["canonical"] for item in location_alias_manifest(options, aliases)
               if any(contains_phrase(text, name) for name in item["acceptedInputs"])}
    return matches.pop() if len(matches) == 1 else ""


def is_location_only_followup(text: str, location: str, config: RuntimeConfig) -> bool:
    """Accept a short area answer, not a new question that happens to mention an area."""
    if not location:
        return False
    framing = {
        "", "i am in", "i'm in", "im in", "i am at", "i'm at", "im at",
        "i am", "i'm", "im", "my area is", "saya di", "saya dekat",
        "saya", "di", "in", "at", "dekat", "kat", "area", "dkt", "kt", "sy kat",
        "rumah kat", "saya kat", "area saya", "sy dkt", "i stay in", "i stay at",
    }
    for item in location_alias_manifest(config.nlu.locations, config.nlu.locationAliases):
        if item["canonical"] != location:
            continue
        for phrase in item["acceptedInputs"]:
            words = [re.escape(word) for word in normalize(phrase).split()]
            if not words:
                continue
            match = re.search(r"(?<![a-z0-9])" + r"\s+".join(words) + r"(?![a-z0-9])", text)
            if match:
                remainder = normalize(text[:match.start()] + " " + text[match.end():]).strip(" .!?,")
                remainder = re.sub(r"\b(je|ya|boss|lah|la|ah)\b$", "", remainder).strip()
                if remainder in framing:
                    return True
    return False


def parse_temporal(text: str, prior_window: str = "anytime") -> dict[str, Any]:
    anchor = today_anchor()
    text = normalize(text)
    shorthand = {"tmr": "tomorrow", "tmrw": "tomorrow", "esuk": "esok", "esk": "esok",
                 "ptg": "petang", "mlm": "malam", "kul": "pukul", "pg": "pagi",
                 "aft": "afternoon", "fri": "friday", "sat": "saturday", "sun": "sunday",
                 "mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday",
                 "thu": "thursday", "thur": "thursday", "thurs": "thursday"}
    text = re.sub(r"\b[a-z]+\b", lambda m: shorthand.get(m[0], m[0]), text)
    text = re.sub(r"\b(saturdays|sundays|mondays|tuesdays|wednesdays|thursdays|fridays)\b",
                  lambda m: m[0][:-1], text)
    # Only interpret decimals as clocks with an explicit time cue (not a price).
    text = re.sub(r"\b(pukul|jam|at) (\d{1,2})\.(\d{2})\b", r"\1 \2:\3", text)
    text = re.sub(r"\b(\d{1,2})\.(\d{2})(?=\s*(?:am|pm|pagi|petang|malam)\b)", r"\1:\2", text)
    text = re.sub(r"\b(\d{1,2})\s+setengah(?= (?:pagi|petang|malam)\b)", r"\1:30", text)
    text = re.sub(r"(?<![:./\d-])\b(\d{1,2})\s+(pagi|petang|malam)\b",
                  lambda m: "pukul " + m[0], text)
    text = re.sub(r"\b(?:jam|pukul) pukul\b", "pukul", text)
    replacement = re.search(r"\b(?:any opening|change (?:it )?to|tukar ke|make it)\b", text)
    if replacement and re.search(r"\b(?:typo|silap|wrong|instead)\b", text):
        text = text[replacement.start():]
    preferred_window = "anytime"
    if re.search(r"\b(malam|tonight|evening)\b", text):
        preferred_window = "evening"
    elif any(token in text for token in ["petang", "afternoon", "after lunch", "lepas lunch", "selepas makan tengah hari", "tengah hari"]):
        preferred_window = "afternoon"
    elif any(token in text for token in ["pagi", "morning"]):
        preferred_window = "morning"

    preferred_time = None
    ambiguity_flags: list[str] = []
    time_matches = []
    meridiem_seen = False
    for match in re.finditer(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b|\b(?:pukul|jam)\s+(\d{1,2})(?::(\d{2}))?\b", text):
        hour = int(match.group(1) or match.group(4) or match.group(6))
        minute = int(match.group(2) or match.group(7) or 0)
        meridiem = match.group(3) or match.group(5)
        if match.group(6):
            suffix = re.match(r"\s*(am|pm)\b", text[match.end():])
            if suffix:
                meridiem = suffix[1]
        bare_hour = match.group(6) is not None and match.group(7) is None
        if hour > 23 or minute > 59 or (meridiem and not 1 <= hour <= 12):
            ambiguity_flags.append("invalid time")
            continue
        if meridiem:
            meridiem_seen = True
            hour = hour % 12 + (12 if meridiem == "pm" else 0)
        elif 1 <= hour <= 12 and (bare_hour or preferred_window != "anytime" or prior_window != "anytime"):
            if preferred_window == "anytime" and prior_window in {"morning", "afternoon", "evening"}:
                preferred_window = prior_window
            if preferred_window in {"afternoon", "evening"} and hour < 12:
                hour += 12
            elif preferred_window == "anytime":
                ambiguity_flags.append("ambiguous time")
                continue
        if ((preferred_window == "morning" and hour >= 12)
                or (preferred_window == "afternoon" and not 12 <= hour < 19)
                or (preferred_window == "evening" and hour < 18)):
            ambiguity_flags.append("conflicting times")
            continue
        time_matches.append(f"{hour:02d}:{minute:02d}")
    if len(set(time_matches)) > 1:
        ambiguity_flags.append("conflicting times")
    elif time_matches and not ambiguity_flags:
        preferred_time = time_matches[0]
        hour = int(preferred_time[:2])
        if preferred_window == "anytime" and meridiem_seen:
            preferred_window = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"

    weekday_names = {
        "monday": 0,
        "isnin": 0,
        "tuesday": 1,
        "selasa": 1,
        "wednesday": 2,
        "rabu": 2,
        "thursday": 3,
        "khamis": 3,
        "friday": 4,
        "jumaat": 4,
        "saturday": 5,
        "sabtu": 5,
        "sunday": 6,
        "ahad": 6,
    }

    date_matches: list[tuple[date, str]] = []
    from . import date_order
    alternatives = []
    for numeric in date_order.NUMERIC.finditer(text):
        possible = date_order.candidates(numeric, anchor)
        if not possible:
            ambiguity_flags.append("invalid date")
        elif len(possible) == 1:
            date_matches.append((possible[0], numeric[0]))
        else:
            alternatives.append((numeric[0], [d.isoformat() for d in possible]))
    for explicit_date in re.finditer(r"\b20\d{2}-\d{2}-\d{2}\b", text):
        raw = explicit_date.group(0)
        try:
            date_matches.append((date.fromisoformat(raw), raw))
        except ValueError:
            ambiguity_flags.append("invalid date")
    if re.search(r"\b(?:lusa|day after tomorrow)\b", text):
        date_matches.append((anchor + timedelta(days=2), "lusa / day after tomorrow"))
    if re.search(r"\b(?:esok|besok|tomorrow)\b", text.replace("day after tomorrow", "")):
        date_matches.append((anchor + timedelta(days=1), "esok / tomorrow"))
    if re.search(r"\b(?:hari ni|hari ini|today|tonight|malam ni)\b", text):
        date_matches.append((anchor, "today"))
    if re.search(r"\b(?:weekend|hujung minggu)\b", text):
        later = re.search(r"\b(?:next weekend|hujung minggu depan)\b", text)
        days_until_sat = 12 - anchor.weekday() if later else (5 - anchor.weekday()) % 7
        date_matches.append((anchor + timedelta(days=days_until_sat), "next weekend" if later else "this weekend"))
    next_week = bool(re.search(r"\b(?:next week|minggu depan)\b", text))
    for match in re.finditer(r"\b(?:" + "|".join(weekday_names) + r")\b", text):
        matched_name = match.group(0)
        weekday = weekday_names[matched_name]
        if next_week:
            start_next_week = anchor + timedelta(days=7 - anchor.weekday())
            target_day = start_next_week + timedelta(days=weekday)
        else:
            days_until = (weekday - anchor.weekday()) % 7
            target_day = anchor + timedelta(days=days_until or 7)
        date_matches.append((target_day, matched_name))

    pair = None
    if "invalid date" in ambiguity_flags:
        target = anchor
        raw = "invalid"
    elif len(alternatives) == 1 and not date_matches:
        raw, pair = alternatives[0]
        target = None
        ambiguity_flags.append("ambiguous date order")
    elif alternatives or len({value for value, _ in date_matches}) > 1:
        target = anchor
        raw = "conflicting"
        ambiguity_flags.append("conflicting dates")
    elif date_matches:
        target, raw = date_matches[0]
    else:
        target = anchor
        raw = "unspecified"
        ambiguity_flags.append("no explicit date")

    return {
        "raw": raw,
        "anchorDate": target.isoformat() if target else None,
        **({"dateChoices": pair} if pair else {}),
        "preferredWindow": preferred_window,
        "preferredTime": preferred_time,
        "ambiguityFlags": list(dict.fromkeys(ambiguity_flags)),
    }


def parse_hours(rule: str) -> tuple[time, time] | None:
    if not rule or rule.lower() == "closed":
        return None
    try:
        start, end = rule.split("-", 1)
        start_time, end_time = time.fromisoformat(start.strip()), time.fromisoformat(end.strip())
        return (start_time, end_time) if start_time < end_time else None
    except ValueError:
        return None


def overlaps(slot: dict[str, str], other: dict[str, str]) -> bool:
    if slot["date"] != other["date"]:
        return False
    return slot["start"] < other["end"] and other["start"] < slot["end"]


def overlaps_with_buffer(slot: dict[str, str], other: dict[str, str], buffer_minutes: int) -> bool:
    if slot["date"] != other["date"]:
        return False
    slot_start = datetime.fromisoformat(f"{slot['date']}T{slot['start']}")
    slot_end = datetime.fromisoformat(f"{slot['date']}T{slot['end']}")
    other_start = datetime.fromisoformat(f"{other['date']}T{other['start']}") - timedelta(minutes=buffer_minutes)
    other_end = datetime.fromisoformat(f"{other['date']}T{other['end']}") + timedelta(minutes=buffer_minutes)
    return slot_start < other_end and other_start < slot_end


def generate_slots(service: str, temporal: dict[str, Any], scheduling: SchedulingConfig, occupied: list[dict], *, limit: int | None = 3) -> list[dict[str, str]]:
    if temporal["ambiguityFlags"]:
        return []
    target = date.fromisoformat(temporal["anchorDate"])
    if target < today_anchor():
        return []
    if target.isoformat() in scheduling.blackoutDates:
        return []
    bookings_for_day = sum(item["date"] == target.isoformat() for item in occupied)
    if bookings_for_day >= scheduling.maxDailyBookings:
        return []
    day_rule = scheduling.workingHours.get(target.strftime("%A").lower(), "09:00-18:00")
    hours = parse_hours(day_rule)
    if not hours:
        return []

    start_time, end_time = hours
    if target == today_anchor() and not os.getenv("DEMO_ANCHOR_DATE"):
        local_now = datetime.now(ZoneInfo(scheduling.timezone))
        if target == local_now.date():
            next_half_hour = local_now.replace(second=0, microsecond=0)
            next_half_hour += timedelta(minutes=30 - next_half_hour.minute % 30)
            if next_half_hour.date() != target:
                return []
            start_time = max(start_time, next_half_hour.time())
    # Exact times are checked against merchant hours, not broad suggestion windows.
    window = "anytime" if temporal.get("preferredTime") else temporal["preferredWindow"]
    if window == "morning":
        start_time = max(start_time, time(9, 0))
        end_time = min(end_time, time(12, 0))
    elif window == "afternoon":
        start_time = max(start_time, time(13, 0))
        end_time = min(end_time, time(18, 0))
    elif window == "evening":
        start_time = max(start_time, time(18, 0))
        end_time = min(end_time, time(21, 0))

    duration = scheduling.serviceDurations.get(service, scheduling.defaultDurationMinutes)
    preferred_time = temporal.get("preferredTime")
    cursor = datetime.combine(target, time.fromisoformat(preferred_time) if preferred_time else start_time)
    latest = datetime.combine(target, end_time)
    if cursor < datetime.combine(target, start_time):
        return []
    candidates = []
    while cursor + timedelta(minutes=duration) <= latest:
        slot = {
            "date": target.isoformat(),
            "start": cursor.strftime("%H:%M"),
            "end": (cursor + timedelta(minutes=duration)).strftime("%H:%M"),
        }
        if not any(overlaps_with_buffer(slot, item, scheduling.travelBufferMinutes) for item in occupied):
            candidates.append(slot)
        if preferred_time:
            break  # An occupied exact-time request must not silently move to another hour.
        cursor += timedelta(minutes=30)
    return candidates[:limit]



SCHEDULING_INTENTS = {"book_appointment", "reschedule_appointment", "check_availability"}

def declines_booking(text: str) -> bool:
    return bool(re.search(
        r"\b(?:jgn|jangan|tak nak|taknak|belum nak|tak payah|tak perlu|don['’]?t|do not|"
        r"not ready to|no need to|not|no|without)\s+(?:nak |to |buat |a )?"
        r"(?:book(?:ing|kan)?|reserve|hold|tempah|appointment|lock)\b|"
        r"\b(?:just (?:asking|checking|enquiring)|tanya (?:je|saja|dulu)|check (?:je|dulu)|"
        r"(?:book|reserve|hold) (?:later|nanti)|not yet|jangan dulu)\b", text))


def detect_intent(text: str) -> tuple[str, str]:
    if re.search(r"\b(?:survey je|survey dulu|tanya dulu|tengok dulu|just browsing)\b",text) and re.search(r"\b(?:bila|slot|datang|free|time|available)\b",text):
        return "check_availability","checking only"
    if re.search(r"\b(?:lock\s*(?:kan)? (?:a |the )?slot|masuk(?:kan)? jadual|buat appt|letak nama (?:saya|sy)|ambik slot|ambil slot)\b",text) and not re.search(
            r"\b(?:cancel|batal|tukar tarikh|reschedule|jgn|jangan|tak|x|dont|don't|not|berapa|harga)\b",text):
        return "book_appointment","request to reserve"
    if re.search(r"\bhow much time\b",text):
        return "general_enquiry","duration question"
    if re.search(r"\b(?:what(?:'s|s| is) the damage for|berapa ringgit|brp ringgit|berapa duit|berapa sen|price range)\b", text):
        return "request_quote","cost phrasing"
    if re.search(r"\b(?:pencil|put|slot) (?:me|us) (?:in|down)\b", text):
        if re.search(r"\b(?:don't|dont|do not|jangan|jgn|not yet|tak nak)\b",text):
            return "check_availability","no reservation requested"
        return "book_appointment","reserve time"
    if re.search(r"\b(?:(?:squeeze|fit) (?:me|us) in|(?:any|got) (?:space|room|vacanc(?:y|ies))|ada kekosongan)\b",text):
        return "check_availability","opening enquiry"
    # Asking about cancellation terms is not an instruction to cancel a visit.
    if re.search(r"\b(cancel(?:lation)?|batalkan)\b", text) and re.search(r"\b(policy|polisi|terms|syarat|fee|charges?)\b", text):
        return "general_enquiry", ""
    # Clear change/price/visit wording absent from the original small rule list.
    # These are explicit requests, not model confidence or permission to mutate a booking.
    if any(contains_phrase(text, phrase) for phrase in (
        "tukar tarikh", "ubah tarikh", "pindah appointment", "bring forward my", "postpone my",
    )) or (contains_phrase(text, "shift to") and any(contains_phrase(text, phrase) for phrase in (
        "technician due", "confirmed slot", "existing booking", "appointment",
    ))):
        return "reschedule_appointment", "change existing visit"
    if any(contains_phrase(text, phrase) for phrase in (
        "berapa caj", "berapa kos", "how much", "call-out fee", "price estimate",
    )):
        return "request_quote", "explicit price question"
    price = re.search(r"\b(?:berapa harga|harga|quotation|quote|price|pricing|rate|caj|kos|charges?|how much|"
                      r"berapa rm|brp rm|kena bayar|kena (?:berapa|brp|brapa)|total (?:brp|berapa))\b", text)
    if price:
        return "request_quote", price[0]
    if re.search(r"\b(?:jam|minit|hours?|minutes?)\s+(?:cukup|enough)\b", text):
        return "general_enquiry", "duration question"
    if declines_booking(text) and re.search(r"\b(book(?:ing|kan)?|tempah|appointment|reserve|lock|hold|slot|available|free)\b", text):
        return "check_availability", "no reservation requested"
    if re.search(r"\b(?:ada slot|check(?:ing)? (?:dates|slots?)|available|availability|ada kosong|"
                 r"any (?:slots?|openings?)|got (?:slots?|time)|free tak)\b", text) and not re.search(
                     r"\b(?:reschedule|cancel|batalkan|tukar appointment|ubah appointment)\b", text):
        return "check_availability", "slot enquiry"
    if any(contains_phrase(text, phrase) for phrase in (
        "need someone to come", "nak orang datang", "tolong hantar technician", "arrange technician",
        "hantar orang", "send your team",
    )):
        return "book_appointment", "explicit visit request"
    if re.search(r"\b(?:ada (?:kosong|masa)|(?:slot|kosong|free) (?:tak|ke|x|ah|lagi)|"
                 r"any (?:slots?|openings?)|got (?:slots?|time)|slot (?:available|ada)|masih kosong)\b", text):
        return "check_availability", "slot enquiry"
    if reports_equipment_fault(text) and not re.search(
        r"\b(book|booking|appointment|schedule|reschedule|cancel|quote|price|cost)\b", text,
    ):
        return "service_complaint", "reported fault"
    if re.search(r"\bguarantee (?:a |the )?slot\b", text):
        return "check_availability", "asked about slot availability"
    rules = [
        ("cancel_appointment", ["cancel", "batalkan", "tak jadi", "tidak jadi"]),
        ("reschedule_appointment", ["reschedule", "tukar appointment", "ubah appointment", "nak ubah ke", "move my booking", "move booking", "move my"]),
        ("request_quote", ["quote", "quotation", "berapa harga", "usually berapa", "price", "cost", "berapa rm"]),
        ("service_complaint", ["complaint", "aduan", "mengadu", "leaking", "bocor", "tak sejuk", "busuk", "mati", "problem lagi", "rosak teruk", "rosak", "tak berfungsi"]),
        ("check_availability", ["available", "availability", "ada slot", "free tak", "check slot"]),
        ("book_appointment", ["book", "bookkan", "booking", "appointment", "reserve", "tempah", "tempahan baru", "boleh datang", "can come", "send technician"]),
    ]
    for intent, keywords in rules:
        matched = next((
            keyword for keyword in keywords
            if contains_phrase(text, keyword)
        ), "")
        if matched:
            return intent, matched
    if re.search(r"\b(?:saya nak|nak servis|nak service)\b", text) and parse_temporal(text)["raw"] != "unspecified":
        return "book_appointment", "service request with date"
    return "general_enquiry", ""



def detect_enquiry_topic(text: str) -> str | None:
    """High-precision fallback for common FAQ wording; do not infer merchant facts."""
    if re.search(r"\b(?:sempat|can (?:you|u|we|it))\b.{0,20}\b(?:settle|siap|finish|done|habis)\b.{0,22}\b(?:break|rehat|within|minutes?|minit|jam)\b", text):
        return "duration"
    if re.search(r"\b(?:korang|korg|kedai ni|sini) (?:boleh )?(?:buat|offer) apa\b", text):
        return "services"
    if re.search(r"\b(?:how much time|(?:jam|minit|hours?|minutes?)\s+(?:cukup|enough))\b", text):
        return "duration"
    if re.search(r"\b(?:start pukul|paling awal|earliest opening|what time do you start|korang kerja tak)\b", text):
        return "hours"
    if re.search(r"\b(?:buka[k]?|tutup|open|close[ds]?)\b", text) and re.search(
        r"\b(?:when|time|what|pukul|kul|jam|brp|berapa|sampai|smpai|until|till|tak|ke|today|esok)\b", text
    ):
        return "hours"
    if re.search(r"\b(?:(?:brp|brapa|berapa|brape) (?:lama|minit|jam)|ambi[kl] masa|how many (?:hours|minutes))\b", text):
        return "duration"
    if re.search(r"\b(?:(?:ada|buat|offer) (?:servis|services?) apa|(?:u|you) (?:all|guys) do what)\b", text):
        return "services"
    if re.search(r"\b(what|which|list|apa|what kind of|jenis)\b.{0,35}\b(services?|servis|service[s]?|offer|provide)\b", text) or re.search(r"\b(services?|servis)\b.{0,25}\b(available|offer|have|ada)\b", text) or re.search(r"\bwhat (?:can|could) (?:you|u|your (?:company|team)) (?:do|help)\b", text):
        return "services"
    if re.search(r"\b(where|which area|what area|kawasan mana|cover|coverage|serve|service area|lokasi)\b", text) and not re.search(r"\b(book|booking|appointment|slot)\b", text):
        return "coverage"
    if re.search(r"\b(opening hours?|business hours?|working hours?|what time (?:do|are) you open|buka pukul|waktu operasi)\b", text):
        return "hours"
    if re.search(r"\b(how long|duration|berapa lama|ambil masa|take how long)\b", text):
        return "duration"
    if re.search(r"\b(policy|polisi|warranty|waranti|licensed|certified|chemicals?|requirement|syarat)\b", text) or contains_phrase(text, "cancellation fee"):
        return "merchant_details"
    if re.fullmatch(r"\s*(thanks|thank you|thank u|tq|terima kasih)[!?.\s]*", text):
        return "thanks"
    if re.fullmatch(r"\s*(hi|hello|hey|hai|salam|assalamualaikum)[!?.\s]*", text):
        return "greeting"
    return None



SERVICE_VARIANTS = {
    "haircut": r"(?:potong|gunting) (?:hujung|ujung|sikit) rambut",
    "hair colouring": r"(?:colour|color|dye) (?:satu|full) kepala|rambut(?: \w+){0,4} (?:dye|colour|color)|(?:dye|warnakan) rambut|hair dye",
    "hair wash": r"(?:syampu|wash|shampoo) rambut",
    "tyre replacement": r"(?:tukar|ganti) (?:[1-6]|satu|dua|tiga|empat)(?: biji)? tayar|tayar (?:nak|mau|kena) (?:tukar|ganti)|ganti tayar|replace tyres",
    "oil change": r"(?:tukar|ganti) engine oil",
    "brake inspection": r"(?:cek|inspection) (?:brake|brek)|periksa brake",
    "chemical wash": r"chemical (?:wsh|was?h|washh)",
    "dental checkup": r"(?:pemeriksan|pmeriksaan|periksa) gigi",
    "scaling": r"buang karang gigi",
}


def service_wording(text, cfg):
    # Keep explicit merchant vocabulary. Never introduce a service outside this catalogue.
    if any(contains_phrase(text, name) for s in cfg.services for name in [s,*cfg.serviceAliases.get(s,[])]):
        return text
    for name in cfg.services:
        pattern = SERVICE_VARIANTS.get(normalize(name))
        if pattern:
            text = re.sub(r"\b(?:"+pattern+r")\b",lambda _:normalize(name),text)
    return text


def run_nlu(message: str, config: RuntimeConfig, previous: ConversationContext | None = None) -> dict[str, Any]:
    text = normalize(message)
    service = best_match(service_wording(text,config.nlu), config.nlu.services, config.nlu.serviceAliases)
    location = match_location(text, config.nlu.locations, config.nlu.locationAliases)
    urgency = next((word for word in config.nlu.urgencyKeywords if word and contains_phrase(text,word)
                    and not re.search(r"\b(?:not|tak|x|bukan|tidak)\s+"+re.escape(normalize(word))+r"\b",text)), "")
    intent, intent_keyword = detect_intent(text)
    if service and intent=="general_enquiry" and not detect_enquiry_topic(text) and re.search(
            r"\b(?:brp|brapa|berapa|brape)(?: (?:ya|ye|ah|eh|boss|je|sekarang|rm))*[?!.]*$",text):
        intent, intent_keyword = "request_quote", "short price question"
    if intent == "book_appointment" and re.search(
        r"\b(?:(?:ada|pasal|existing|confirmed|my|i have an?) (?:booking|appointment|tempahan)|"
        r"already booked|postpone)\b", text
    ) and not re.search(r"\b(?:book|reserve|tempahan baru)\b", text):
        intent, intent_keyword = "general_enquiry", "existing visit"

    engine = "rules"
    model_score = None
    assist_status = None
    enquiry_topic = detect_enquiry_topic(text) if intent == "general_enquiry" else None
    if intent=="general_enquiry" and re.search(r"\b(?:parking|parkir|wheelchair|kerusi roda)\b",text):
        enquiry_topic="facilities"
    elif intent=="general_enquiry" and service and re.search(r"\b(?:ada buat|korang buat|do you (?:also )?do)\b",text):
        enquiry_topic="offering"
    if intent == "general_enquiry" and location and re.search(r"\b(?:come out to|travel to|datang ke|go to)\b", text):
        enquiry_topic = "coverage"
    if service == "Chemical Wash" and enquiry_topic == "merchant_details":
        enquiry_topic = detect_enquiry_topic(re.sub(r"\bchemical (wash|cleaning|service|one)\b", "", text))
    enquiry_source = "rules" if enquiry_topic else None

    if declines_booking(text) and intent == "book_appointment":
        intent, engine, intent_keyword, model_score = "check_availability", "rules", "no reservation requested", None
    if intent == "general_enquiry" and (intent_keyword == "existing visit" or re.search(r"\b(?:i have a confirmed|already booked)\b", text)):
        enquiry_topic, enquiry_source = "existing_visit", "rules"
    if intent == "cancel_appointment" and re.search(r"\b(?:confirm book|book instead|book terus)\b", text):
        intent, enquiry_topic, enquiry_source = "general_enquiry", "clarify_change", "rules"
        engine, intent_keyword, model_score = "rules", "conflicting actions", None
    if intent == "general_enquiry" and service and not enquiry_topic:
        enquiry_topic, enquiry_source = "selected_service", "rules"
    if intent == "general_enquiry" and location and not enquiry_topic and (
        is_location_only_followup(text, location, config)
        or re.search(r"\b(?:kedai|rumah|office|shop|house|unit|stay|live|located)\b", text)
    ) and not (previous and previous.intent == "service_complaint"):
        enquiry_topic, enquiry_source = "provided_area", "rules"
    required_fields = []
    if intent in SCHEDULING_INTENTS:
        required_fields = ["service", "location"]
    elif intent == "request_quote":
        required_fields = ["service"]
    values = {"service": service, "location": location}
    missing = [field for field in required_fields if not values[field]]
    return {
        "normalizedText": text,
        "intent": intent,
        "confidence": model_score if model_score is not None else None,
        "confidenceNote": "API classification has no calibrated confidence" if engine == "openai_api" else "Local LLM classification has no calibrated confidence" if engine == "local_llm_assist" else "Uncalibrated model probability" if model_score is not None else "Rule decision has no calibrated confidence",
        "engine": engine,
        "localAssistStatus": assist_status,
        "apiAssistStatus": assist_status if config.nlu.engine == "openai_api" else None,
        "enquiryTopic": enquiry_topic,
        "enquirySource": enquiry_source,
        "intentKeyword": intent_keyword,
        "service": service,
        "location": location,
        "urgency": "high" if urgency else "normal",
        "urgencyKeyword": urgency,
        "missingFields": missing,
    }


def apply_conversation_context(
    nlu: dict[str, Any], temporal: dict[str, Any],
    previous: ConversationContext | None, config: RuntimeConfig,
) -> None:
    """Fill only a relevant follow-up; never let context override new evidence."""
    if previous is None:
        return
    text = nlu["normalizedText"]
    topic = nlu.get("enquiryTopic")
    if nlu["intent"] == "general_enquiry" and topic in {"coverage", "services", "merchant_details", "thanks", "greeting", "clarify_change", "facilities", "offering"}:
        return

    def carry_entities():
        used = []
        for key, allowed, aliases in (
            ("service", config.nlu.services, config.nlu.serviceAliases),
            ("location", config.nlu.locations, config.nlu.locationAliases),
        ):
            value = getattr(previous, key)
            if key == "service" and any(contains_phrase(text, name)
                    for s in allowed for name in [s,*aliases.get(s,[])]):
                continue
            if key == "location" and ((not nlu["service"] and re.search(r"\b(bkn|bukan|not|silap|wrong)\b", text))
                                      or re.search(r"\b(new address|other area|wrong area|wrong location)\b",text)
                                      or any(contains_phrase(text, name)
                                             for item in location_alias_manifest(allowed, aliases)
                                             for name in item["acceptedInputs"])):
                continue
            if not nlu[key] and value in allowed and not configured_alias_match(text, allowed, aliases)[1]:
                nlu[key] = value
                used.append(key)
        if used:
            nlu["missingFields"] = [k for k in nlu["missingFields"] if k not in used]
            nlu["contextUsed"] = used

    if nlu["intent"] == "general_enquiry" and topic in {"duration", "hours"}:
        carry_entities()
        return
    # A short time answer after discussing a service requests options only.
    if (previous.intent == "service_complaint" or previous.enquiryTopic == "selected_service") and (
        nlu["intent"] == "general_enquiry" and not topic and previous.service
        and temporal["raw"] != "unspecified" and not temporal["ambiguityFlags"]
        and re.fullmatch(r"[\w\s:.?]+", text)
        and not re.search(r"\b(no|not|tak|jangan|cannot|can't|bukan|don't|dont|wrong)\b", text)
    ):
        carry_entities()
        nlu["intent"] = "check_availability"
        nlu["missingFields"] = [key for key in ("service", "location") if not nlu[key]]
        return
    if previous.intent == "request_quote":
        if nlu["intent"] == "request_quote" or (
            nlu["intent"] == "general_enquiry" and topic in (None, "selected_service")
            and (nlu["service"] or nlu["location"] or re.search(r"\b\d+\s*(units?|biji)\b", text))
        ):
            nlu["intent"], nlu["enquiryTopic"] = "request_quote", None
            carry_entities()
            nlu["missingFields"] = [] if nlu["service"] else ["service"]
        return
    if previous.intent == "service_complaint":
        if nlu["intent"] in {"book_appointment", "check_availability", "request_quote"}:
            carry_entities()
            return
        used = []
        if nlu["intent"] == "general_enquiry":
            follow_up = is_location_only_followup(text, nlu["location"], config) or re.search(
                r"\b(?:look into (?:it|this)|already paid|same (?:problem|issue|spot)|still happening)\b", text)
            if nlu.get("enquiryTopic") or not follow_up:
                return
            nlu["intent"] = "service_complaint"
            used.append("intent")
        elif nlu["intent"] != "service_complaint":
            return  # A new question or explicit booking request starts a new task.
        explicit_service = any(
            contains_phrase(nlu["normalizedText"], value)
            for service in config.nlu.services
            for value in [service, *config.nlu.serviceAliases.get(service, [])]
        )
        if previous.service in config.nlu.services and not explicit_service and nlu["service"] != previous.service:
            nlu["service"] = previous.service
            used.append("service")
        if previous.location in config.nlu.locations and not nlu["location"]:
            nlu["location"] = previous.location
            used.append("location")
        if used:
            nlu["contextUsed"] = used
        return
    if previous.intent == "general_enquiry" and previous.enquiryTopic in {"services", "selected_service", "duration", "provided_area", "hours"}:
        if nlu["intent"] == "general_enquiry" and not topic and re.search(
            r"\b(?:one|two|three|\d+)\s*(?:units?|biji)\b", text
        ) and previous.service:
            carry_entities()
            nlu["enquiryTopic"] = "selected_service"
            return
        if nlu["intent"] == "service_complaint" and previous.service in config.nlu.services and re.search(
            r"\b(?:again|balik|lepas|same|after)\b", text
        ) and nlu["service"] == "Troubleshooting" and "troubleshooting" not in text:
            nlu["service"] = previous.service
        if nlu["intent"] in {"request_quote", "service_complaint", *SCHEDULING_INTENTS}:
            carry_entities()
            return
        if nlu["service"] and previous.enquiryTopic == "duration" and not previous.service:
            nlu["enquiryTopic"] = "duration"
            return
        if topic in {"selected_service", "provided_area"} and (previous.location or previous.service):
            carry_entities()
            if nlu["service"]:
                nlu["enquiryTopic"] = "selected_service"
            return
        if nlu["service"] and nlu["intentKeyword"] == "" and nlu["normalizedText"] == normalize(nlu["service"]):
            nlu["intent"] = "general_enquiry"
            nlu["enquiryTopic"] = "selected_service"
            nlu["contextUsed"] = ["service selection"]
            return
        if previous.service in config.nlu.services and not nlu["service"] and nlu["intent"] == "general_enquiry" and nlu.get("enquiryTopic") in {None, "other"} and "?" in nlu["normalizedText"]:
            nlu["service"] = previous.service
            nlu["enquiryTopic"] = "selected_service"
            nlu["contextUsed"] = ["service"]
        return
    if previous.enquiryTopic == "existing_visit":
        if nlu["intent"] == "general_enquiry" and not topic:
            nlu["enquiryTopic"] = "existing_visit"
        elif nlu["intent"] not in {"cancel_appointment", "reschedule_appointment"}:
            return
    elif previous.intent not in SCHEDULING_INTENTS:
        return
    elif nlu["intent"] == "book_appointment" and previous.intent == "check_availability":
        carry_entities()
        if temporal["raw"] == "unspecified" and not re.search(r"\b(same day|tarikh sama|that day)\b", text):
            return
    elif nlu["intent"] not in {"general_enquiry", previous.intent, "check_availability", "reschedule_appointment"}:
        return  # An explicit new intent starts a new request.
    if previous.intent == "check_availability" and nlu["intent"] == "general_enquiry" and declines_booking(text):
        nlu["intent"] = "check_availability"
    relevant = bool(
        nlu["intent"] == "check_availability" and (declines_booking(text) or text == "check availability")
        or previous.enquiryTopic == "existing_visit" or nlu["service"] or nlu["location"] or temporal["raw"] != "unspecified"
        or re.search(r"\b(?:salah area|wrong area|wrong location)\b", text)
        or any("time" in flag for flag in temporal["ambiguityFlags"])
        or temporal["preferredWindow"] != "anytime" or temporal["preferredTime"]
    )
    if not relevant:
        return
    if nlu["intent"] == "general_enquiry" and (declines_booking(text) or re.search(
        r"\b(?:why|where|how|what|kenapa|mana|policy|warranty|maybe|not sure|tak pasti)\b", text
    )):
        return
    carry_entities()
    used = nlu.get("contextUsed", [])
    if (not previous.date and not temporal["preferredTime"] and temporal["preferredWindow"] == "anytime"
            and not set(temporal["ambiguityFlags"]) - {"no explicit date", "ambiguous date order"}
            and not re.search(r"\b(any ?time|bila bila|ikut awak)\b", text)):
        temporal.update(preferredTime=previous.preferredTime, preferredWindow=previous.preferredWindow)
    if nlu["intent"] == "general_enquiry" and previous.enquiryTopic != "existing_visit":
        nlu["intent"], nlu["enquiryTopic"] = previous.intent, None
        used.insert(0, "intent")
    if temporal["raw"] == "unspecified" and previous.date:
        try:
            old_date = date.fromisoformat(previous.date)
        except ValueError:
            old_date = None
        if old_date and old_date >= today_anchor():
            temporal["anchorDate"] = old_date.isoformat()
            temporal["raw"] = "previous message"
            temporal["ambiguityFlags"] = [flag for flag in temporal["ambiguityFlags"] if flag != "no explicit date"]
            used.append("date")
            inherit_time = temporal["preferredWindow"] == "anytime" and not temporal["preferredTime"] and not temporal["ambiguityFlags"]
            if inherit_time and previous.preferredWindow in {"morning", "afternoon", "evening"}:
                temporal["preferredWindow"] = previous.preferredWindow
                used.append("time window")
            if inherit_time and temporal["preferredTime"] is None and previous.preferredTime:
                try:
                    time.fromisoformat(previous.preferredTime)
                except ValueError:
                    pass
                else:
                    temporal["preferredTime"] = previous.preferredTime
                    used.append("time")
    if nlu["intent"] in SCHEDULING_INTENTS:
        nlu["missingFields"] = [field for field in ("service", "location") if not nlu[field]]
    nlu["contextUsed"] = used



def next_context(nlu, temporal, previous, scheduling_applicable):
    """Keep entity memory separate from permission to place a temporary hold."""
    intent = nlu["intent"]
    topic = nlu["enquiryTopic"] if intent == "general_enquiry" else None
    if not scheduling_applicable and not (
        topic in {"services", "selected_service", "duration", "provided_area", "hours", "greeting", "existing_visit"}
        or intent == "service_complaint"
        or intent == "request_quote" and (not previous or previous.intent not in SCHEDULING_INTENTS)
    ):
        return None
    ctx = ConversationContext(intent=intent, enquiryTopic=topic or "", service=nlu["service"], location=nlu["location"])
    if scheduling_applicable or topic == "existing_visit":
        if not any("date" in flag for flag in temporal["ambiguityFlags"]):
            ctx.date = temporal["anchorDate"]
        ctx.preferredWindow = temporal["preferredWindow"]
        ctx.preferredTime = temporal["preferredTime"]
        ctx.bookingAuthorized = scheduling_applicable and nlu["bookingAuthorized"]
    return ctx.model_dump()



def build_reply(config: RuntimeConfig, nlu: dict[str, Any], schedule: dict[str, Any], previous: ConversationContext | None = None) -> str:
    business_name = config.businessName
    opening = f"Hi from {business_name}. " if previous is None else ""
    if schedule["status"] == "disabled_by_workflow":
        return f"{opening}Scheduling is not enabled in this workflow yet."
    if schedule["suggestedSlots"]:
        lines = [f"{opening}I can offer these slots for {nlu['service']} in {nlu['location']}:"]
        for index, slot in enumerate(schedule["suggestedSlots"], 1):
            lines.append(f"{index}. {slot['date']} {slot['start']}-{slot['end']}")
        if schedule["softLock"]:
            lines.append("")
            lines.append(f"Option 1 is held for {schedule['softLock']['expiresInMinutes']} minutes. Please confirm it; this is not yet a booking.")
        elif nlu["intent"] == "reschedule_appointment":
            lines.append("")
            lines.append("No booking has been moved or held. Please share your booking reference so the merchant can verify the change.")
        elif nlu["intent"] == "book_appointment" and not nlu.get("bookingAuthorized"):
            lines.append("")
            lines.append("No slot is held yet. To place a temporary hold, explicitly request a booking with service, area and preferred date/time.")
        elif nlu["intent"] == "check_availability":
            lines.append("Nothing is reserved. Would you like to book one of these times?")
        return "\n".join(lines)
    if schedule["status"] == "not_applicable":
        if nlu.get("enquiryTopic") == "clarify_change":
            return "Do you want to change the time of an existing visit or make a new booking? Nothing has been cancelled or held."
        if nlu["intent"] == "cancel_appointment":
            return f"{opening}Please share your booking reference so we can check the cancellation request. No booking has been cancelled yet."
        if nlu["intent"] == "request_quote":
            subject = f" for {nlu['service']}" if nlu["service"] else ""
            area = f" in {nlu['location']}" if nlu["location"] else ""
            if not subject:
                return f"{opening}Which service would you like a quote for{area}? The merchant will confirm the price."
            question = "Which area are you in?" if not area else "Is there anything else to include in the estimate?"
            return f"{opening}For a quote{subject}{area}, the merchant will confirm the price. {question}"
        if nlu["intent"] == "service_complaint":
            service_hint = f" We can help with {nlu['service']}." if nlu["service"] else ""
            if nlu["location"]:
                area = nlu["location"]
                subject = nlu["service"] or "this service request"
                if previous and previous.intent == "service_complaint":
                    if "intent" in nlu.get("contextUsed", []):
                        return f"Thanks, I have {area} as your area for {subject}. Could you describe the symptoms in more detail? If this relates to an earlier visit, please share the booking reference."
                    return f"Thanks for clarifying the fault. I still have {area} as your area for {subject}. Is this a new issue or related to an earlier visit? If you'd like to arrange a visit, please share a preferred date and time. Nothing is booked yet."
                return f"{opening}Sorry to hear about that.{service_hint} I have your area as {area}. Could you describe the symptoms in more detail? If this concerns an earlier visit, please share the booking reference."
            return f"{opening}Sorry to hear about that.{service_hint} To check coverage, which area are you in?"
        if nlu.get("enquiryTopic") == "existing_visit":
            return "Is this about changing or cancelling an existing visit? Please share your booking reference so the merchant can check it."
        if nlu.get("enquiryTopic") == "provided_area":
            return f"{opening}We cover {nlu['location']}. Which service do you need?"
        if nlu.get("enquiryTopic") == "services":
            if config.nlu.services:
                return f"{opening}We offer: {', '.join(config.nlu.services)}. Which service would you like help with?"
            return f"{opening}Our service list is not configured yet. Please ask the merchant for details."
        if nlu.get("enquiryTopic") == "selected_service" and nlu["service"]:
            if nlu.get("contextUsed") == ["service"]:
                return f"For {nlu['service']}, what would you like to know? I can also help request a quote or arrange an appointment."
            area = f" in {nlu['location']}" if nlu["location"] else ""
            return f"{opening}You selected {nlu['service']}{area}. Would you like a quote or an appointment?"
        if nlu.get("enquiryTopic") == "coverage":
            if nlu["location"]:
                return f"{opening}Yes, we cover {nlu['location']}. Which service do you need?"
            if config.nlu.locations:
                return f"{opening}Our configured service areas are: {', '.join(config.nlu.locations)}. Please share your location so we can check your request."
            return f"{opening}Our coverage areas are not configured yet. Please ask the merchant to confirm."
        if nlu.get("enquiryTopic") == "hours":
            temporal = schedule["temporal"]
            if not temporal["ambiguityFlags"]:
                day = date.fromisoformat(temporal["anchorDate"]).strftime("%A")
                rule = config.scheduling.workingHours.get(day.lower(), "").strip()
                if rule.lower() == "closed":
                    return f"{opening}We're closed on {day}."
                if parse_hours(rule):
                    return f"{opening}Our hours on {day} are {rule}."
                return f"{opening}Please check with the merchant about {day} hours."
            hours = [(day.title(), span) for day, span in config.scheduling.workingHours.items() if span.strip()]
            if hours:
                return f"{opening}Our configured working hours are: {'; '.join(f'{day} {span}' for day, span in hours)}."
            return f"{opening}Working hours are not configured yet. Please ask the merchant to confirm."
        if nlu.get("enquiryTopic") == "duration":
            service = nlu["service"]
            duration = config.scheduling.serviceDurations.get(service)
            if service and duration:
                return f"For {service}, the configured appointment duration is about {duration} minutes. The merchant can confirm the actual work time. Would you like to book?"
            if service:
                return f"I don't have a confirmed duration for {service}. The merchant can advise. Would you like to request a quote or book?"
            return f"Which service do you mean? We offer: {', '.join(config.nlu.services)}." if config.nlu.services else "Which service do you mean? Please ask the merchant for details."
        if nlu.get("enquiryTopic") == "merchant_details":
            return f"{opening}I don't have verified details about that in this merchant's settings. Please check with the merchant for an accurate answer."
        if nlu.get("enquiryTopic") == "greeting":
            return f"Hi from {business_name}! How can I help you today?" if previous is None else "Hi again! How can I help?"
        if nlu.get("enquiryTopic") == "thanks":
            return "You're welcome! Let me know if you need anything else."
        return f"{opening}What would you like to know about our services?"
    if schedule["missingDetails"]:
        next_field = schedule["missingDetails"][0]
        subject = f" for {nlu['service']}" if nlu["service"] else ""
        if next_field == "service":
            options = ", ".join(config.nlu.services)
            return f"I can help arrange an appointment. Which service do you need? We offer: {options}." if options else "Which service do you need? Please describe it so the merchant can help."
        if next_field == "location":
            areas = ", ".join(config.nlu.locations)
            lead = "" if previous else f"I can help arrange an appointment{subject}. "
            return f"{lead}Which area are you in? Our configured areas are: {areas}." if areas else f"{lead}Which area are you in?"
        if next_field == "date":
            return "Which date would you prefer? You can say 'esok petang' or use YYYY-MM-DD."
        return "What time would you prefer? Please include AM/PM or say morning/afternoon."
    requested = schedule["temporal"]
    day = date.fromisoformat(requested["anchorDate"])
    rule = config.scheduling.workingHours.get(day.strftime("%A").lower(), "")
    detail = ""
    if day.isoformat() in config.scheduling.blackoutDates:
        detail = " That date is blocked for appointments."
    elif rule.lower() == "closed":
        detail = f" We're closed on {day:%A}."
    elif parse_hours(rule):
        detail = f" Our hours on {day:%A} are {rule}."
    when = requested["preferredTime"] or requested["preferredWindow"]
    return (f"{opening}No slot is available for {nlu['service']} in {nlu['location']} "
            f"on {day.isoformat()} ({when}).{detail} Would another day or time work?")
