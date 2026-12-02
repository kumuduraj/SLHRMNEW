// slhrm/doctype/biometric_device/biometric_device.js — connection status in the header, last read summary, Sync Now.
frappe.ui.form.on("Biometric Device", {
	refresh(frm) {
		if (frm.is_new()) return;
		const st = frm.doc.connection_status || "Offline";
		frm.page.set_indicator(__(st), slhrm.device_sync.STATUS_COLOR[st] || "gray");
		const parts = [];
		if (frm.doc.last_read_seconds || frm.doc.record_count) {
			parts.push(__("Last read {0} s, {1} records", [format_number(frm.doc.last_read_seconds || 0, null, 0),
				format_number(frm.doc.record_count || 0, null, 0)]));
		}
		parts.push(__("Last successful sync: {0}", [frm.doc.last_success_at ? frappe.datetime.comment_when(frm.doc.last_success_at) : __("never")]));
		if (frm.doc.last_success_at && frm.doc.clock_drift_seconds !== undefined && frm.doc.clock_drift_seconds !== null) {
			parts.push(__("Clock drift {0} s", [format_number(frm.doc.clock_drift_seconds, null, 0)]));
		}
		if (st !== "Online" && frm.doc.last_error) {
			parts.push(__("Last error: {0}", [frappe.utils.escape_html(frm.doc.last_error)]));
		}
		if (frm.doc.sync_interval_minutes && frm.doc.sync_interval_minutes !== 5) {
			parts.push(__("Read every {0} min", [frm.doc.sync_interval_minutes]));
		}
		if (frm.doc.quiet_windows) parts.push(__("Quiet: {0}", [frappe.utils.escape_html(frm.doc.quiet_windows.split("\n").join(", "))]));
		if (frm.doc.safe_to_clear_date) {
			parts.push(`<b>${__("Safe to clear up to {0}", [frappe.datetime.str_to_user(frm.doc.safe_to_clear_date)])}</b> (${__("report")} ${
				frappe.datetime.comment_when(frm.doc.clear_report_at)})`);
		}
		frm.set_intro(`<span class="slhrm-device-summary">${parts.join(" · ")}</span>`,
			{ Online: "green", Delayed: "orange", Offline: "red" }[st] || "blue");
		if (frm.doc.clear_backup_file && slhrm.device_sync.can_sync()) {
			frm.add_custom_button(__("Download device log backup (CSV)"), () => window.open(frm.doc.clear_backup_file), __("Safe to clear"));
		}
		if (frm.doc.enabled && slhrm.device_sync.can_sync()) {
			frm.add_custom_button(__("Sync Now"), () => {
				slhrm.device_sync.start({ [frm.doc.name]: frm.doc.device_name }, () => frm.reload_doc());
			});
			frm.add_custom_button(__("Import device log file (.dat)"), () => slhrm_import_dat(frm), __("Safe to clear"));
		}
	},
});

// v0.4.9: USB export of the device attendance log (e.g. 1_attlog.dat, or renamed .txt) → preview → apply.
function slhrm_import_dat(frm) {
	const esc = frappe.utils.escape_html;
	const call = (method, file) => frappe.xcall(`slhrm.biometric_dat.${method}`, { serial: frm.doc.name, file_name: file.name });
	new frappe.ui.FileUploader({
		doctype: frm.doctype,
		docname: frm.doc.name,
		folder: "Home/Attachments",
		make_attachments_public: false,
		allow_multiple: false,
		restrictions: { allowed_file_types: [".dat", ".txt"] },
		on_success(file) {
			frappe.dom.freeze(__("Reading the file…"));
			call("preview", file).then((s) => {
				frappe.dom.unfreeze();
				const rows = (s.new_per_day || []).map(([d, n]) => `<tr><td>${frappe.datetime.str_to_user(d)}</td><td class="text-right">${n}</td></tr>`).join("");
				const html = `
					${s.warning ? `<div class="alert alert-warning">${esc(s.warning)}</div>` : ""}
					<table class="table table-condensed table-bordered" style="margin-bottom:8px">
						<tr><td>${__("Records in the file")}</td><td class="text-right">${s.records}</td></tr>
						<tr><td>${__("Before the cutoff (not stored)")}</td><td class="text-right">${s.before_cutoff}</td></tr>
						<tr><td>${__("Already in HRM")}</td><td class="text-right">${s.already_stored}</td></tr>
						<tr><td><b>${__("New — will be imported")}</b></td><td class="text-right"><b>${s.new}</b></td></tr>
						<tr><td>${__("Unreadable lines")}</td><td class="text-right">${s.bad_lines}</td></tr>
					</table>
					<div class="text-muted small">${__("Period from the cutoff: {0} → {1}", [esc(s.first || "-"), esc(s.last || "-")])}</div>
					${s.unmatched_count ? `<div class="small" style="margin-top:6px">${__("Device user ids without an employee (stored as Unmatched): {0}", [esc(s.unmatched_ids.join(", "))])}</div>` : ""}
					${rows ? `<details style="margin-top:8px"><summary>${__("New records per day")}</summary><table class="table table-condensed">${rows}</table></details>` : ""}
					${s.bad_lines ? `<details style="margin-top:8px"><summary>${__("Unreadable lines")}</summary><pre class="small">${esc(s.bad_sample.map((b) => b.line + ": " + b.text).join("\n"))}</pre></details>` : ""}`;
				const d = new frappe.ui.Dialog({
					title: __("Import device log — {0}", [esc(frm.doc.device_name || frm.doc.name)]),
					fields: [{ fieldtype: "HTML", fieldname: "summary", options: html }],
					primary_action_label: s.new ? __("Import {0} records", [s.new]) : __("Close"),
					primary_action() {
						if (!s.new) { d.hide(); call("discard", file); return; }
						d.hide();
						frappe.dom.freeze(__("Importing…"));
						call("apply", file).then((r) => {
							frappe.dom.unfreeze();
							const c = r.result || {};
							frappe.msgprint({ title: __("Device log imported"), indicator: "green",
								message: __("Inserted {0}, unmatched {1}, errors {2}. The file is kept on this device (Attachments).",
									[c.inserted || 0, c.unknown_employee || 0, c.error || 0]) });
							frm.reload_doc();
						}).catch(() => frappe.dom.unfreeze());
					},
					secondary_action_label: __("Cancel"),
					secondary_action() { d.hide(); call("discard", file); },
				});
				d.show();
			}).catch(() => { frappe.dom.unfreeze(); call("discard", file).catch(() => {}); });
		},
	});
}
