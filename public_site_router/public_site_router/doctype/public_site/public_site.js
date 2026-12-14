// SPDX-License-Identifier: AGPL-3.0-or-later
// Public Site form: a link to the live site on its primary domain.
/**
 * The Public Site fields this script reads (public_site.json).
 * @typedef {FrappeDoc & { readonly domain: string }} PublicSiteDomainRow
 * @typedef {FrappeDoc & { readonly primary_domain?: string | null, readonly domains: readonly PublicSiteDomainRow[] }} PublicSiteDoc
 */
frappe.ui.form.on("Public Site", {
	/** @param {FrappeForm<PublicSiteDoc>} frm */
	refresh(frm) {
		const domain = frm.doc.primary_domain || frm.doc.domains[0]?.domain;
		if (domain && !frm.is_new()) {
			frm.add_web_link(`https://${domain}/`, __("Open site"));
		}
	},
});
