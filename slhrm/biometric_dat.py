# slhrm/biometric_dat.py
"""Import a ZKTeco attendance log file (USB export, e.g. "1_attlog.dat") into Biometric Punch Log (v0.4.9, Raj 2026-12-02).

Fallback when the network read fails. Read-only towards the device: the file is read on the server only.
Line format (tab or space separated):  <user id>  <YYYY-MM-DD HH:MM:SS device time>  <verify>  <punch state>  <work code>  [reserved]
Confirmed on the BRITISHPUB export against punches stored by the agent: column 4 = punch state (0/1/4/5) and column 5 = the
agent's verify_mode, so a file record gets the SAME punch_key (serial|user id|device time) as a network read → records already
stored are duplicates, never inserted twice. Storage, cutoff, blocked ids and matching are the agent path's own
(`biometric._ingest_one`).

preview(serial, file_name)  — no writes: counts new / already stored / before cutoff / bad lines, date range, per-day new counts,
                              and an overlap check that warns when the file seems to come from another device.
apply(serial, file_name)    — stores the new records, keeps the file privately attached to the device, adds a Comment.
discard(serial, file_name)  — deletes an uploaded file that was not applied.
"""
import re
from collections import Counter

import frappe
from frappe import _
from frappe.utils import cint, cstr, get_system_timezone

from slhrm.biometric import (DEVICE, PUNCH, SYNC_ROLES, get_device, number_matching_enabled, parse_device_time, punch_key,
                             resolve_employee, start_datetime, to_site_time, _ingest_one)

LINE_RE = re.compile(r"^\s*([^\s|]+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+(\d+)\s+(\d+)\s+(\d+)(?:\s+(\d+))?\s*$")
MAX_BYTES = 20 * 1024 * 1024
MAX_LINES = 300000
CHUNK = 500
OVERLAP_WARN_MIN = 20  # records of this device already stored in the file's period before the overlap check means anything


def parse(text):
    """Pure: file text → (records, bad_lines). record = {device_user_id, timestamp, punch_state, verify_mode, verify_raw, line}."""
    records, bad = [], []
    for n, line in enumerate(cstr(text).lstrip("\ufeff").splitlines(), start=1):
        if not line.strip():
            continue
        m = LINE_RE.match(line)
        if not m:
            bad.append({"line": n, "text": line.strip()[:80]})
            continue
        uid, ts, verify_raw, state, verify = m.group(1), " ".join(m.group(2).split()), m.group(3), m.group(4), m.group(5)
        try:
            parse_device_time(ts)
        except ValueError:
            bad.append({"line": n, "text": line.strip()[:80]})
            continue
        records.append({"device_user_id": uid.strip(), "timestamp": ts, "punch_state": cint(state), "verify_mode": cint(verify),
                        "verify_raw": cint(verify_raw), "line": n})
    return records, bad


def _check(serial, file_name):
    frappe.only_for(SYNC_ROLES)
    frappe.has_permission(DEVICE, "read", doc=serial, throw=True)
    device = get_device(serial)
    f = frappe.get_doc("File", file_name)
    if f.attached_to_doctype != DEVICE or f.attached_to_name != device.name:
        frappe.throw(_("The file is not attached to Biometric Device {0}.").format(device.name))
    if not cint(f.is_private):
        frappe.throw(_("Upload the device log as a private file."))
    if cint(f.file_size) > MAX_BYTES:
        frappe.throw(_("The file is larger than {0} MB.").format(MAX_BYTES // 1024 // 1024))
    content = f.get_content()
    if isinstance(content, bytes):
        content = content.decode("utf-8", errors="replace")
    records, bad = parse(content)
    if len(records) > MAX_LINES:
        frappe.throw(_("More than {0} records in one file.").format(MAX_LINES))
    return device, f, records, bad


def _classify(device, records):
    """Split records by result without writing. Returns (new, duplicate_keys, old, by_key)."""
    site_tz, start = get_system_timezone(), start_datetime()
    by_key, old = {}, 0
    for r in records:
        dt = parse_device_time(r["timestamp"])
        r["key"] = punch_key(device.name, r["device_user_id"], dt)
        r["site_time"] = to_site_time(dt, device.timezone, site_tz)
        if start and r["site_time"] < start:
            old += 1
            continue
        by_key.setdefault(r["key"], r)  # the same record twice in one file counts once
    keys = list(by_key)
    existing = set()
    for i in range(0, len(keys), CHUNK):
        existing.update(frappe.get_all(PUNCH, {"punch_key": ["in", keys[i:i + CHUNK]]}, pluck="punch_key"))
    new = [r for k, r in by_key.items() if k not in existing]
    return new, existing, old, by_key


def _summary(device, records, bad):
    new, existing, old, by_key = _classify(device, records)
    in_range = list(by_key.values())
    first = min((r["site_time"] for r in in_range), default=None)
    last = max((r["site_time"] for r in in_range), default=None)
    stored_in_period = frappe.db.count(PUNCH, {"device_serial": device.name, "punch_time": ["between", [first, last]]}) if first else 0
    warning = ""
    if stored_in_period >= OVERLAP_WARN_MIN and len(existing) < 0.2 * min(stored_in_period, len(in_range)):
        warning = _("Only {0} of the {1} punches already stored for this device in the file's period are in the file — is this "
                    "the log of another device?").format(len(existing), stored_in_period)
    cache = {"by_number": number_matching_enabled()}
    blocked = device.get("blocked") or {}
    unmatched = sorted({r["device_user_id"] for r in new if r["device_user_id"] in blocked
                        or not resolve_employee(r["device_user_id"], device.branches, cache)})
    per_day = Counter(cstr(r["site_time"].date()) for r in new)
    return new, {
        "device": device.name, "lines": len(records) + len(bad), "records": len(records), "bad_lines": len(bad),
        "bad_sample": bad[:10], "before_cutoff": old, "from_cutoff": len(by_key), "already_stored": len(existing),
        "new": len(new), "first": cstr(first) if first else None, "last": cstr(last) if last else None,
        "new_per_day": sorted(per_day.items()), "unmatched_ids": unmatched[:50], "unmatched_count": len(unmatched),
        "stored_in_period": stored_in_period, "warning": warning,
    }


@frappe.whitelist(methods=["POST"])
def preview(serial, file_name):
    device, f, records, bad = _check(serial, file_name)
    return _summary(device, records, bad)[1]


@frappe.whitelist(methods=["POST"])
def apply(serial, file_name):
    device, f, records, bad = _check(serial, file_name)
    if not cint(device.enabled):
        frappe.throw(_("Biometric Device {0} is disabled.").format(device.name))
    new, summary = _summary(device, records, bad)
    site_tz = get_system_timezone()
    cache = {"by_number": number_matching_enabled(), "start": start_datetime()}
    agent = f"dat file {f.file_name} ({frappe.session.user})"[:140]
    counts = Counter()
    for r in sorted(new, key=lambda x: x["site_time"]):
        p = {"device_user_id": r["device_user_id"], "timestamp": r["timestamp"], "punch_state": r["punch_state"],
             "verify_mode": r["verify_mode"], "verify_raw": r["verify_raw"], "source": "dat file", "file": f.file_name}
        counts[_ingest_one(device, p, site_tz, agent, cache)["result"]] += 1
    summary["result"] = dict(counts)
    frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": DEVICE, "reference_name": device.name,
                    "content": _("Imported device log file {0}: {1} records, {2} new — inserted {3}, unmatched {4}, duplicate {5}, "
                                 "error {6}; {7} before the cutoff, {8} unreadable lines.").format(
                        frappe.utils.escape_html(f.file_name), summary["records"], summary["new"], counts.get("inserted", 0),
                        counts.get("unknown_employee", 0), counts.get("duplicate", 0) + summary["already_stored"],
                        counts.get("error", 0), summary["before_cutoff"], summary["bad_lines"])}).insert(ignore_permissions=True)
    return summary


@frappe.whitelist(methods=["POST"])
def discard(serial, file_name):
    frappe.only_for(SYNC_ROLES)
    f = frappe.get_doc("File", file_name)
    if f.attached_to_doctype != DEVICE or f.attached_to_name != serial or f.owner != frappe.session.user:
        frappe.throw(_("Only your own uploaded device log file can be discarded."))
    if f.creation < frappe.utils.add_to_date(None, hours=-6):
        frappe.throw(_("This file is older than 6 hours and is kept."))
    frappe.delete_doc("File", f.name, ignore_permissions=True)
    return True
