# Monthly In / Out (v0.4.8, Raj 2026-11-30): one employee, one month, one row per day — IN, OUT, hours and every raw punch.
# Read-only. IN / OUT: the SUBMITTED Attendance Marker row when there is one (what payroll uses), else the same pairing the
# marker loader would propose (slhrm.attendance.compute_for_employees: shift window, or punch sessions without a shift).
import calendar
from datetime import date, datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

READ_ROLES = ("HR Manager", "HR User", "HR Assistant", "Attendance Supervisor", "System Manager")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December"]


def execute(filters=None):
    from slhrm.api import _check_branch_allowed
    from slhrm.attendance import TAP_MINUTES, compute_for_employees, fetch_punches, get_holiday_info, get_settings

    filters = frappe._dict(filters or {})
    frappe.only_for(READ_ROLES)
    columns = get_columns()
    if not filters.get("employee"):
        return columns, [], _("Select an Employee.")
    emp = frappe.db.get_value("Employee", filters.employee, ["name", "employee_name", "branch", "default_shift", "status",
                                                              "slhrm_ot_eligible", "slhrm_allow_app_checkin"], as_dict=True)
    if not emp:
        frappe.throw(_("Employee {0} not found.").format(filters.employee))
    frappe.has_permission("Employee", "read", doc=emp.name, throw=True)
    if emp.branch:
        _check_branch_allowed(emp.branch)
    first, last = month_range(filters.get("month"), filters.get("year"))

    today = getdate(nowdate())
    devices = dict(frappe.get_all("Biometric Device", fields=["name", "device_name"], as_list=True))
    day0 = datetime.combine(first, datetime.min.time())
    raw = fetch_punches([emp], day0, datetime.combine(last, datetime.max.time())).get(emp.name, [])
    by_day = {}
    for p in raw:
        by_day.setdefault(p.time.date(), []).append(p)
    marked = {getdate(r.date): r for r in frappe.db.sql("""
        select m.date, m.name as marker, d.attendance_status, d.in_time, d.out_time, d.out_next_day, d.worked_hours,
               d.ot_hours, d.short_hours, d.missing_punch
        from `tabAttendance Marker Detail` d join `tabAttendance Marker` m on m.name = d.parent
        where m.docstatus = 1 and d.employee = %s and m.date between %s and %s""", (emp.name, first, last), as_dict=True)}
    settings = get_settings()

    data, n = [], (last - first).days + 1
    totals = frappe._dict(present=0, absent=0, hours=0.0, ot=0.0, short=0.0, missing=0, marked=0)
    for i in range(n):
        d = first + timedelta(days=i)
        is_holiday, htype = get_holiday_info(emp.name, d)
        row = frappe._dict(date=d, day=f"{d:%a}", holiday=("Weekly off" if htype == "weekly_off" else "Holiday") if is_holiday else "",
                           punches=_punch_list(by_day.get(d, []), devices),
                           punch_count=len(by_day.get(d, [])))
        m = marked.get(d)
        if m:
            row.update(source=_("Marker {0}").format(m.marker), status=m.attendance_status,
                       in_time=_hm(m.in_time), out_time=_hm(m.out_time) + (" (+1)" if cint(m.out_next_day) else "") if m.out_time else "",
                       hours=flt(m.worked_hours, 2), ot=flt(m.ot_hours, 2), short=flt(m.short_hours, 2),
                       note=_("Missing punch") if cint(m.missing_punch) else "")
            totals.marked += 1
        elif d > today:
            row.update(source="", status="", note="")
        else:
            c = compute_for_employees([emp], str(d), {emp.name: emp.default_shift}, settings=settings)[emp.name]
            has = bool(c.get("in_time") or c.get("out_time"))
            if c.get("in_time") and c.get("out_time") and flt(c.get("worked_hours")) * 60 < TAP_MINUTES:
                # IN and OUT are the same tap (double / triple press): there is no OUT
                c.update(out_time=None, out_next_day=0, worked_hours=0, calc_ot=0, short_hours=0,
                         warning="; ".join(x for x in (_("Single tap only — missing OUT"), c.get("warning")) if x))
            carried = not has and row.punch_count  # punches today, but all in a session that started on an earlier day
            row.update(source=_("Punches (not marked)"),
                       status=_("Present") if has else ("" if is_holiday or carried else _("No punch")),
                       in_time=(c.get("in_time") or "")[:5], out_time=((c.get("out_time") or "")[:5] + (" (+1)" if c.get("out_next_day") else "")) if c.get("out_time") else "",
                       hours=flt(c.get("worked_hours"), 2), ot=flt(c.get("calc_ot"), 2), short=flt(c.get("short_hours"), 2) if has else 0,
                       note=c.get("warning") or "")
            if carried:
                row.note = _("These punches belong to a session that started on an earlier day (see the rows above)")
            if c.get("missing_punch"):
                row.note = "; ".join(x for x in (_("Missing punch"), row.note) if x)
        if row.status in ("Present", "Short Leave", _("Present")):
            totals.present += 1
        elif row.status in ("Absent", "No Pay", _("No punch")):
            totals.absent += 1
        if any(x in (row.note or "") for x in ("Missing punch", "missing OUT")):
            totals.missing += 1
        totals.hours += flt(row.get("hours")); totals.ot += flt(row.get("ot")); totals.short += flt(row.get("short"))
        data.append(row)

    summary = [
        {"label": _("Employee"), "value": f"{emp.employee_name} ({emp.name}) · {emp.branch or ''}", "datatype": "Data"},
        {"label": _("Days present"), "value": totals.present, "indicator": "Green", "datatype": "Int"},
        {"label": _("Absent / no punch"), "value": totals.absent, "indicator": "Red", "datatype": "Int"},
        {"label": _("Missing punch"), "value": totals.missing, "indicator": "Orange", "datatype": "Int"},
        {"label": _("Hours"), "value": f"{flt(totals.hours, 2):.2f}", "datatype": "Data"},
        {"label": _("OT hrs"), "value": f"{flt(totals.ot, 2):.2f}", "datatype": "Data"},
        {"label": _("Short hrs"), "value": f"{flt(totals.short, 2):.2f}", "datatype": "Data"},
        {"label": _("Days from submitted markers"), "value": f"{totals.marked} / {n}", "datatype": "Data"},
    ]
    return columns, data, None, None, summary


def month_range(month, year):
    try:
        m = MONTHS.index(month) + 1 if month in MONTHS else cint(month)
        y = cint(year)
        first = date(y, m, 1)
    except (ValueError, TypeError):
        frappe.throw(_("Select a Month and Year."))
    return first, date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])


def _hm(value):
    if value in (None, ""):
        return ""
    if isinstance(value, timedelta):
        s = int(value.total_seconds()) % 86400
        return f"{s // 3600:02d}:{s % 3600 // 60:02d}"
    return str(value)[:5]


def _punch_list(punches, devices):
    """'07:45 IN DUTCHPUB ×2, 20:03 OUT DUTCHPUB ×3' — repeats of the same minute + label are counted, not listed."""
    out = []
    for p in punches:
        text = f"{p.time:%H:%M} {_label(p, devices)}"
        if out and out[-1][0] == text:
            out[-1][1] += 1
        else:
            out.append([text, 1])
    return ", ".join(t + (f" ×{n}" if n > 1 else "") for t, n in out)


def _label(p, devices):
    if p.get("source") == "App":
        return f"{p.get('log_type') or ''} (app)".strip()
    st = p.get("state")
    kind = "IN" if st not in (None, "") and cint(st) in (0, 4) else ("OUT" if st not in (None, "") and cint(st) in (1, 5) else "")
    return f"{kind} {devices.get(p.get('device')) or p.get('device') or ''}".strip()


def get_columns():
    return [
        {"fieldname": "date", "label": _("Date"), "fieldtype": "Date", "width": 115},
        {"fieldname": "day", "label": _("Day"), "fieldtype": "Data", "width": 55},
        {"fieldname": "holiday", "label": _("Holiday"), "fieldtype": "Data", "width": 90},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 95},
        {"fieldname": "in_time", "label": _("IN"), "fieldtype": "Data", "width": 70},
        {"fieldname": "out_time", "label": _("OUT"), "fieldtype": "Data", "width": 90},
        {"fieldname": "hours", "label": _("Hrs"), "fieldtype": "Float", "precision": 2, "width": 70},
        {"fieldname": "ot", "label": _("OT"), "fieldtype": "Float", "precision": 2, "width": 70},
        {"fieldname": "short", "label": _("Short"), "fieldtype": "Float", "precision": 2, "width": 75},
        {"fieldname": "punch_count", "label": _("Punches"), "fieldtype": "Int", "width": 85},
        {"fieldname": "punches", "label": _("All punches that day (time, device state, device)"), "fieldtype": "Data", "width": 330},
        {"fieldname": "source", "label": _("Source"), "fieldtype": "Data", "width": 160},
        {"fieldname": "note", "label": _("Note"), "fieldtype": "Data", "width": 260},
    ]
