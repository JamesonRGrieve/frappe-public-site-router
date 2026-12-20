# SPDX-License-Identifier: AGPL-3.0-or-later
"""A site's llms.txt and BingSiteAuth.xml, the sitemap's store and hook sources, and the after-migrate canonical
backfill on Builder Pages, against a real test site."""

from collections.abc import Callable
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import seo, site_seo
from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site, on_host
from public_site_router.router import clear_site_map

if TYPE_CHECKING:
	from frappe.database.database import FieldValue
	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite

ZX = "_Test Zephyrex Site"
HOOK = "public_site_router.public_site_router.doctype.public_site.test_site_seo_files.hooked_routes"
REAL_GET_HOOKS: Callable[..., object] = frappe.get_hooks
REAL_GET_META: Callable[..., object] = frappe.get_meta


def hooked_routes(site: PublicSite) -> list[tuple[str, None]]:
	"""A ``public_site_sitemap_routes`` hook: one page under the site's prefix and one outside it."""
	return [(f"{site.route_prefix}/hooked", None), ("elsewhere/page", None)]


def with_sitemap_hook(hook: str, *args: object, **kwargs: object) -> object:
	return [HOOK] if hook == "public_site_sitemap_routes" else REAL_GET_HOOKS(hook, *args, **kwargs)


class MetaWithoutStoreField:
	def has_field(self, fieldname: str) -> bool:
		return False


def website_item_without_store_field(doctype: str, *args: object, **kwargs: object) -> object:
	return MetaWithoutStoreField() if doctype == "Website Item" else REAL_GET_META(doctype, *args, **kwargs)


class TestSiteSeoFiles(FrappeTestCase):
	"""A site's llms.txt, Bing auth file, canonical link and sitemap sources."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.site: PublicSite = make_site(ZX, "zx", ["zephyrex.test"])
		clear_site_map()
		on_host("zephyrex.test")

	def tearDown(self) -> None:
		on_host(None)
		frappe.local.path = None
		frappe.db.rollback()
		clear_site_map()

	def set(self, **values: object) -> None:
		self.site.update(values)
		self.site.save()
		clear_site_map()

	def test_llms_txt_is_the_sites_own_text(self) -> None:
		self.set(llms_txt="  # Zephyrex\n\nIT for small business.  ")
		self.assertEqual(site_seo.llms_txt(), "# Zephyrex\n\nIT for small business.\n")

	def test_no_llms_txt_is_a_404(self) -> None:
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_seo.llms_txt()

	def test_bing_site_auth_names_the_sites_code(self) -> None:
		self.set(bing_site_auth="ABCDEF0123456789")
		self.assertEqual(site_seo.bing_site_auth_xml(), seo.bing_site_auth_xml("ABCDEF0123456789"))

	def test_no_bing_code_is_a_404(self) -> None:
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_seo.bing_site_auth_xml()

	def test_a_page_without_meta_tags_still_gets_its_canonical_link(self) -> None:
		frappe.local.path = "zx/about"
		context: frappe._dict[str, object] = frappe._dict(head_html="")
		site_seo.update_website_context(context)
		self.assertIn(
			'<link rel="canonical" href="https://zephyrex.test/about">', cast("str", context.head_html)
		)
		self.assertNotIn("metatags", context)

	def test_a_doctype_that_is_not_installed_publishes_nothing(self) -> None:
		self.assertEqual(site_seo.published("_Test Doctype Never Installed", {}), [])

	def test_hooked_routes_under_the_sites_prefix_join_the_sitemap(self) -> None:
		with patch.object(frappe, "get_hooks", side_effect=with_sitemap_hook):
			routes = site_seo.site_routes(self.site)
		self.assertIn(("zx/hooked", None), routes)
		self.assertNotIn(("elsewhere/page", None), routes)

	def test_a_store_without_store_scoped_items_lists_none(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", ZX))
		site.webshop_store = "_Test Any Store"
		with (
			patch.object(frappe, "get_meta", side_effect=website_item_without_store_field),
			patch.object(site_seo, "published", wraps=site_seo.published) as published,
		):
			site_seo.site_routes(site)
		self.assertNotIn("Website Item", [call.args[0] for call in published.call_args_list])


class TestBuilderCanonicalBackfill(FrappeTestCase):
	"""The after-migrate canonical backfill on Builder Pages."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_site(ZX, "zx", ["zephyrex.test"])
		clear_site_map()
		frappe.db.delete("Builder Page", {"route": ["in", ["zx/backfill", "landing/backfill"]]})
		self.site_page: str = self.page("zx/backfill")
		self.other_page: str = self.page("landing/backfill")

	def tearDown(self) -> None:
		frappe.db.rollback()
		clear_site_map()

	@staticmethod
	def page(route: str) -> str:
		page = frappe.get_doc(
			{"doctype": "Builder Page", "page_title": route, "route": route, "blocks": "[]"}
		).insert()
		# As a page saved before the router set canonical_url on validate.
		frappe.db.set_value("Builder Page", page.name, "canonical_url", None, update_modified=False)
		return cast("str", page.name)

	def canonical(self, name: str) -> FieldValue | None:
		return frappe.db.get_value("Builder Page", name, "canonical_url")

	def test_site_pages_get_the_template_and_others_are_left_alone(self) -> None:
		site_seo.backfill_builder_canonicals()
		self.assertEqual(self.canonical(self.site_page), seo.BUILDER_CANONICAL_TEMPLATE)
		self.assertIsNone(self.canonical(self.other_page))

	def test_without_builder_nothing_happens(self) -> None:
		with patch.object(frappe.db, "table_exists", return_value=False):
			site_seo.backfill_builder_canonicals()
		self.assertIsNone(self.canonical(self.site_page))
