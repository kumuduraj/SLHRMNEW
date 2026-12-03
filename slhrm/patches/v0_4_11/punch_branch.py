"""v0.4.11: fill Biometric Punch Log.branch — the matched employee's branch, else the device's branch.
Our own table only (no core table is written)."""
import frappe


def execute():
    frappe.reload_doc("slhrm", "doctype", "biometric_punch_log")
    frappe.db.sql("""update `tabBiometric Punch Log` p join `tabEmployee` e on e.name = p.employee
        set p.branch = e.branch where ifnull(p.employee, '') != '' and ifnull(p.branch, '') = ''""")
    frappe.db.sql("""update `tabBiometric Punch Log` p join `tabBiometric Device` d on d.name = p.device_serial
        set p.branch = d.branch where ifnull(p.employee, '') = '' and ifnull(p.branch, '') = ''""")
