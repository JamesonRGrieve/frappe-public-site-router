# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Public Site's own menus (issue #3) against a real test site: its pages get its top-bar and footer items, never
Website Settings' shared ones; a menu that can't nest is refused on save."""

from typing import TYPE_CHECKING, cast

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import site_chrome
from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site, on_host
from public_site_router.router import clear_site_map
from public_site_router.tests import schema

if TYPE_CHECKING:
	from public_site_router.router import PublicSite

SITE = "_Test Menu Site"


class TestPublicSiteMenuItemSchema(schema.SchemaCase):
	DOCTYPE = "Public Site Menu Item"


class MenuItem(frappe._dict[str, object]):
	"""A menu row as the templates take it (``site_chrome.site_menu``)."""

	label: str
	url: str | None
	parent_label: str | None
	child_items: list[MenuItem]
	right: int


class MenuContext(frappe._dict[str, object]):
	"""The page context fields the menu hook sets."""

	base_template_path: str
	top_bar_items: list[MenuItem]
	footer_items: list[MenuItem]


def labels(items: list[MenuItem]) -> list[tuple[str, list[str]]]:
	"""Each top-level item's label with its child items' labels."""
	return [
		(item.label, [child.label for child in item.child_items]) for item in items if not item.parent_label
	]


class TestPublicSiteMenus(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site = make_site(SITE, "zxm", ["menu.test"])
		for row in (
			{"label": "Shop"},
			{"label": "Chairs", "parent_label": "Shop", "url": "/chairs"},
			{"label": "Tables", "parent_label": "Shop", "url": "/tables"},
			{"label": "About", "url": "/about"},
		):
			site.append("top_bar_items", row)
		site.append("footer_items", {"label": "Privacy", "url": "/privacy", "right": 1})
		site.save()
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	def hooked(self, host: str) -> MenuContext:
		on_host(host)
		shared = [
			cast(
				"MenuItem", frappe._dict(label="ERP Shop", url="/all-products", child_items=list[MenuItem]())
			)
		]
		context = cast(
			"MenuContext", frappe._dict(base_template_path=site_chrome.FRAPPE_BASE, top_bar_items=shared)
		)
		context.footer_items = shared
		site_chrome.update_website_context(context)
		return context

	def test_site_pages_get_the_sites_menus(self) -> None:
		context = self.hooked("menu.test")
		self.assertEqual(labels(context.top_bar_items), [("Shop", ["Chairs", "Tables"]), ("About", [])])
		self.assertEqual(labels(context.footer_items), [("Privacy", [])])
		self.assertEqual(context.footer_items[0].url, "/privacy")
		self.assertTrue(context.footer_items[0].right)

	def test_a_site_without_menus_shows_none_of_the_shared_ones(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", SITE))
		site.top_bar_items = []
		site.footer_items = []
		site.save()
		clear_site_map()
		context = self.hooked("menu.test")
		self.assertEqual(context.top_bar_items, [])
		self.assertEqual(context.footer_items, [])

	def test_other_hosts_keep_the_shared_menus(self) -> None:
		context = self.hooked("erp.menu-elsewhere.test")
		self.assertEqual(context.top_bar_items[0].label, "ERP Shop")

	def test_the_cached_site_is_not_changed(self) -> None:
		self.hooked("menu.test")
		self.hooked("menu.test")
		cached = cast("PublicSite", frappe.get_cached_doc("Public Site", SITE))
		self.assertFalse(any(row.get("child_items") for row in cached.top_bar_items))

	def test_a_menu_that_cant_nest_is_refused(self) -> None:
		site = frappe.get_doc("Public Site", SITE)
		site.append("top_bar_items", {"label": "Sale", "parent_label": "About", "url": "/sale"})
		with self.assertRaises(frappe.ValidationError) as raised:
			site.save()
		self.assertIn("Top Bar Items", str(raised.exception))
		self.assertIn("has a URL", str(raised.exception))
