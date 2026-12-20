# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public Site's save-time checks, each refusing the one bad value it guards against, on a real test site."""

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

if TYPE_CHECKING:
	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite


def unsaved_site(**fields: object) -> PublicSite:
	"""A Public Site that would pass every check, with ``fields`` laid over it; never inserted."""
	values = {
		"doctype": "Public Site",
		"site_name": "_Test Validation Site",
		"enabled": 1,
		"route_prefix": "val",
		"home_route": "home",
		"domains": [{"domain": "validation.test"}],
	}
	return cast("PublicSite", frappe.get_doc(values | fields))


class TestPublicSiteValidation(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_a_valid_site_passes(self) -> None:
		site = unsaved_site(not_found_route="/val/not-found/", privacy_route="val/privacy")
		site.validate()
		self.assertEqual(site.not_found_route, "val/not-found")
		self.assertEqual(site.privacy_route, "val/privacy")

	def test_migrate_backfills_the_primary_domain_once(self) -> None:
		from public_site_router.public_site_router.doctype.public_site.public_site import (
			backfill_primary_domains,
		)
		from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site

		site = make_site("_Test Backfill Site", "bfill", ["bfill.test", "www.bfill.test"])
		frappe.db.set_value("Public Site", site.name, "primary_domain", None, update_modified=False)
		backfill_primary_domains()
		self.assertEqual(frappe.db.get_value("Public Site", site.name, "primary_domain"), "bfill.test")
		modified = frappe.db.get_value("Public Site", site.name, "modified")
		with patch.object(frappe.db, "set_value") as set_value:
			backfill_primary_domains()
		self.assertNotIn(site.name, [call.args[1] for call in set_value.call_args_list])
		self.assertEqual(frappe.db.get_value("Public Site", site.name, "modified"), modified)

	def test_the_first_domain_is_the_primary_domain(self) -> None:
		site = unsaved_site(domains=[{"domain": "WWW.Primary.test"}, {"domain": "second.test"}])
		site.validate()
		self.assertEqual(site.primary_domain, site.domains[0].domain)
		self.assertNotEqual(site.primary_domain, "second.test")

	def test_a_route_field_must_be_a_route(self) -> None:
		for field in ("not_found_route", "privacy_route"):
			with self.assertRaises(frappe.ValidationError, msg=field):
				unsaved_site(**{field: "Not A Route!"}).validate()

	def test_csp_mode_must_be_a_known_mode(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(csp_mode="Sometimes").validate_csp()

	def test_extra_csp_sources_must_parse(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(csp_sources="made-up-directive https://cdn.example.test").validate_csp()

	def test_a_domain_listed_twice_is_refused(self) -> None:
		site = unsaved_site(domains=[{"domain": "twice.test"}, {"domain": "twice.test"}])
		with self.assertRaises(frappe.ValidationError):
			site.validate_unique_domains()

	def test_a_site_without_domains_skips_the_app_host_check(self) -> None:
		with patch.object(frappe.db, "table_exists", wraps=frappe.db.table_exists) as table_exists:
			unsaved_site(domains=[]).validate_unique_domains()
		self.assertNotIn("App Host", [call.args[0] for call in table_exists.call_args_list])

	def test_webshop_store_needs_the_webshop_fork(self) -> None:
		site = unsaved_site(webshop_store="_Test Any Store")
		with patch.object(frappe.db, "table_exists", return_value=False):
			with self.assertRaises(frappe.ValidationError):
				site.validate_webshop_store()

	def test_webshop_store_must_exist(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(webshop_store="_Test No Such Store").validate_webshop_store()

	def test_blog_category_needs_the_blog_app(self) -> None:
		site = unsaved_site(blog_category="_test-any-category")
		with patch.object(frappe.db, "table_exists", return_value=False):
			with self.assertRaises(frappe.ValidationError):
				site.validate_blog_category()

	def test_matomo_needs_a_numeric_site_id(self) -> None:
		site = unsaved_site(matomo_url="https://matomo.example.test/", matomo_site_id="first")
		with self.assertRaises(frappe.ValidationError):
			site.validate_analytics()

	def test_turnstile_site_key_must_be_a_turnstile_key(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(turnstile_site_key="not-a-key").validate_form_protection()

	def test_content_signal_must_be_known_signals(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(content_signal="search=maybe").validate_crawler_files()

	def test_bing_site_auth_must_be_letters_and_digits(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			unsaved_site(bing_site_auth="<script>").validate_crawler_files()
