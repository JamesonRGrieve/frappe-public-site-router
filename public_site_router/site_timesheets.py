# SPDX-License-Identifier: AGPL-3.0-or-later
"""A client approves the hours billed to them, on the business's own site (App Map, Industry coverage: client
timesheet approval).

The timesheet is ERPNext's own, submitted and naming the client's Customer. From the desk, `request_approval` sends
one of the customer's Contacts an expiring link (a native Document Share Key) to the Public Site page at the site's
`timesheet_approval_route`. That page is a Builder Page whose body calls the Jinja method `timesheet_for_approval()`
and posts the answer to `answer`. The client approves, or rejects with a reason. The answer, who gave it and when
are kept on the timesheet (`psr_client_*` custom fields, after_migrate, only where ERPNext is) with a comment.

While a timesheet waits for its answer, or after it was rejected, a Sales Invoice can't bill it. A timesheet never
sent for approval bills as before. This app doesn't require ERPNext: without it the fields aren't made and the page
is a 404."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, cast

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, cstr, getdate, now_datetime, nowdate
from public_site_router.router import get_request_site
from public_site_router.site_seo import canonical_host

if TYPE_CHECKING:
	from frappe import _dict
	from frappe.model.document import Document

TIMESHEET = "Timesheet"
SHARE_KEY = "Document Share Key"
PENDING, APPROVED, REJECTED = "Pending", "Approved", "Rejected"
SHARE_DAYS = 14
MAX_KEY = 64
MAX_NOTE = 2000
ANSWERS_PER_MINUTE = 10
SECONDS_PER_MINUTE = 60
TIMESHEET_FIELDS = {
	"Timesheet": [
		{
			"fieldname": "psr_client_section",
			"fieldtype": "Section Break",
			"label": "Client Approval",
			"insert_after": "note",
			"collapsible": 1,
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_client_status",
			"fieldtype": "Select",
			"label": "Client Approval",
			"options": "\nPending\nApproved\nRejected",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"in_standard_filter": 1,
			"insert_after": "psr_client_section",
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_client_contact",
			"fieldtype": "Link",
			"label": "Client Contact",
			"options": "Contact",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"insert_after": "psr_client_status",
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_client_answered_on",
			"fieldtype": "Datetime",
			"label": "Client Answered On",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"insert_after": "psr_client_contact",
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_client_note",
			"fieldtype": "Small Text",
			"label": "Client Note",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"insert_after": "psr_client_answered_on",
			"module": "Public Site Router",
		},
	]
}


def erpnext_installed() -> bool:
	return "erpnext" in frappe.get_installed_apps()


def ensure_custom_fields() -> bool:
	"""after_migrate hook: Timesheet's client-approval fields, only where ERPNext is (idempotent)."""
	if not erpnext_installed():
		return False
	create_custom_fields(TIMESHEET_FIELDS, update=True)
	return True


def _contact_of(customer: str, contact: str) -> str:
	"""The Contact's email, when it is one of the customer's contacts; refused otherwise."""
	linked = frappe.db.exists(
		"Dynamic Link",
		{"parenttype": "Contact", "parent": contact, "link_doctype": "Customer", "link_name": customer},
	)
	email = cstr(frappe.db.get_value("Contact", contact, "email_id")) if linked else ""
	if not email:
		frappe.throw(_("Choose a contact of {0} with an email address.").format(customer))
	return email


def _site_for(site_name: str, company: str) -> Document:
	site = frappe.get_doc("Public Site", site_name)
	if not site.get("enabled") or not site.get("timesheet_approval_route") or not site.get("domains"):
		frappe.throw(_("{0} has no timesheet approval page.").format(site_name))
	if site.get("company") and site.get("company") != company:
		frappe.throw(_("{0} is not {1}'s site.").format(site_name, company))
	return site


@frappe.whitelist(methods=["POST"])
def request_approval(timesheet: str, contact: str, site: str) -> dict[str, str]:
	"""Send the customer's contact a link to approve the submitted timesheet on the site's page; returns the link."""
	if not frappe.has_permission(TIMESHEET, "write", doc=timesheet):
		raise frappe.PermissionError
	doc = frappe.get_doc(TIMESHEET, timesheet)
	if doc.docstatus != 1 or not doc.get("customer"):
		frappe.throw(_("Submit the timesheet, with its customer, before sending it for approval."))
	customer = cstr(doc.get("customer"))
	email = _contact_of(customer, contact)
	public_site = _site_for(site, cstr(doc.get("company")))
	share = frappe.new_doc(SHARE_KEY)
	share.update(
		{
			"reference_doctype": TIMESHEET,
			"reference_docname": timesheet,
			"expires_on": add_days(nowdate(), SHARE_DAYS),
		}
	)
	share.insert(ignore_permissions=True)
	route = cstr(public_site.get("timesheet_approval_route"))
	url = f"https://{canonical_host(public_site)}/{route}?key={share.get('key')}"
	doc.db_set(
		{
			"psr_client_status": PENDING,
			"psr_client_contact": contact,
			"psr_client_answered_on": None,
			"psr_client_note": None,
		}
	)
	frappe.sendmail(
		recipients=[email],
		subject=_("Timesheet {0} for your approval").format(timesheet),
		message=_("Please review and approve the hours on timesheet {0}: {1}").format(timesheet, url),
		reference_doctype=TIMESHEET,
		reference_name=timesheet,
	)
	doc.add_comment("Info", _("Sent to {0} for client approval").format(email))
	return {"url": url}


def _shared(key: str | None) -> Document | None:
	"""The timesheet a live key shares, waiting or answered, on this site's company; None for any other key."""
	if not key or len(key) > MAX_KEY or not erpnext_installed():
		return None
	share = frappe.db.get_value(
		SHARE_KEY,
		{"key": key, "reference_doctype": TIMESHEET},
		["reference_docname", "expires_on"],
		as_dict=True,
	)
	if not share:
		return None
	expires_on = share["expires_on"]
	if isinstance(expires_on, date) and expires_on < getdate():
		return None
	site = get_request_site()
	doc = frappe.get_doc(TIMESHEET, cstr(share["reference_docname"]))
	if not site or (site.get("company") and site.get("company") != doc.get("company")):
		return None
	return doc if doc.get("psr_client_status") else None


def timesheet_for_approval() -> dict[str, object]:
	"""Jinja method for the approval page: the shared timesheet's customer, period, hours and lines, and its answer
	so far. A 404 for an unknown or expired key, or off the timesheet's company's site."""
	doc = _shared(cstr(frappe.form_dict.get("key")).strip())
	if not doc:
		raise frappe.PageDoesNotExistError
	return {
		"name": doc.name,
		"customer": cstr(doc.get("customer_name") or doc.get("customer")),
		"employee": cstr(doc.get("employee_name")),
		"start_date": cstr(doc.get("start_date")),
		"end_date": cstr(doc.get("end_date")),
		"total_hours": _number(doc.get("total_hours")),
		"status": cstr(doc.get("psr_client_status")),
		"note": cstr(doc.get("psr_client_note")),
		"lines": [
			{
				"activity": cstr(row.get("activity_type")),
				"project": cstr(row.get("project_name") or row.get("project")),
				"from_time": cstr(row.get("from_time")),
				"hours": _number(row.get("hours")),
				"description": cstr(row.get("description")),
			}
			for row in _rows(doc, "time_logs")
		],
	}


def _number(value: object) -> float:
	"""A Float field's value as a float (0 when empty)."""
	return float(value) if isinstance(value, int | float) else 0.0


def _rows(doc: Document | _dict[str, object], table: str) -> list[Document]:
	"""A document's child rows in `table` (none when it has none)."""
	return cast("list[Document]", doc.get(table) or [])


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=ANSWERS_PER_MINUTE, seconds=SECONDS_PER_MINUTE)
def answer(key: str, decision: str, note: str = "") -> str:
	"""The client's answer from the page: Approved, or Rejected with a reason. Once only; returns the status."""
	doc = _shared(cstr(key).strip())
	if not doc:
		raise frappe.PermissionError(_("This link is invalid or has expired."))
	if doc.get("psr_client_status") != PENDING:
		frappe.throw(_("This timesheet has already been answered."))
	if decision not in (APPROVED, REJECTED):
		frappe.throw(_("Approve or reject the timesheet."))
	note = cstr(note).strip()[:MAX_NOTE]
	if decision == REJECTED and not note:
		frappe.throw(_("Say what needs to change."))
	doc.db_set(
		{
			"psr_client_status": decision,
			"psr_client_answered_on": now_datetime(),
			"psr_client_note": note,
		}
	)
	doc.add_comment("Info", _("Client {0}: {1}").format(_(decision).lower(), note or _("no note")))
	return decision


def refuse_unapproved(doc: Document | _dict[str, object], _method: str | None = None) -> None:
	"""Sales Invoice validate: no billing of a timesheet waiting for its client's answer or rejected by them."""
	rows = _rows(doc, "timesheets")
	sheets = sorted({cstr(row.get("time_sheet")) for row in rows if row.get("time_sheet")})
	if not sheets:
		return
	held = frappe.get_all(
		TIMESHEET,
		filters={"name": ["in", sheets], "psr_client_status": ["in", [PENDING, REJECTED]]},
		pluck="name",
	)
	if held:
		frappe.throw(_("The client hasn't approved timesheet {0}.").format(", ".join(held)))
