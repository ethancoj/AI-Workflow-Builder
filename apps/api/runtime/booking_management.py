"""Confirmed test bookings. All edits run under the same SQLite lock as new holds."""
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import handoff, rojak, followups, date_order
from .engine import WorkflowError

REFERENCE = re.compile(r"\bBK-[A-Z0-9]{16}\b", re.I)
CANCEL = re.compile(r"\b(cancel|batalkan|batal|tak jadi)\b", re.I)
MOVE = re.compile(r"\b(reschedule|move|change|postpone|tukar|ubah|pinda|anjak|shift(?= (?:my|the|our|appointment|booking)))\b", re.I)
VISIT = re.compile(r"\b(?:appointment|booking|tempahan|appt|reservation|my visit|janji temu)\b", re.I)
POLICY = re.compile(r"\b(?:policy|polisi|fees?|charges?|charged|refund|penalty|caj|denda|bayar|deposit)\b")
WITHDRAW = re.compile(r"\b(?:don't|dont|do not|jangan|tak nak|taknak|x nak|no need|tak payah)\s+(?:cancel|batal(?:kan)?|move|change|reschedule|tukar|ubah|shift)\b")
CONFIRM_CANCEL = {"confirm cancel","confirm cancellation","sahkan batal"}
CONFIRM_MOVE = {"confirm","confirm move","sahkan"}
SAME_TIME = re.compile(r"\b(?:same time|same hour|masa (?:yang )?sama|waktu (?:yang )?sama|jam (?:yang )?sama|kul sama)\b")
MORE = re.compile(r"(?:any |got |ada )?(?:later|later slots?|more|more (?:times|options|slots)|other (?:times|slots)|slot lain|lagi lewat|lewat sikit|next)(?: tak| ke| boleh| please)?\??")


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS bookings(
        reference TEXT PRIMARY KEY, merchant TEXT, ticket TEXT UNIQUE,
        version INTEGER, status TEXT, slot TEXT, rules TEXT, events TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS edits(
        token TEXT PRIMARY KEY, merchant TEXT, expires REAL, data TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS merchant_bookings ON bookings(merchant,status)")


@contextmanager
def transaction():
    with closing(sqlite3.connect(handoff.path(), timeout=5)) as db, db:
        setup(db)
        db.execute("BEGIN IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("DELETE FROM edits WHERE expires<=?", (time.time(),))
        yield db


def event(action, actor, slot):
    return dict(action=action, actor=actor, at=int(time.time()), date=slot["date"], start=slot["start"])


def register(db, merchant, ticket, slot, rules):
    setup(db)
    ref = "BK-" + secrets.token_hex(8).upper()
    db.execute("INSERT INTO bookings VALUES(?,?,?,1,'confirmed',?,?,?)",
               (ref, merchant, ticket, json.dumps(slot), rules.model_dump_json(),
                json.dumps([event("confirmed","customer",slot)])))
    return ref


def past(slot):
    today = rojak.today_anchor()
    day = date.fromisoformat(slot["date"])
    if day != today:
        return day < today
    if os.getenv("DEMO_ANCHOR_DATE"):
        return False
    return slot["start"] <= datetime.now(ZoneInfo("Asia/Kuala_Lumpur")).strftime("%H:%M")


def public(row):
    slot = json.loads(row["slot"])
    status = row["status"]
    if status == "confirmed" and past(slot):
        status = "past"
    return dict(reference=row["reference"], version=row["version"], status=status,
                **slot, events=json.loads(row["events"]))


def lookup(db, merchant, ref):
    row = db.execute("SELECT * FROM bookings WHERE merchant=? AND reference=?", (merchant,ref)).fetchone()
    if not row:
        raise WorkflowError("Booking not found. Check the private booking code.")
    return row


def options(db, row, temporal, limit=None):
    slot = json.loads(row["slot"])
    rules = rojak.SchedulingConfig.model_validate_json(row["rules"])
    occupied = [json.loads(r[0]) for r in db.execute(
        """SELECT slot FROM chats WHERE merchant=? AND ticket<>? AND slot IS NOT NULL
           AND (confirmed=1 OR expires>?)""", (row["merchant"],row["ticket"],time.time()))]
    available = rojak.generate_slots(slot["service"], temporal, rules, occupied, limit=None)
    return [s for s in available if (s["date"],s["start"]) != (slot["date"],slot["start"])][:limit]


def exact(day, start=None):
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
        if start is not None and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",start):
            raise ValueError
    except (TypeError,ValueError):
        raise WorkflowError("Use YYYY-MM-DD and a valid 24-hour time.")
    return dict(anchorDate=day, preferredTime=start, preferredWindow="anytime", ambiguityFlags=[])


def ensure_current(row, version):
    if row["version"] != version or public(row)["status"] != "confirmed":
        raise WorkflowError("Booking changed or is no longer active. Refresh and try again.")


def change(db, row, version, actor, replacement=None):
    ensure_current(row, version)
    slot = json.loads(row["slot"])
    events = json.loads(row["events"])
    status = "cancelled"
    if replacement is not None:
        available = options(db, row, exact(replacement["date"], replacement["start"]))
        if not available:
            raise WorkflowError("That time is unavailable. The original appointment is unchanged.")
        slot.update(available[0])
        status = "confirmed"
    events.append(event("rescheduled" if replacement else "cancelled", actor, slot))
    changed = db.execute("UPDATE chats SET slot=? WHERE merchant=? AND ticket=? AND confirmed=1 AND slot IS NOT NULL",
                         (json.dumps(slot) if replacement else None, row["merchant"],row["ticket"]))
    if changed.rowcount != 1:
        raise WorkflowError("Calendar mismatch. No changes were made.")
    db.execute("UPDATE bookings SET version=version+1,status=?,slot=?,events=? WHERE reference=?",
               (status,json.dumps(slot),json.dumps(events),row["reference"]))
    return public(lookup(db,row["merchant"],row["reference"]))


def merchant_action(merchant, request):
    with transaction() as db:
        if request.action == "list":
            return {"bookings":[public(r) for r in db.execute(
                "SELECT * FROM bookings WHERE merchant=? ORDER BY rowid DESC",(merchant,))],
                "today":rojak.today_anchor().isoformat()}
        row = lookup(db,merchant,request.reference.upper())
        ensure_current(row,request.version)
        if request.action == "options":
            return {"options":options(db,row,exact(request.day))}
        replacement = None
        if request.action == "reschedule":
            if not request.start:
                raise WorkflowError("Select a replacement time.")
            replacement = {"date":request.day,"start":request.start}
        return change(db,row,request.version,"merchant",replacement)


def has_hold(merchant, ticket):
    if not isinstance(ticket, str):
        return True
    with transaction() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chats'").fetchone():
            return False
        return bool(db.execute("""SELECT 1 FROM chats WHERE merchant=? AND ticket=?
            AND confirmed=0 AND expires>? AND slot IS NOT NULL""", (merchant,ticket,time.time())).fetchone())


def move_request(text, visit=None):
    """A service like 'Oil Change' is not itself a request to move a booking."""
    if visit and re.search(r"\b(?:change|tukar)\b", text, re.I):
        from .appointments import settings
        try:
            aliases = settings(visit.get("data")).nlu.serviceAliases
        except WorkflowError:
            # Invalid drafts should still allow management of a saved booking.
            aliases = {}
        names = [name for service, other in aliases.items() for name in (service, *other)
                 if len(name.split()) > 1 and re.search(r"\b(?:change|tukar)\b", name, re.I)]
        for name in sorted(names, key=len, reverse=True):
            pattern = r"\b" + r"\s+".join(map(re.escape, name.split())) + r"\b"
            text = re.sub(pattern, "service", text, flags=re.I)
    return bool(MOVE.search(text))


def route(text, state, visit=None):
    if state.get("manageTicket") or re.search(r"\bBK-", text, re.I):
        return True
    key = followups.clean(text).rstrip("?")
    return bool((VISIT.search(key) and (move_request(key, visit) or CANCEL.search(key)))
                or re.fullmatch(r"(?:please |boleh |nak )?check (?:my |existing )?(?:appointment|booking|tempahan|appt)(?: saya)?", key)
                or re.match(r"(?:(?:nak|tolong|boleh|can i|i want to|please) )*reschedule\b", key))


def requested_time(text, previous=None):
    # Keep only structured fields while waiting for a private code.
    previous = previous or {}
    current = rojak.parse_temporal(text)
    if previous.get("dateChoices") and current["raw"] == "unspecified":
        picked = date_order.selected(text, previous["dateChoices"])
        if not picked:
            return previous
        resolved = dict(previous, raw=picked, anchorDate=picked)
        resolved.pop("dateChoices")
        resolved["ambiguityFlags"] = [f for f in previous["ambiguityFlags"] if f != "ambiguous date order"]
        return resolved
    if current["raw"] == "unspecified" and previous:
        current = rojak.parse_temporal(text, previous.get("preferredWindow","anytime"))
        if not current["preferredTime"] and current["preferredWindow"] == "anytime" and current["ambiguityFlags"] == ["no explicit date"]:
            return previous
        if previous["raw"] not in ("unspecified","invalid","conflicting"):
            current.update(anchorDate=previous["anchorDate"],raw=previous["raw"])
            current["ambiguityFlags"] = [f for f in current["ambiguityFlags"] if f != "no explicit date"]
    return current


def menu(session, item):
    lines = [f"Available on {session['day']} for {item['service']} in {item['area']}:"]
    lines.extend(f"{i}. {s['start']}-{s['end']}" for i,s in enumerate(session["choices"],1))
    return "\n".join(lines) + "\nChoose a number or ask for more times. Your original booking stays until you confirm."


def describe(item):
    return f"{item['service']} in {item['area']} on {item['date']} at {item['start']}"


def customer(merchant, text, token, visit=None):
    moving = move_request(text, visit)
    with transaction() as db:
        session = {}
        if token:
            old = db.execute("SELECT data FROM edits WHERE token=? AND merchant=?", (token,merchant)).fetchone()
            if not old:
                return "This request expired. Start again with your booking code.", None
            session = json.loads(old[0])
            db.execute("DELETE FROM edits WHERE token=?", (token,))

        def wait(answer):
            fresh = secrets.token_urlsafe(24)
            db.execute("INSERT INTO edits VALUES(?,?,?,?)", (fresh,merchant,time.time()+600,json.dumps(session)))
            return answer, fresh

        key = text.casefold().strip().rstrip("!.")
        clean = followups.clean(text)
        pending = session.pop("pending", None)
        selected = session.pop("selected", None)
        if (clean in {"stop","back","keep","no","tak jadi","x jadi","jangan","never mind","nevermind","release","keep original","keep it"}
                or WITHDRAW.search(clean)
                or re.fullmatch(r"(?:tak|x) jadi (?:tukar|ubah|reschedule|cancel|batal)|keep (?:the |my )?original (?:time|booking|slot)|kekal (?:masa|slot) asal", clean)):
            return "No changes made. Your original booking stays as it was.", None
        if POLICY.search(clean):
            session = {k:v for k,v in session.items() if k in ("ref","version")}
            return wait("The merchant will need to confirm any fees or refund terms. No changes made. Reply CANCEL, RESCHEDULE or STOP.")
        if CANCEL.search(clean) and moving:
            session = {k:v for k,v in session.items() if k in ("ref","version")}
            return wait("Would you like to cancel or reschedule? No changes made.")
        refs = REFERENCE.findall(text)
        if len(refs) > 1:
            return wait("Please give just one booking code.")
        if refs:
            ref = refs[0].upper()
            if session.get("ref") and session["ref"] != ref:
                session = {}
            session["ref"] = ref
        elif re.search(r"\bBK-",text,re.I):
            return wait("That code looks incomplete. Please enter the full booking code.")
        if not session.get("ref"):
            if CANCEL.search(clean):
                session = {"action":"cancel"}
            elif moving:
                session["action"] = "move"
            if session.get("action") == "move":
                session["requested"] = requested_time(clean,session.get("requested"))
                session["same"] = bool(SAME_TIME.search(clean))
            return wait("Please send the private BK- code from your confirmation. Send STOP to leave.")
        try:
            row = lookup(db,merchant,session["ref"])
        except WorkflowError:
            return "Booking not found. Check your code and start again.", None
        item = public(row)
        if item["status"] != "confirmed":
            return f"This booking is {item['status']}. It cannot be changed.", None
        if session.setdefault("version",item["version"]) != item["version"]:
            return "This booking has changed. Check it again with your code.", None
        if key in CONFIRM_CANCEL and pending == "cancel":
            change(db,row,item["version"],"customer")
            return f"Cancelled {describe(item)}. The time has been released.", None
        if key in CONFIRM_MOVE and pending == "move":
            try:
                result = change(db,row,item["version"],"customer",selected)
            except WorkflowError:
                session["choices"] = []
                return wait("That time is no longer available. Your original booking remains. Try another date.")
            return f"Rescheduled to {describe(result)}. Keep your original booking code.", None
        if key in CONFIRM_CANCEL | CONFIRM_MOVE:
            if pending == "cancel":
                session["pending"] = "cancel"
                return wait("No change made. Reply CONFIRM CANCEL to cancel or KEEP to leave it unchanged.")
            return wait("No change made. Choose a time again, request CANCEL or reply STOP.")
        choices = session.get("choices",[])
        choice = followups.selection(text,len(choices)) if choices else None
        if CANCEL.search(key):
            session.update(action="cancel",choices=[])
        elif moving:
            session.update(action="move")
        if session.get("action") == "cancel":
            session.update(pending="cancel")
            return wait(f"Cancel {describe(item)}? Reply CONFIRM CANCEL to cancel or KEEP to leave it unchanged.")
        if session.get("action") != "move":
            return wait(f"Confirmed: {describe(item)}. Reply RESCHEDULE, CANCEL or STOP.")
        if choice is not None:
            if not 1 <= choice <= len(choices):
                return wait("Choose a listed number or send another date.")
            selected = choices[choice-1]
            session.update(selected=selected,pending="move")
            return wait(f"Move to {selected['date']} at {selected['start']}? Reply CONFIRM to recheck and move, "
                        "or KEEP. The new time is not reserved yet.")
        if choices and MORE.fullmatch(clean):
            later = [s for s in options(db,row,exact(session["day"])) if s["start"] > choices[-1]["start"]]
            if not later:
                return wait("No later openings that day. Pick a previous number, send another date or reply KEEP.")
            session["choices"] = later[:3]
            session["window"] = "anytime"
            return wait(menu(session,item))
        temporal = requested_time(REFERENCE.sub("",text), session.pop("requested", None))
        same = session.pop("same", False) or SAME_TIME.search(clean)
        if temporal["raw"] == "unspecified" and session.get("day") and not refs:
            temporal = rojak.parse_temporal(text,session.get("window","anytime"))
        if same and not temporal["preferredTime"]:
            temporal["preferredTime"] = item["start"]
        if temporal.get("dateChoices"):
            session.update(requested=temporal, choices=[])
            if re.search(r"\b(tukar|ubah|pinda|nak|petang|pagi|pukul)\b", clean):
                session["ms"] = True
            ms = session.get("ms", False)
            notice = "Tempahan asal masih kekal." if ms else "Your original booking is unchanged."
            return wait(date_order.prompt(temporal["dateChoices"], ms) + "\n" + notice)
        if temporal["raw"] == "unspecified" and (temporal["preferredTime"] or temporal["preferredWindow"] != "anytime"):
            temporal["anchorDate"] = session.get("day",item["date"])
            temporal["ambiguityFlags"] = [f for f in temporal["ambiguityFlags"] if f != "no explicit date"]
        if temporal["ambiguityFlags"]:
            if temporal["ambiguityFlags"] != ["no explicit date"]:
                session["choices"] = []
                return wait("I couldn't verify that date or time. Please send one date and time, e.g. 'lusa 2pm'. Your visit is unchanged.")
            if choices:
                return wait("Pick a listed number again, send a new date, or reply KEEP. Your visit is unchanged.")
            return wait(f"Current visit: {describe(item)}. What new date and time would suit you? Try 'esok petang'.")
        session.update(day=temporal["anchorDate"],window=temporal["preferredWindow"],choices=options(db,row,temporal,3))
        if not session["choices"]:
            return wait("No matching times. The original booking remains. Try another day or STOP.")
        return wait(menu(session,item))
