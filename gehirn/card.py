# SPDX-License-Identifier: AGPL-3.0-or-later
"""Object card of a plan (`object-card.v1`): 14 fields, each with an honest state, derived from the snapshot. Pure: no clock, no I/O.

WHAT: `build_card(snapshot, point_id, redact)` turns ONE plan point of the graph snapshot into a card: what / where / when / who / origin / purpose /
      links / progress / target / cost / eta / confidence / objections / missing. Every field is `known`, `unknown`, `not_applicable`, `stale`
      or `conflicting`, and says where it was read (`provenance`, `file:line`). `card_json` is the answer of the route `card/<point id>.json`,
      `validate` is the strict check of the contract, `answer` answers a question from cards alone.
WHY SO:
  * The plan text is read from the snapshot, never from the file again, and it is REDACTED WHOLE (`graph.context_remembered`: every line in the
    context of its text) BEFORE a line is parsed or cut. A value is only shortened after that (`_clip`).
  * A missing line is `unknown`, never a guess: no field is ever derived from a file name, no origin is "decision", no total grade is made of
    evidence / risk / privacy, no cost is 0 because it is missing.
  * A source that was cut at its end gives no text at all (like `boards.file_html`): its text fields are `unknown`.
  * A withheld plan has no point (the collector leaves it out), so it has no card; the route cannot tell it from an invented id.
  * A value is data: a title like `<img ...>` or a goal like `$(...)` is kept as text and never run; the browser draws it with textContent.
USAGE: not a command. The server calls `card_json`; tests call `build_card`, `cards`, `validate`, `answer`. The lines of a plan are documented
      in docs/METHOD.md ("Card lines of a plan").
PITFALLS:
  * The first line with a label wins (`Updated:` twice: the first counts). Labels are case sensitive and start in column 0.
  * `when.timezone` is always null: the times are the local time of the collector.
  * `Visibility: withheld` hides the plan, not its mention in the text of another readable plan (docs/METHOD.md, known limit).
"""
import json
import re
from datetime import datetime

from . import graph

SCHEMA = "object-card.v1"
FIELDS = ("what", "where", "when", "who", "origin", "purpose", "links", "progress", "target", "cost", "eta", "confidence", "objections", "missing")
STATES = ("known", "unknown", "not_applicable", "stale", "conflicting")
ORIGIN_KINDS = ("quoted_unverified", "recommendation", "other")  # never "decision": a quote of the owner is not a decision
ROLE_NAMES = ("lead", "operator", "builder", "reviewer", "red-team")
ROLE_KEYS = ("author", "executor", "reviewer", "owner")
CONFIDENCE_KEYS = ("evidence", "risk", "privacy")
PANEL_KEYS = ("suggestions", "braindumps", "age_min")
VALUE_MAX = 200  # characters of one value on a card, cut AFTER the redaction
LINKS_MAX = 500  # links on a card (sorted by direction, kind, name); a plan has at most as many lines as the snapshot has points
ACCESS = "signed_in"  # the route is behind the session

STAMP_FORMAT = "%Y-%m-%d %H:%M"
STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", re.ASCII)
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
REPO_RE = re.compile(r"[A-Za-z0-9._-]+", re.ASCII)
BRANCH_RE = re.compile(r"[A-Za-z0-9._/-]{1,100}", re.ASCII)
COMMIT_RE = re.compile(r"[0-9a-f]{7,64}", re.ASCII)
PROGRESS_RE = re.compile(r"(\d{1,9}) of (\d{1,9}) (\S.*)", re.ASCII)
COST_RE = re.compile(r"(\d{1,9}(?:\.\d{1,3})?) (agent-h|min)", re.ASCII)
ETA_RE = re.compile(r"(\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})(?:, if (\S.*))?", re.ASCII)
REJECTED_RE = re.compile(r"Rejected (\d{4}-\d{2}-\d{2}) (\S.*)", re.ASCII)
NOT_APPLICABLE = "n/a"
SOURCE_ID_RE = re.compile(r"[mrtgpa][0-9a-f]{12}", re.ASCII)


# ---------------------------------------------------------------- reading the plan text
def _prepare(text, redact):
    """The lines of a source text, redacted WHOLE (every line in the context of its text) before anything is parsed or cut.
    None when the text cannot be redacted whole (fail closed)."""
    return graph.context_remembered(text, redact)


def _clip(text, n=VALUE_MAX):
    """Shorten text that is ALREADY redacted (`_prepare`). Never call this on raw text."""
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _labelled(lines, label):
    """(value, line number) of the first line `Label: value` with a value, else None. `lines` are redacted."""
    prefix = label + ":"
    for number, line in enumerate(lines, 1):
        if line.startswith(prefix) and line[len(prefix):].strip():
            return line[len(prefix):].strip(), number
    return None


def _stamp_ok(text):
    if not STAMP_RE.fullmatch(text or ""):
        return False
    try:
        datetime.strptime(text, STAMP_FORMAT)
    except ValueError:
        return False
    return True


def _date_ok(text):
    if not DATE_RE.fullmatch(text or ""):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _field(snapshot_stand, state, value=None, provenance=(), values=None):
    out = {"state": state, "value": value, "provenance": list(provenance), "collected": snapshot_stand, "access": ACCESS}
    if values is not None:
        out["values"] = values
    return out


# ---------------------------------------------------------------- the derivations, one per field
def _is_stale(updated, checked):
    """True when `Checked:` lies before `Updated:` (both valid): the proof is older than its source."""
    if not (_stamp_ok(updated) and _stamp_ok(checked)):
        return False
    return datetime.strptime(checked, STAMP_FORMAT) < datetime.strptime(updated, STAMP_FORMAT)


def _progress_parts(raw):
    """(done, total, definition) of `N of M <definition>` when it is sane (N <= M, M >= 1, a definition), else None."""
    m = PROGRESS_RE.fullmatch(raw)
    if m and int(m.group(1)) <= int(m.group(2)) and int(m.group(2)) >= 1:
        return int(m.group(1)), int(m.group(2)), m.group(3).strip()
    return None


def _progress_text(raw):
    """The value of a `Progress:` line as one comparable text: whitespace folded; a sane value is written in its canonical form."""
    parts = _progress_parts(raw)
    return "%d of %d %s" % parts if parts else " ".join(raw.split())


def _task_progress(snapshot, plan_id, redact):
    """[(value text, source)] of the `Progress:` line of every task that builds on the plan (line type builds-on). A task text that was cut, or
    cannot be redacted whole, says nothing."""
    out = []
    for line in snapshot["linien"]:
        if line["z"] != plan_id or line["k"] != "builds-on":
            continue
        for title, text, cut in snapshot["texte"].get(line["q"]) or []:
            if not title.endswith("/TASK.md") or cut or len(text) > graph.FILE_MAX:
                continue
            lines = _prepare(text, redact)
            found = _labelled(lines, "Progress") if lines is not None else None
            if found:
                out.append((_progress_text(found[0]), "%s:%d" % (redact(title), found[1])))
    return sorted(set(out), key=lambda x: x[1])


def _conflicts(plan_progress, plan_source, task_progress):
    """The list of {value, source} (plan first) when a task claims another progress than the plan, else []."""
    differing = [(value, source) for value, source in task_progress if value != plan_progress]
    if plan_progress is None or not differing:
        return []
    return [{"value": _clip(plan_progress), "source": plan_source}] + [{"value": _clip(v), "source": s} for v, s in differing]


def _derive(snapshot, point, lines, file, task_progress, stand):
    """The 14 fields of one plan. `lines` = the redacted lines of the plan text, or None when the text may not be shown."""
    def at(number):
        return "%s:%d" % (file, number)

    def unknown():
        return _field(stand, "unknown")

    def label(name):
        return _labelled(lines, name) if lines is not None else None

    fields = {}
    title = None
    if lines and lines[0].startswith("# "):
        heading = lines[0][2:].strip()
        prefix = point["name"] + ":"
        title = _clip(heading[len(prefix):].strip() if heading.startswith(prefix) else heading)
    fields["what"] = _field(stand, "known", {"name": point["name"], "title": title or None}, [at(1)])

    repo = label("Repo")
    if repo and REPO_RE.fullmatch(repo[0]):
        branch, commit = label("Branch"), label("Commit")
        value = {"repo": repo[0], "branch": branch[0] if branch and BRANCH_RE.fullmatch(branch[0]) else None,
                 "commit": commit[0] if commit and COMMIT_RE.fullmatch(commit[0]) else None}
        prov = [at(repo[1])] + [at(x[1]) for x, ok in ((branch, value["branch"]), (commit, value["commit"])) if x and ok]
        fields["where"] = _field(stand, "known", value, prov)
    else:
        fields["where"] = unknown()

    updated, created, checked = label("Updated"), label("Created"), label("Checked")
    if updated and _stamp_ok(updated[0]):
        value = {"changed": updated[0], "created": created[0] if created and _stamp_ok(created[0]) else None,
                 "checked": checked[0] if checked and _stamp_ok(checked[0]) else None, "timezone": None}
        prov = [at(updated[1])] + [at(x[1]) for x, ok in ((created, value["created"]), (checked, value["checked"])) if x and ok]
        fields["when"] = _field(stand, "known", value, prov)
    else:
        fields["when"] = unknown()

    roles = label("Roles")
    if roles:
        parsed = {key: None for key in ROLE_KEYS}
        for part in roles[0].split(";"):
            key, _, name = part.partition("=")
            if key.strip() in parsed and name.strip() in ROLE_NAMES:
                parsed[key.strip()] = name.strip()  # anything else is null and kept nowhere
        fields["who"] = _field(stand, "known", parsed, [at(roles[1])]) if any(parsed.values()) else unknown()
    else:
        fields["who"] = unknown()

    origin, reading = label("Origin"), label("Reading")
    if origin:
        kind = "quoted_unverified" if "[owner]" in origin[0] else ("recommendation" if "[proposal]" in origin[0] else "other")
        fields["origin"] = _field(stand, "known", {"kind": kind, "quote": _clip(origin[0]), "reading": _clip(reading[0]) if reading else None},
                                  [at(origin[1])] + ([at(reading[1])] if reading else []))
    else:
        fields["origin"] = unknown()

    goal, acceptance = label("Goal"), label("Acceptance")
    if goal or acceptance:
        fields["purpose"] = _field(stand, "known", {"goal": _clip(goal[0]) if goal else None, "acceptance": _clip(acceptance[0]) if acceptance else None},
                                   [at(x[1]) for x in (goal, acceptance) if x])
    else:
        fields["purpose"] = unknown()

    fields["links"] = unknown()  # filled by build_card from the lines of the snapshot

    progress = label("Progress")
    found = _conflicts(_progress_text(progress[0]), at(progress[1]), task_progress) if progress else []
    parsed = _progress_parts(progress[0]) if progress else None
    if found:
        fields["progress"] = _field(stand, "conflicting", None, [x["source"] for x in found], found)
    elif progress and progress[0] == NOT_APPLICABLE:
        fields["progress"] = _field(stand, "not_applicable", None, [at(progress[1])])
    elif parsed:
        fields["progress"] = _field(stand, "known", {"done": parsed[0], "total": parsed[1], "definition": _clip(parsed[2]),
                                                     "text": _clip(_progress_text(progress[0]))}, [at(progress[1])])
    else:
        fields["progress"] = unknown()

    target, delivered = label("Target"), label("Delivered")
    if target and target[0] == NOT_APPLICABLE:
        fields["target"] = _field(stand, "not_applicable", None, [at(target[1])])
    elif target or delivered:
        fields["target"] = _field(stand, "known", {"target": _clip(target[0]) if target else None, "delivered": _clip(delivered[0]) if delivered else None},
                                  [at(x[1]) for x in (target, delivered) if x])
    else:
        fields["target"] = unknown()

    cost = label("Cost")
    if cost and cost[0] == NOT_APPLICABLE:
        fields["cost"] = _field(stand, "not_applicable", None, [at(cost[1])])
    elif cost and COST_RE.fullmatch(cost[0]):
        number, unit = COST_RE.fullmatch(cost[0]).groups()
        fields["cost"] = _field(stand, "known", {"amount": float(number) if "." in number else int(number), "unit": unit}, [at(cost[1])])
    else:
        fields["cost"] = unknown()  # a missing or unreadable cost is not "0"

    eta = label("Eta")
    m = ETA_RE.fullmatch(eta[0]) if eta else None
    if eta and eta[0] == NOT_APPLICABLE:
        fields["eta"] = _field(stand, "not_applicable", None, [at(eta[1])])
    elif m and _date_ok(m.group(1)) and _date_ok(m.group(2)) and m.group(1) <= m.group(2):
        fields["eta"] = _field(stand, "known", {"from": m.group(1), "to": m.group(2), "condition": _clip(m.group(3)) if m.group(3) else None},
                               [at(eta[1])])
    else:
        fields["eta"] = unknown()  # "not computable" and everything else

    proofs = {key: label(key.capitalize()) for key in CONFIDENCE_KEYS}
    if any(proofs.values()):
        value = {key: _clip(x[0]) if x else None for key, x in proofs.items()}  # three separate statements, no total grade
        prov = [at(x[1]) for x in proofs.values() if x]
        if _is_stale(updated[0] if updated else None, checked[0] if checked else None):
            fields["confidence"] = _field(stand, "stale", value, prov + [at(checked[1])])
        else:
            fields["confidence"] = _field(stand, "known", value, prov)
    else:
        fields["confidence"] = unknown()

    objections = []
    for number, line in enumerate(lines or [], 1):
        m = REJECTED_RE.fullmatch(line)
        if m and _date_ok(m.group(1)):
            objections.append({"kind": "rejected", "date": m.group(1), "text": _clip(m.group(2).strip()), "source": at(number)})
        elif line.startswith("Objection:") and line[len("Objection:"):].strip():
            objections.append({"kind": "objection", "date": None, "text": _clip(line[len("Objection:"):].strip()), "source": at(number)})
    fields["objections"] = (_field(stand, "known", [{k: v for k, v in o.items() if k != "source"} for o in objections], [o["source"] for o in objections])
                            if objections else unknown())  # no line is "unknown", not "no objections"

    missing = label("Missing")
    if missing:
        parts = [x.strip() for x in missing[0].split("|")]
        info = parts[0]
        role = next((x[len("role:"):].strip() for x in parts[1:] if x.startswith("role:")), None)
        nxt = next((x[len("next:"):].strip() for x in parts[1:] if x.startswith("next:")), None)
        fields["missing"] = _field(stand, "known", {"info": _clip(info), "role": role if role in ROLE_NAMES else None, "next": _clip(nxt) if nxt else None},
                                   [at(missing[1])])
    else:
        fields["missing"] = unknown()
    return {name: fields[name] for name in FIELDS}


def _links(snapshot, plan_id):
    points = snapshot["punkte"]
    found = []
    for line in snapshot["linien"]:
        if line["q"] == plan_id:
            direction, other = "out", points.get(line["z"])
        elif line["z"] == plan_id:
            direction, other = "in", points.get(line["q"])
        else:
            continue
        if other is not None:
            found.append((direction, line["k"], other["name"], line["f"]))
    found.sort()
    return found


def _links_field(found, redact, stand):
    items = [{"direction": d, "kind": k, "other": redact(o), "found_at": redact(f)} for d, k, o, f in found[:LINKS_MAX]]
    if not items:
        return _field(stand, "unknown")
    return _field(stand, "known", items, [x["found_at"] for x in items])


def _age_min(snapshot, point):
    """Minutes between the change time of the plan and the collection time, both to the minute; None when the collector has no change time."""
    changed, stand = graph.collector_time(point.get("mtime")), graph.collector_time(snapshot.get("stand"))
    if changed is None or stand is None:
        return None
    return max(0, graph.minutes_between(changed, stand.replace(second=0, microsecond=0)))


# ---------------------------------------------------------------- the card
def build_card(snapshot, point_id, redact):
    """The card of one plan point, or None when there is no such plan point (an unknown id, another sort, a withheld plan: all the same)."""
    point = (snapshot.get("punkte") or {}).get(point_id)
    if point is None or point["sorte"] != "p":
        return None
    stand = redact(str(snapshot.get("stand")))
    parts = (snapshot.get("texte") or {}).get(point_id) or []
    title, text, cut = parts[0] if parts else ("plans/" + point["name"] + ".md", "", True)
    file = redact(title)
    shown = None
    if text and not cut and len(text) <= graph.FILE_MAX:
        shown = _prepare(text, redact)  # None: cannot be redacted whole
    safe_point = dict(point, name=redact(point["name"]))
    fields = _derive(snapshot, safe_point, shown, file, _task_progress(snapshot, point_id, redact) if shown is not None else [], stand)
    fields["links"] = _links_field(_links(snapshot, point_id), redact, stand)
    counts = (snapshot.get("eingaenge") or {}).get(point_id) or {}
    return {"schema": SCHEMA, "id": point_id, "type": "plan", "title": fields["what"]["value"]["title"] or fields["what"]["value"]["name"], "as_of": stand,
            "panel": {"suggestions": int(counts.get("suggestions", 0)), "braindumps": int(counts.get("braindumps", 0)), "age_min": _age_min(snapshot, point)},
            "fields": fields}


def cards(snapshot, redact):
    """{point id: card} of every plan point of the snapshot."""
    out = {}
    for point_id, point in (snapshot.get("punkte") or {}).items():
        built = build_card(snapshot, point_id, redact) if point["sorte"] == "p" else None
        if built is not None:
            out[point_id] = built
    return out


def card_json(snapshot, point_id, redact):
    """The body of the route `card/<point id>.json` (ASCII, `<`, `>`, `&` escaped), or None: the server then answers exactly as for an invented id."""
    card = build_card(snapshot, point_id, redact) if isinstance(point_id, str) and SOURCE_ID_RE.fullmatch(point_id) else None
    if card is None:
        return None
    raw = json.dumps(card, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    out = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode("ascii")
    if len(out) >= graph.JSON_MAX:
        raise graph.GraphError("card too large: %d bytes, limit %d" % (len(out), graph.JSON_MAX))
    return out


# ---------------------------------------------------------------- the contract
def validate(card):
    """[] when the card keeps the contract `object-card.v1`, else the list of faults. Strict: an unknown key anywhere is a fault."""
    errors = []
    if not isinstance(card, dict):
        return ["card is not an object"]
    if set(card) != {"schema", "id", "type", "title", "as_of", "panel", "fields"}:
        errors.append("card keys: %s" % sorted(card))
    if card.get("schema") != SCHEMA:
        errors.append("schema")
    if card.get("type") != "plan":
        errors.append("type")
    if not isinstance(card.get("id"), str) or not SOURCE_ID_RE.fullmatch(card.get("id") or ""):
        errors.append("id")
    for key in ("title", "as_of"):
        if not isinstance(card.get(key), str):
            errors.append(key)
    panel = card.get("panel")
    if not isinstance(panel, dict) or set(panel) != set(PANEL_KEYS):
        errors.append("panel keys")
    else:
        for key in ("suggestions", "braindumps"):
            if not isinstance(panel[key], int) or isinstance(panel[key], bool) or panel[key] < 0:
                errors.append("panel." + key)
        if panel["age_min"] is not None and (not isinstance(panel["age_min"], int) or isinstance(panel["age_min"], bool) or panel["age_min"] < 0):
            errors.append("panel.age_min")
    fields = card.get("fields")
    if not isinstance(fields, dict) or tuple(fields) != FIELDS:
        return errors + ["fields: need exactly %d keys in order" % len(FIELDS)]
    for name, field in fields.items():
        errors += ["%s: %s" % (name, e) for e in _validate_field(name, field)]
    return errors


def _validate_field(name, field):
    if not isinstance(field, dict):
        return ["not an object"]
    state = field.get("state")
    allowed = {"state", "value", "provenance", "collected", "access"} | ({"values"} if state == "conflicting" else set())
    errors = ["keys %s" % sorted(field)] if set(field) != allowed else []
    if state not in STATES:
        return errors + ["state %r" % (state,)]
    provenance, value = field.get("provenance"), field.get("value")
    if not isinstance(provenance, list) or not all(isinstance(x, str) and x for x in provenance):
        errors.append("provenance")
        provenance = []
    if not isinstance(field.get("collected"), str) or field.get("access") != ACCESS:
        errors.append("collected/access")
    if state in ("known", "stale"):
        if value is None or not provenance:
            errors.append("%s needs value and provenance" % state)
    elif state == "unknown":
        if value is not None or provenance:
            errors.append("unknown has value null and no provenance")
    elif state == "not_applicable":
        if value is not None or not provenance:
            errors.append("not_applicable has value null and a provenance")
    elif state == "conflicting":
        values = field.get("values")
        if value is not None or not isinstance(values, list) or len(values) < 2 \
                or not all(isinstance(v, dict) and set(v) == {"value", "source"} for v in values):
            errors.append("conflicting has value null and at least two {value, source}")
    if state in ("known", "stale") and value is not None:
        if name == "origin" and (not isinstance(value, dict) or value.get("kind") not in ORIGIN_KINDS):
            errors.append("origin.kind")
        if name == "confidence" and (not isinstance(value, dict) or set(value) != set(CONFIDENCE_KEYS)):
            errors.append("confidence has three statements and no total")
        if name == "cost" and (not isinstance(value, dict) or not isinstance(value.get("amount"), (int, float)) or isinstance(value.get("amount"), bool)):
            errors.append("cost.amount")
    return errors


# ---------------------------------------------------------------- questions, answered from cards alone
def _by_name(cards_by_id, name):
    return next((c for c in cards_by_id.values() if c["fields"]["what"]["value"]["name"] == name), None)


def answer(cards_by_id, question):
    """Answers a question from the cards alone (`cards_by_id` = the result of `cards`), nothing else is read. `question` is a dict:
      {"ask": "title", "title": T}                      -> [{"id", "name"}] of the plans whose title is exactly T
      {"ask": "field", "plan": NAME, "field": F}        -> the field F of that plan's card (state, value, provenance ...)
      {"ask": "incoming", "plan": NAME, "kinds": [...]} -> the sorted names of the points that link to the plan with one of the kinds
      {"ask": "changed", "plan": NAME}                  -> {"value", "source"} of the change time (null value when unknown)
      {"ask": "conflicts", "plan": NAME}                -> {field: values} of every field in the state conflicting
    An unknown plan gives None: nothing is invented."""
    ask = question.get("ask")
    if ask == "title":
        return sorted(({"id": c["id"], "name": c["fields"]["what"]["value"]["name"]} for c in cards_by_id.values() if c["title"] == question["title"]),
                      key=lambda x: x["name"])
    card = _by_name(cards_by_id, question.get("plan"))
    if card is None:
        return None
    fields = card["fields"]
    if ask == "field":
        return fields.get(question["field"])
    if ask == "incoming":
        links = fields["links"]["value"] or []
        return sorted({x["other"] for x in links if x["direction"] == "in" and x["kind"] in question["kinds"]})
    if ask == "changed":
        when = fields["when"]
        return {"value": (when["value"] or {}).get("changed"), "source": when["provenance"][0] if when["provenance"] else None}
    if ask == "conflicts":
        return {name: f["values"] for name, f in fields.items() if f["state"] == "conflicting"}
    return None
