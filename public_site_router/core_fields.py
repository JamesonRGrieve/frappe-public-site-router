# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public Site Router's custom fields on core doctypes, as types: one TYPE_CHECKING subclass per doctype, declaring
only the fields this app's after_migrate hooks create (site_analytics.WEB_PAGE_VIEW_FIELDS). Nothing here exists at
run time; a document is cast to its class (`cast("PsrWebPageView", doc)`). tests/test_core_fields.py keeps the
classes and the hooks' field lists in step.

CRM Lead's `psr_form_answers` (site_form_answers.CRM_LEAD_FIELDS) is not declared: this app doesn't require crm, so
its CRM Lead class can't be imported where crm is absent (the gate's bench), and the field is read only as a
dict key (App Map rule 4, soft dependency)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from frappe.core.doctype.user_permission.user_permission import UserPermission
	from frappe.types import DF
	from frappe.website.doctype.web_page.web_page import WebPage
	from frappe.website.doctype.web_page_view.web_page_view import WebPageView

	class PsrUserPermission(UserPermission):
		psr_site_editor: DF.Check

	class PsrWebPage(WebPage):
		psr_language: DF.Link | None
		psr_translation_of: DF.Link | None

	class PsrWebPageView(WebPageView):
		public_site: DF.Link | None
