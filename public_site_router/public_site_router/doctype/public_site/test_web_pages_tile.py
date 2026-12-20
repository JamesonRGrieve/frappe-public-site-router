# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who sees the apps screen's "Web Pages" tile, against a real test site."""

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import web_pages_app


class TestWebPagesTile(FrappeTestCase):
	def tearDown(self) -> None:
		frappe.set_user("Administrator")

	def test_a_user_who_may_edit_web_pages_sees_it(self) -> None:
		frappe.set_user("Administrator")
		self.assertTrue(web_pages_app.can_open_web_pages())

	def test_a_guest_never_sees_it(self) -> None:
		frappe.set_user("Guest")
		self.assertFalse(web_pages_app.can_open_web_pages())
