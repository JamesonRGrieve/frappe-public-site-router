# SPDX-License-Identifier: AGPL-3.0-or-later
"""Form answers as Site Form Answer rows: the guarded CRM Lead table field, and guest Web Form submissions carrying
rows through this app's accept override, against a real test site. The test bench has no Frappe CRM, so the rows ride
on the same table field added to ToDo for the class's run."""

import json
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.tests.utils import FrappeTestCase
from public_site_router import site_form_answers, site_forms
from public_site_router.public_site_router.doctype.public_site.test_public_site import on_host
from public_site_router.tests import schema

if TYPE_CHECKING:
	from frappe.model.document import Document


class TestSiteFormAnswerSchema(schema.SchemaCase):
	DOCTYPE = "Site Form Answer"


FORM = "_Test Site Form Answers"
TODO_FIELD = f"ToDo-{site_form_answers.TABLE_FIELD}"
ROWS = [
	{"question": "ZIP code", "answer": "49534", "form": "Tech donation", "page": "/send-gear"},
	{
		"question": "Description & condition",
		"answer": "Dell laptops\nTwo need RAM",
		"form": "Tech donation",
		"page": "/send-gear",
	},
]


def make_web_form(list_table: bool, login_required: bool = False) -> str:
	"""A published guest Web Form on ToDo; returns its name (Frappe names a Web Form itself, not by title)."""
	fields = [{"fieldname": "description", "fieldtype": "Text Editor", "label": "Description"}]
	if list_table:
		fields.append(
			{
				"fieldname": site_form_answers.TABLE_FIELD,
				"fieldtype": "Table",
				"options": site_form_answers.ANSWER_DOCTYPE,
				"label": "Form answers",
			}
		)
	web_form = frappe.get_doc(
		{
			"doctype": "Web Form",
			"title": FORM,
			"route": "_test-site-form-answers",
			"doc_type": "ToDo",
			"published": 1,
			"login_required": int(login_required),
			"allow_multiple": 1,
			"web_form_fields": fields,
		}
	).insert(ignore_permissions=True)
	return cast("str", web_form.name)


class TestTableField(FrappeTestCase):
	def test_the_answer_doctype_is_a_child_table_in_this_module(self) -> None:
		meta = frappe.get_meta(site_form_answers.ANSWER_DOCTYPE)
		self.assertTrue(meta.istable)
		self.assertEqual(meta.module, "Public Site Router")
		self.assertEqual([f.fieldname for f in meta.fields], ["question", "answer", "form", "page"])

	def test_without_crm_nothing_is_added(self) -> None:
		with (
			patch.object(site_form_answers.frappe, "get_installed_apps", return_value=["frappe", "erpnext"]),
			patch.object(site_form_answers, "create_custom_fields") as create,
		):
			self.assertFalse(site_form_answers.crm_installed())
			self.assertFalse(site_form_answers.ensure_custom_fields())
		create.assert_not_called()

	def test_with_crm_the_lead_gets_the_table(self) -> None:
		with (
			patch.object(site_form_answers.frappe, "get_installed_apps", return_value=["frappe", "crm"]),
			patch.object(site_form_answers, "create_custom_fields") as create,
		):
			self.assertTrue(site_form_answers.crm_installed())
			self.assertTrue(site_form_answers.ensure_custom_fields())
		create.assert_called_once_with(site_form_answers.CRM_LEAD_FIELDS, update=True)
		field = site_form_answers.CRM_LEAD_FIELDS["CRM Lead"][0]
		self.assertEqual(field["fieldname"], "psr_form_answers")
		self.assertEqual(field["fieldtype"], "Table")
		self.assertEqual(field["options"], "Site Form Answer")
		self.assertEqual(field["module"], "Public Site Router")

	def test_the_real_hook_is_a_no_op_on_a_site_without_crm(self) -> None:
		self.assertNotIn("crm", frappe.get_installed_apps())
		self.assertFalse(site_form_answers.ensure_custom_fields())
		self.assertFalse(frappe.db.exists("Custom Field", f"CRM Lead-{site_form_answers.TABLE_FIELD}"))


class TestGuestSubmission(FrappeTestCase):
	@classmethod
	def setUpClass(cls) -> None:
		super().setUpClass()
		field = {**site_form_answers.CRM_LEAD_FIELDS["CRM Lead"][0], "insert_after": "description"}
		create_custom_fields({"ToDo": [field]}, update=True)

	@classmethod
	def tearDownClass(cls) -> None:
		frappe.set_user("Administrator")
		frappe.delete_doc("Custom Field", TODO_FIELD, force=True)
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		on_host(None)

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def submit(self, form: str, data: dict[str, object]) -> Document:
		frappe.set_user("Guest")
		return cast("Document", site_forms.accept(form, json.dumps(data)))

	def saved_rows(self, name: str) -> list[dict[str, object]]:
		frappe.set_user("Administrator")
		rows = cast("list[Document]", frappe.get_doc("ToDo", name).get(site_form_answers.TABLE_FIELD))
		return [{k: r.get(k) for k in ("question", "answer", "form", "page")} for r in rows]

	def test_a_guest_submission_keeps_every_row(self) -> None:
		form = make_web_form(list_table=True)
		doc = self.submit(form, {"description": "lead", site_form_answers.TABLE_FIELD: ROWS})
		self.assertEqual(self.saved_rows(cast("str", doc.name)), ROWS)

	def test_rows_are_dropped_when_the_form_does_not_list_the_table(self) -> None:
		form = make_web_form(list_table=False)
		doc = self.submit(form, {"description": "lead", site_form_answers.TABLE_FIELD: ROWS})
		self.assertEqual(self.saved_rows(cast("str", doc.name)), [])

	def test_a_login_only_form_refuses_a_guest(self) -> None:
		form = make_web_form(list_table=True, login_required=True)
		with self.assertRaisesRegex(frappe.ValidationError, "login"):
			self.submit(form, {"description": "lead", site_form_answers.TABLE_FIELD: ROWS})
