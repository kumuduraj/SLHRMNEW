// v0.4.11 (Raj 2026-12-03): search the punch log by date.
// "Punch Date" in the standard filter bar = Punch Time between the picked dates. Frappe stretches date bounds on a
// Datetime field to 00:00:00 … 23:59:59.999999 (db_query.get_between_date_filter), so one day = click it twice.
frappe.listview_settings["Biometric Punch Log"] = {
	custom_filter_configs: [
		{
			fieldtype: "DateRange",
			fieldname: "punch_time",
			label: __("Punch Date"),
			condition: "Between",
			is_filter: 1,
		},
	],
};
