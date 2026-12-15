"""Saving the app's marks back into Expedition's marks file (marks.xml).

Expedition keeps its marks in C:\\ProgramData\\Expedition\\marks.xml:

    <marksdb version="1.0" creator="Expedition ...">
      <active ... />
      <marks>
        <mark id="1044" name="PSC 1: Partington Marine" group="CHPSC" lat="52.878333" lon="-4.405000"
              mob="false" lock="true" draw="true" />
        ...
      </marks>
      <routes>
        <route id="106" name="600">
          <mark id_mark="1124" pass="2" />       (routes refer to marks by id)
        ...

The app's marks are saved into one group. For each app mark, the mark in that
group that is the same one is updated; if there is none, a mark is added:

1. The Expedition mark it is linked to (expedition_id, set when it was
   imported, or by an earlier save), if that mark is in the group.
2. Otherwise a mark whose name is the app mark's name ("Causeway").
3. Otherwise a mark whose code is the app mark's ID: the last word of the name
   before any colon, so "PSC 1: Partington Marine" is mark 1 and "PSC O" is O.

A matched mark gets the app's position, unless it is already there to within
the app's rounding. Its name is kept (it is the owner's naming, like
"PSC 1: ..."), unless the two were named alike when linked (a mark imported
from Expedition; expedition_name records that name) and the mark has been
renamed in the app, and not in Expedition, since. An added mark is named "<ID>: <name>" ("AA: Carreg Y
Trai ...") or just the ID. START and FIN, the line centres a Race Officer
import adds, are left out. Marks in other groups, the group's other marks and
the routes are not touched, and nothing is deleted.

The file is changed by editing the text of just those <mark> tags and adding
lines before </marks>, so everything else stays byte for byte; the result is
parsed and checked before it is written.
"""

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

EXPEDITION_EXE = "Expedition.exe"

# The app keeps positions to 0.001' (about 1.9 m); Expedition to 0.000001°.
# A difference smaller than the app's rounding is no change, so saving marks
# that were only imported leaves Expedition's more precise values alone.
SAME_POSITION = 1e-5                           # degrees, about 1.1 m

# The start and finish line centres a Race Officer import adds (server/race_officer.py,
# "line" set). They are not marks, and move with each race's lines, so they are
# never saved to Expedition. The IDs cover an import from before "line" was recorded.
LINE_POINT_IDS = ("START", "FIN")


def is_line_point(mark):
    return bool(mark.get("line")) or str(mark.get("id", "")).strip().upper() in LINE_POINT_IDS


class SaveError(ValueError):
    pass


def expedition_running():
    """Is Expedition open? It would overwrite the file with the marks it has in memory."""
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXPEDITION_EXE}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return EXPEDITION_EXE.lower() in out.lower()


def file_marks(root):
    """The marks list's <mark> elements (not the ones inside routes)."""
    marks = root.find("marks")
    return [] if marks is None else marks.findall("mark")


def mark_code(name):
    """"PSC 1: Partington Marine" -> "1", "PSC O" -> "O", "Causeway" -> "CAUSEWAY"."""
    words = name.split(":", 1)[0].split()
    return words[-1].upper() if words else ""


def _attr(value):
    return escape(str(value), {'"': "&quot;"})


def _degrees(text):
    """A position the app stores ("52 52.700N", "04 24.300W" or decimal) as decimal degrees."""
    text = str(text).strip()
    try:
        return float(text)
    except ValueError:
        pass
    m = re.fullmatch(r"(\d+(?:\.\d+)?)[°\s]+(\d+(?:\.\d+)?)'?\s*([NSEW])", text, re.I)
    if not m:
        raise SaveError(f"cannot read the position {text!r}")
    value = float(m.group(1)) + float(m.group(2)) / 60
    return -value if m.group(3).upper() in "SW" else value


def _fmt(value):
    return f"{value:.6f}"                      # as Expedition writes them


def plan(xml_text, app_marks, group):
    """The new file text, and what was done: {"updated", "added", "unchanged", "skipped": [IDs], "links": {...}}.

    skipped: the start and finish line centres (is_line_point), never saved.

    links maps each app mark ID to {"id", "name"}: the Expedition mark it now
    is, and the shared name if the two are named alike (else None), for the app
    to remember as expedition_id and expedition_name. Raises SaveError if the
    file cannot be used.
    """
    group = str(group).strip()
    if not group:
        raise SaveError("choose an Expedition group to save into")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SaveError(f"the marks file is not valid XML ({exc})")
    if root.tag != "marksdb" or root.find("marks") is None:
        raise SaveError("this is not an Expedition marks file (no <marksdb><marks>)")

    existing = file_marks(root)
    in_group = [m for m in existing if (m.get("group") or "") == group]
    by_id = {m.get("id"): m for m in in_group}
    ids = [int(m.get("id")) for m in existing if (m.get("id") or "").isdigit()]
    ids += [int(r.get("id")) for r in root.iter("route") if (r.get("id") or "").isdigit()]
    next_id = max(ids, default=0) + 1

    changes = {}                               # Expedition id -> new attributes
    added, updated, unchanged, links, taken, skipped = [], [], [], {}, set(), []
    for mark in app_marks:
        if is_line_point(mark):
            skipped.append(str(mark.get("id", "")).strip().upper())
            continue
        app_id = str(mark.get("id", "")).strip().upper()
        name = str(mark.get("name", "")).strip() or app_id
        lat, lon = _fmt(_degrees(mark.get("lat"))), _fmt(_degrees(mark.get("lon")))
        target = by_id.get(str(mark.get("expedition_id") or ""))
        linked = target is not None and str(mark.get("expedition_group") or "") == group
        # expedition_name: the name this mark and its Expedition mark shared when
        # linked (an import, or a save of a mark named as in Expedition). Only
        # such a mark carries a rename in the app across to Expedition.
        linked_name = str(mark.get("expedition_name") or "").strip() if linked else ""
        if target is None or target.get("id") in taken:
            target = None
            for rule in (lambda m: (m.get("name") or "").strip().lower() == name.lower(),
                         lambda m: mark_code(m.get("name") or "") == app_id):
                target = next((m for m in in_group if m.get("id") not in taken and rule(m)), None)
                if target is not None:
                    break
        if target is None:
            new = {"id": str(next_id), "name": name if name.upper() == app_id else f"{app_id}: {name}",
                   "group": group, "lat": lat, "lon": lon, "mob": "false", "lock": "false", "draw": "false"}
            next_id += 1
            added.append((app_id, new))
            links[app_id] = {"id": new["id"], "name": new["name"] if new["name"] == name else None}
            taken.add(new["id"])
            continue
        taken.add(target.get("id"))
        exp_name = (target.get("name") or "").strip()
        new = {}
        for key, value in (("lat", lat), ("lon", lon)):
            try:
                same = abs(float(target.get(key)) - float(value)) < SAME_POSITION
            except (TypeError, ValueError):
                same = False
            if not same:
                new[key] = value
        if linked_name and name != linked_name and exp_name == linked_name:
            new["name"] = exp_name = name      # renamed in the app (and not in Expedition) since
        links[app_id] = {"id": target.get("id"), "name": exp_name if exp_name == name else None}
        if not new:
            unchanged.append(app_id)
        else:
            changes[target.get("id")] = new
            updated.append(app_id)

    text = xml_text
    for exp_id, new in changes.items():
        pattern = re.compile(r'<mark\s[^>]*\bid="' + re.escape(exp_id) + r'"[^>]*>')
        found = [m for m in pattern.finditer(text) if ' id="' in m.group(0)]
        if len(found) != 1:
            raise SaveError(f"Expedition mark {exp_id} was not found exactly once in the file")
        tag = found[0].group(0)
        for key, value in new.items():
            tag, n = re.subn(r'(\s' + key + r'=")[^"]*(")', lambda m: m.group(1) + _attr(value) + m.group(2), tag)
            if n != 1:
                raise SaveError(f"Expedition mark {exp_id} has no single {key} attribute")
        text = text[:found[0].start()] + tag + text[found[0].end():]
    if added:
        close = text.rfind("</marks>")
        line_start = text.rfind("\n", 0, close) + 1
        close_indent = text[line_start:close] if not text[line_start:close].strip() else ""
        newline = "\r\n" if "\r\n" in xml_text else "\n"
        sample = re.search(r"\n([ \t]*)<mark\s[^>]*\sid=", text)
        indent = sample.group(1) if sample else close_indent + "  "
        lines = "".join(
            indent + "<mark " + " ".join(f'{k}="{_attr(v)}"' for k, v in new.items()) + " />" + newline
            for _, new in added)
        insert_at = line_start if close_indent == text[line_start:close] else close
        text = text[:insert_at] + lines + text[insert_at:]

    _check(xml_text, text, changes, [new for _, new in added])
    return text, {"updated": updated, "added": [a for a, _ in added], "unchanged": unchanged,
                  "skipped": skipped, "links": links}


def _check(before_text, after_text, changes, added):
    """The new file parses, and differs from the old only by the planned changes."""
    try:
        before, after = ET.fromstring(before_text), ET.fromstring(after_text)
    except ET.ParseError as exc:
        raise SaveError(f"the changed file would not be valid XML ({exc})")
    old = {m.get("id"): dict(m.attrib) for m in file_marks(before)}
    new = {m.get("id"): dict(m.attrib) for m in file_marks(after)}
    expected = {k: dict(v) for k, v in old.items()}
    for exp_id, attrs in changes.items():
        expected[exp_id].update({k: str(v) for k, v in attrs.items()})
    for attrs in added:
        expected[attrs["id"]] = {k: str(v) for k, v in attrs.items()}
    if new != expected:
        raise SaveError("the changed file did not come out as planned; nothing was saved")
    if ET.tostring(before.find("routes") if before.find("routes") is not None else ET.Element("x")) != \
            ET.tostring(after.find("routes") if after.find("routes") is not None else ET.Element("x")):
        raise SaveError("the routes would have changed; nothing was saved")
