// Monthly In / Out (v0.4.8): pick a month and an employee → every day's IN, OUT, hours and all raw punches.
(() => {
	const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
		"November", "December"];
	const now = new Date();
	frappe.query_reports["Monthly In Out"] = {
		filters: [
			{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee", reqd: 1, width: 220 },
			{ fieldname: "month", label: __("Month"), fieldtype: "Select", options: MONTHS, default: MONTHS[now.getMonth()], reqd: 1 },
			{ fieldname: "year", label: __("Year"), fieldtype: "Int", default: now.getFullYear(), reqd: 1 },
		],
		formatter(value, row, column, data, default_formatter) {
			value = default_formatter(value, row, column, data);
			if (!data) return value;
			if (column.fieldname === "status") {
				const c = { Present: "green", "Short Leave": "green", Absent: "red", "No Pay": "red", "No punch": "red", Leave: "blue" }[data.status];
				if (c) return `<span class="indicator-pill ${c}">${value}</span>`;
			}
			if (column.fieldname === "note" && data.note) return `<span style="color: var(--orange-600, #c2410c)">${value}</span>`;
			if (data.holiday && ["date", "day", "holiday"].includes(column.fieldname)) return `<span class="text-muted">${value}</span>`;
			return value;
		},
	};
})();
