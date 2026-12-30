"""Short-lived, single-use server memory before the Appointment node."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import rojak
from .engine import WorkflowError


def path():
    return os.getenv("TEST_CALENDAR_DB") or Path(__file__).resolve().parents[1] / "test-calendar.sqlite3"


def revision(flow, node_id):
    nodes = [{k: n.get(k) for k in ("id", "type", "data")} for n in flow["nodes"] if isinstance(n, dict)]
    return hashlib.sha256(json.dumps([node_id, nodes, flow.get("edges")], sort_keys=True).encode()).hexdigest()


def target(graph, flow, start):
    # Do not silently combine two merchants' configurations or guess a branch.
    stack, visited, appointments = [start], set(), []
    edges = {}
    for edge in flow.get("edges", []):
        if isinstance(edge, dict) and isinstance(edge.get("source"), str) and isinstance(edge.get("target"), str):
            edges.setdefault(edge["source"], []).append(edge["target"])
    while stack:
        key = stack.pop()
        if key in visited or key not in graph.nodes:
            continue
        visited.add(key)
        node = graph.nodes[key]
        if node["type"] == "appointment":
            appointments.append(node)
        elif node["type"] != "end":
            stack.extend(edges.get(key, []))
    return appointments[0] if len(appointments) == 1 else None


def extract(cfg, text, prior, quoted_service):
    """Capture only canonical customer facts. Never import bot text or consent."""
    text = rojak.normalize(text)
    if rojak.declines_booking(text) or re.fullmatch(r"(?:cancel|tak jadi|start over|reset)[.!]?", text):
        return {}
    fields = dict(prior)
    recognized = rojak.run_nlu(text, cfg)
    if recognized["intent"] in {"cancel_appointment", "reschedule_appointment"}:
        return {}
    if recognized["service"]:
        fields["service"] = recognized["service"]
    elif not fields.get("service") and quoted_service:
        match = next((s for s in cfg.nlu.services if s.casefold() == quoted_service.strip().casefold()), None)
        if match:
            fields["service"] = match
    if recognized["location"]:
        fields["location"] = recognized["location"]
    elif re.search(r"\b(?:bukan|wrong area|not in|silap|bkn)\b", text):
        fields.pop("location", None)
    temporal = rojak.parse_temporal(text)
    if temporal["raw"] != "unspecified":
        for key in ("date", "preferredWindow", "preferredTime", "dateChoices", "dateNeedsTime"):
            fields.pop(key, None)
        if temporal.get("dateChoices"):
            fields["dateChoices"] = temporal["dateChoices"]
            fields["dateNeedsTime"] = any("time" in f for f in temporal["ambiguityFlags"])
        if not temporal["ambiguityFlags"]:
            fields["date"] = temporal["anchorDate"]
    if not set(temporal["ambiguityFlags"]) - {"no explicit date", "ambiguous date order"}:
        if temporal["preferredWindow"] != "anytime" or temporal.get("preferredTime"):
            fields.update(preferredWindow=temporal["preferredWindow"], preferredTime=temporal.get("preferredTime"))
    return fields


def transfer(merchant, flow, origin, token, destination=None, capture=None):
    """Atomically consume the old handoff and optionally issue one for the next node."""
    if not token and not capture:
        return None
    with closing(sqlite3.connect(path(), timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS handoffs(
            ticket TEXT PRIMARY KEY, merchant TEXT, revision TEXT, expires REAL, facts TEXT)""")
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        db.execute("DELETE FROM handoffs WHERE expires<=?", (now,))
        prior = {}
        if token:
            old = db.execute("SELECT facts FROM handoffs WHERE ticket=? AND merchant=? AND revision=?",
                             (token, merchant, revision(flow, origin))).fetchone()
            if not old:
                raise WorkflowError("This handoff expired or changed. Start a new conversation.")
            db.execute("DELETE FROM handoffs WHERE ticket=?", (token,))
            prior = json.loads(old[0])
        if destination is None:
            return prior
        facts = capture(prior)
        if facts:
            fresh = secrets.token_urlsafe(24)
            db.execute("INSERT INTO handoffs VALUES(?,?,?,?,?)",
                       (fresh, merchant, revision(flow, destination), now+1800, json.dumps(facts)))
            return fresh
    return None


def save(merchant, graph, flow, origin, token, destination, text, quoted_service):
    from .appointments import settings
    node = target(graph, flow, destination)
    if not node:
        return None
    cfg = settings(node.get("data"))
    return transfer(merchant, flow, origin, token, destination,
                    lambda prior: extract(cfg, text, prior, quoted_service))
