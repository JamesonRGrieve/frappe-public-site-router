# SPDX-License-Identifier: AGPL-3.0-or-later
"""A client approves a timesheet on the business's site (site_timesheets), against ERPNext's test records: sent
from the desk to one of the customer's contacts, shown and answered on the site's page through the expiring key,
and held back from billing while it waits or after it was rejected."""

from __future__ import annotations

import unittest
from datetime import timedelta
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, now_datetime, nowdate
from public_site_router import site_timesheets
from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site, on_host
from public_site_router.router import clear_site_map

if TYPE_CHECKING:
	from public_site_router.router import PublicSite

SITE = "_Test Timesheet Site"
OTHER = "_Test Other Timesheet Site"
COMPANY = "_Test Company"
CUSTOMER = "_Test Customer"


@unittest.skipUnless("erpnext" in frappe.get_installed_apps(), "ERPNext not installed")
class TestSiteTimesheets(FrappeTestCase):
	"""Client approval of timesheets by emailed link, against ERPNext."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.site: PublicSite = make_site(SITE, "tsa", ["hours.test"], company=COMPANY)
		self.site.set("timesheet_approval_route", "timesheet")
		self.site.save()
		other = make_site(OTHER, "tsb", ["other-hours.test"], company="_Test Company 1")
		other.set("timesheet_approval_route", "timesheet")
		other.save()
		clear_site_map()
		self.form_dict: frappe._dict[str, object] = frappe.local.form_dict
		frappe.local.request_ip = "203.0.113.5"
		self.contact: str = self.new_contact(CUSTOMER)
		self.made: int = 0
		self.timesheet: str = self.new_timesheet()

	def tearDown(self) -> None:
		on_host(None)
		frappe.local.form_dict = self.form_dict
		frappe.local.request_ip = None
		frappe.set_user("Administrator")
		frappe.db.rollback()
		clear_site_map()

	def new_contact(self, customer: str, email: str = "client@example.org") -> str:
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Client",
				"email_ids": [{"email_id": email, "is_primary": 1}],
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		)
		return str(contact.insert(ignore_permissions=True).name)

	def new_timesheet(self, submit: bool = True) -> str:
		# Each a day before the last: ERPNext refuses two timesheets whose times overlap.
		self.made += 1
		start = now_datetime() - timedelta(days=self.made)
		doc = frappe.get_doc(
			{
				"doctype": "Timesheet",
				"company": COMPANY,
				"customer": CUSTOMER,
				"time_logs": [
					{"from_time": start, "hours": 2, "description": "Site visit", "is_billable": 1}
				],
			}
		).insert(ignore_permissions=True)
		if submit:
			doc.submit()
		return str(doc.name)

	def send(self, timesheet: str | None = None, contact: str | None = None, site: str = SITE) -> str:
		timesheet, contact = timesheet or self.timesheet, contact or self.contact
		with patch.object(frappe, "sendmail") as sendmail:
			url = site_timesheets.request_approval(timesheet, contact, site)["url"]
		sendmail.assert_called_once()
		self.assertEqual(sendmail.call_args.kwargs["recipients"], ["client@example.org"])
		return url.split("?key=", 1)[1]

	def status(self, timesheet: str | None = None) -> str:
		return str(frappe.db.get_value("Timesheet", timesheet or self.timesheet, "psr_client_status") or "")

	def on_page(self, key: str, host: str = "hours.test") -> None:
		on_host(host)
		frappe.local.form_dict = frappe._dict(key=key)

	def test_the_fields_are_made_only_with_erpnext(self) -> None:
		with patch.object(site_timesheets, "create_custom_fields") as create:
			self.assertTrue(site_timesheets.ensure_custom_fields())
			with patch.object(frappe, "get_installed_apps", return_value=["frappe"]):
				self.assertFalse(site_timesheets.ensure_custom_fields())
		create.assert_called_once_with(site_timesheets.TIMESHEET_FIELDS, update=True)

	def test_sending_marks_it_pending_and_links_the_sites_page(self) -> None:
		with patch.object(frappe, "sendmail"):
			url = site_timesheets.request_approval(self.timesheet, self.contact, SITE)["url"]
		self.assertTrue(url.startswith("https://hours.test/timesheet?key="))
		self.assertEqual(self.status(), "Pending")
		contact = frappe.db.get_value("Timesheet", self.timesheet, "psr_client_contact")
		self.assertEqual(contact, self.contact)

	def test_what_cannot_be_sent(self) -> None:
		draft = self.new_timesheet(submit=False)
		stranger = self.new_contact("_Test Customer 1")
		# A draft; another customer's contact; another company's site.
		for timesheet, contact, site in ((draft, self.contact, SITE), (self.timesheet, stranger, SITE)):
			with self.assertRaises(frappe.ValidationError):
				site_timesheets.request_approval(timesheet, contact, site)
		with self.assertRaises(frappe.ValidationError):
			site_timesheets.request_approval(self.timesheet, self.contact, OTHER)
		# A site with no approval page.
		self.site.set("timesheet_approval_route", "")
		self.site.save()
		with self.assertRaises(frappe.ValidationError):
			site_timesheets.request_approval(self.timesheet, self.contact, SITE)
		denied = patch.object(frappe, "has_permission", return_value=False)
		with denied, self.assertRaises(frappe.PermissionError):
			site_timesheets.request_approval(self.timesheet, self.contact, SITE)

	def test_the_page_shows_the_timesheet(self) -> None:
		self.on_page(self.send())
		shown = site_timesheets.timesheet_for_approval()
		summary = (shown["name"], shown["status"], shown["total_hours"])
		self.assertEqual(summary, (self.timesheet, "Pending", 2.0))
		(line,) = cast("list[dict[str, object]]", shown["lines"])
		self.assertEqual((line["hours"], line["description"]), (2.0, "Site visit"))

	def test_the_page_is_a_404_for_a_bad_key_or_another_site(self) -> None:
		key = self.send()
		here = "hours.test"
		cases = (("", here), ("x" * 65, here), ("nope", here), (key, "other-hours.test"))
		for page_key, host in cases:
			self.on_page(page_key, host)
			with self.assertRaises(frappe.PageDoesNotExistError):
				site_timesheets.timesheet_for_approval()
		frappe.db.set_value("Document Share Key", {"key": key}, "expires_on", add_days(nowdate(), -1))
		self.on_page(key)
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_timesheets.timesheet_for_approval()
		with patch.object(frappe, "get_installed_apps", return_value=["frappe"]):
			self.assertIsNone(site_timesheets._shared(key))

	def test_a_key_for_a_timesheet_never_sent_shows_nothing(self) -> None:
		share = frappe.new_doc("Document Share Key")
		share.update({"reference_doctype": "Timesheet", "reference_docname": self.timesheet})
		share.insert(ignore_permissions=True)
		self.on_page(str(share.get("key")))
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_timesheets.timesheet_for_approval()

	def test_the_client_approves_once(self) -> None:
		key = self.send()
		self.on_page(key)
		frappe.set_user("Guest")
		self.assertEqual(site_timesheets.answer(key, "Approved"), "Approved")
		with self.assertRaises(frappe.ValidationError):
			site_timesheets.answer(key, "Rejected", "Too many hours")
		frappe.set_user("Administrator")
		self.assertEqual(self.status(), "Approved")
		self.assertIsNone(site_timesheets.refuse_unapproved(self.invoice(self.timesheet, None)))

	def test_a_rejection_needs_a_reason_and_holds_billing(self) -> None:
		key = self.send()
		self.on_page(key)
		for decision, note in (("Rejected", " "), ("Maybe", "")):
			with self.assertRaises(frappe.ValidationError):
				site_timesheets.answer(key, decision, note)
		self.assertEqual(site_timesheets.answer(key, "Rejected", "Two hours too many"), "Rejected")
		note = frappe.db.get_value("Timesheet", self.timesheet, "psr_client_note")
		self.assertEqual(note, "Two hours too many")
		with self.assertRaises(frappe.ValidationError):
			site_timesheets.refuse_unapproved(self.invoice(self.timesheet, None))
		with self.assertRaises(frappe.PermissionError):
			site_timesheets.answer("nope", "Approved")

	def test_a_pending_timesheet_is_not_billed_and_an_unsent_one_is(self) -> None:
		self.send()
		with self.assertRaises(frappe.ValidationError):
			site_timesheets.refuse_unapproved(self.invoice(self.timesheet, None))
		self.assertIsNone(site_timesheets.refuse_unapproved(self.invoice(self.new_timesheet(), None)))
		self.assertIsNone(site_timesheets.refuse_unapproved(self.invoice()))

	def invoice(self, *timesheets: str | None) -> frappe._dict[str, object]:
		rows: list[frappe._dict[str, object]] = [frappe._dict(time_sheet=sheet) for sheet in timesheets]
		return frappe._dict(timesheets=rows)
