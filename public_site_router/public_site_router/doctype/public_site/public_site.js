// SPDX-License-Identifier: AGPL-3.0-or-later
// Public Site form: a link to the live site on its primary domain.
frappe.ui.form.on("Public Site", {
	refresh(frm) {
		const domain = frm.doc.primary_domain || frm.doc.domains?.[0]?.domain;
		if (domain && !frm.is_new()) {
			frm.add_web_link(`https://${domain}/`, __("Open site"));
		}
	},
});
