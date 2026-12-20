# SPDX-License-Identifier: AGPL-3.0-or-later
"""Form answers as rows, not one field per question (operator, 2026-12-10: "a dynamic Meta data Meta key setup so
each form can store its own data").

A Public Site form that creates a CRM Lead sends each answer as a ``Site Form Answer`` row (question, answer, form,
page) in the lead's ``psr_form_answers`` table, so a new form or question needs no new field. The table field is
added only where Frappe CRM is installed: this app doesn't require crm.

The page lists the table in its Web Form's fields (``accept`` sets only listed fields) and posts the rows as a list
of dicts under ``psr_form_answers``."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TABLE_FIELD = "psr_form_answers"
ANSWER_DOCTYPE = "Site Form Answer"
CRM_LEAD_FIELDS: dict[str | tuple[str, ...], list[dict[str, object]]] = {
	"CRM Lead": [
		{
			"fieldname": TABLE_FIELD,
			"fieldtype": "Table",
			"label": "Form answers",
			"options": ANSWER_DOCTYPE,
			"insert_after": "wp_form_message",
			"module": "Public Site Router",
		}
	]
}


def crm_installed() -> bool:
	return "crm" in frappe.get_installed_apps()


def ensure_custom_fields() -> bool:
	"""after_migrate hook: CRM Lead's form-answers table, only on a site with Frappe CRM (idempotent)."""
	if not crm_installed():
		return False
	create_custom_fields(CRM_LEAD_FIELDS, update=True)
	return True


def split_message(message: str | None) -> list[tuple[str, str]]:
	"""Rows from an older lead's flat message ("Label: value" lines; a line with no label continues the answer
	above it). Used by the backfill patch. Returns (question, answer) pairs in order."""
	rows: list[list[str]] = []
	for line in (message or "").split("\n"):
		label, sep, value = line.partition(": ")
		if sep and 0 < len(label) <= 120 and not label.startswith(" "):
			rows.append([label.strip(), value.strip()])
		elif rows:
			rows[-1][1] = (rows[-1][1] + "\n" + line).strip()
	return [(q, a) for q, a in rows if a]
