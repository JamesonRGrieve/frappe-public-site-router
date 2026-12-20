# SPDX-License-Identifier: AGPL-3.0-or-later
"""Host isolation against a real test site: host → site, path → site page, other sites'
prefixes as 404s, only technical routes (plus store routes on store sites) passed through
and everything else a 404, and (with the frappe-webshop fork
installed) per-store listing, search, product pages and cart quotations through the
webshop_store_resolver hook."""

import unittest
from collections.abc import Callable
from importlib import import_module
from typing import TYPE_CHECKING, Protocol, TypedDict, cast
from unittest.mock import patch

from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import seo, site_analytics, site_blog, site_chrome, site_seo
from public_site_router.router import (
	clean_redirect,
	clear_site_map,
	get_request_host,
	get_request_site,
	get_request_store,
	normalize_host,
	not_found_status,
	resolve_path,
)
from public_site_router.tests import schema

if TYPE_CHECKING:
	from frappe.database.database import FieldValue
	from frappe.model.document import Document
	from public_site_router.core_fields import PsrWebPageView
	from public_site_router.router import PublicSite

ZX = "_Test Zephyrex Site"
HUB = "_Test 3S Hub Site"
ZX_STORE = "_Test Zephyrex Store"
HUB_STORE = "_Test 3S Hub Store"

if TYPE_CHECKING:

	class BlogPost(Document):
		"""The blog app's Blog Post, with the fields these tests set."""

		route: str | None
		blog_category: str | None

	class WebsiteItem(Document):
		"""The webshop fork's Website Item, with the method these tests call."""

		def get_context(self, context: frappe._dict[str, object]) -> None: ...


class ProductListing(TypedDict):
	"""What the webshop's ``ProductQuery.query`` returns, as far as these tests read it."""

	items: list[dict[str, str]]


class ProductRow(Protocol):
	"""A row of the webshop's ``get_product_data``."""

	item_code: str
	route: str


class ProductQuery(Protocol):
	"""The webshop's product listing engine (``webshop.webshop.product_data_engine.query``)."""

	def query(self, fields: dict[str, object]) -> ProductListing: ...


class SeoContext(frappe._dict[str, object]):
	"""A page context as the SEO hook reads and writes it."""

	head_html: str
	_head_html: str
	metatags: dict[str, str]
	canonical_url: str
	favicon: str
	public_site_canonical_host: str
	public_site_canonical_path: str


def product_query() -> ProductQuery:
	query = import_module("webshop.webshop.product_data_engine.query")
	return cast("Callable[[], ProductQuery]", query.ProductQuery)()


def product_data(*, search: str, limit: int) -> list[ProductRow]:
	module = import_module("webshop.templates.pages.product_search")
	return cast("Callable[..., list[ProductRow]]", module.get_product_data)(search=search, limit=limit)


class TestPublicSiteSchema(schema.SchemaCase):
	DOCTYPE = "Public Site"


def on_host(host: str | None) -> None:
	"""Make the current request a real Werkzeug request for ``host`` (as Frappe serves it)."""
	frappe.local.request = Request(EnvironBuilder(base_url=f"http://{host}/").get_environ()) if host else None
	frappe.local.flags.pop("public_site_not_found", None)
	frappe.local.flags.pop("public_site_endpoint", None)


def make_site(
	name: str,
	prefix: str,
	domains: list[str],
	company: str | None = None,
	webshop_store: str | None = None,
	blog_category: str | None = None,
) -> PublicSite:
	if frappe.db.exists("Public Site", name):
		frappe.delete_doc("Public Site", name, force=True)
	site = frappe.get_doc(
		{
			"doctype": "Public Site",
			"site_name": name,
			"enabled": 1,
			"company": company,
			"route_prefix": prefix,
			"home_route": "home",
			"webshop_store": webshop_store,
			"blog_category": blog_category,
			"domains": [{"domain": d} for d in domains],
		}
	).insert()
	return cast("PublicSite", site)


def make_web_page(route: str, title: str) -> None:
	frappe.db.delete("Web Page", {"route": route})
	frappe.get_doc(
		{"doctype": "Web Page", "title": title, "route": route, "published": 1, "main_section": title}
	).insert()


class TestPublicSiteRouting(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_site(ZX, "zx", ["zephyrex.test", "www.zephyrex.test"])
		make_site(HUB, "3sh", ["3shub.test"])
		for route, title in (
			("zx/home", "ZX Home"),
			("zx/infrastructure/firewalls", "ZX Firewalls"),
			("3sh/home", "Hub Home"),
			("shared-legal", "Shared Legal"),
		):
			make_web_page(route, title)
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	def test_normalize_host(self) -> None:
		self.assertEqual(normalize_host("WWW.Zephyrex.TEST:443"), "www.zephyrex.test")
		self.assertEqual(normalize_host("zephyrex.test."), "zephyrex.test")
		self.assertEqual(normalize_host(None), "")

	def test_host_selects_site(self) -> None:
		on_host("www.zephyrex.test:8443")
		self.assertEqual(cast("PublicSite", get_request_site()).name, ZX)
		on_host("3shub.test")
		self.assertEqual(cast("PublicSite", get_request_site()).name, HUB)
		on_host("erp.example.test")
		self.assertIsNone(get_request_site())

	def test_root_is_site_home(self) -> None:
		on_host("zephyrex.test")
		self.assertEqual(resolve_path(""), "zx/home")
		on_host("3shub.test")
		self.assertEqual(resolve_path(""), "3sh/home")

	def test_clean_path_maps_into_site_prefix(self) -> None:
		on_host("zephyrex.test")
		self.assertEqual(resolve_path("infrastructure/firewalls"), "zx/infrastructure/firewalls")

	def test_same_path_on_other_site_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("infrastructure/firewalls")

	def test_other_sites_prefix_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("zx/infrastructure/firewalls")

	def test_own_prefix_is_404(self) -> None:
		# a site's pages have exactly one URL: the clean one
		on_host("zephyrex.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("zx/home")

	def test_a_missing_page_is_the_sites_own_not_found_page(self) -> None:
		make_web_page("zx/not-found", "ZX Not Found")
		frappe.db.set_value("Public Site", ZX, "not_found_route", "not-found")
		clear_site_map()
		on_host("zephyrex.test")
		for path in ("no-such-page", "not-found"):
			# the Not Found page is never a page of its own: at its own address it is a 404 too
			self.assertEqual(resolve_path(path), "zx/not-found", path)
			self.assertTrue(frappe.local.flags.public_site_not_found, path)

	def test_nothing_is_routed_before_the_table_exists(self) -> None:
		from public_site_router.router import get_site_map

		clear_site_map()
		with patch.object(frappe.db, "table_exists", return_value=False):
			self.assertIsNone(get_request_site())
			self.assertEqual(get_site_map(), {"hosts": {}, "closed_hosts": {}, "prefixes": {}})
		clear_site_map()

	def test_technical_routes_pass_through(self) -> None:
		on_host("zephyrex.test")
		for route in ("404", "message", "website_script.js", "builder_assets/tokens.css"):
			self.assertEqual(resolve_path(route), route)

	def test_sitemap_and_robots_are_the_sites_own(self) -> None:
		on_host("zephyrex.test")
		self.assertEqual(resolve_path("sitemap.xml"), "public_site_sitemap.xml")
		self.assertEqual(resolve_path("robots.txt"), "public_site_robots.txt")

	def test_seo_pages_are_404_by_their_own_name_on_a_site_host(self) -> None:
		on_host("zephyrex.test")
		for route in ("public_site_sitemap.xml", "public_site_robots.txt"):
			with self.assertRaises(frappe.PageDoesNotExistError):
				resolve_path(route)

	def test_unpublished_by_site_is_404(self) -> None:
		# global pages, ERPNext's generic about/contact and desk. (sitemap.xml is no longer here: a site host serves
		# its own sitemap there, test_sitemap_and_robots_are_the_sites_own.)
		on_host("zephyrex.test")
		for route in ("shared-legal", "about", "contact", "contact/new", "app"):
			with self.subTest(route=route), self.assertRaises(frappe.PageDoesNotExistError):
				resolve_path(route)

	def test_store_routes_404_without_store(self) -> None:
		on_host("zephyrex.test")
		for route in (
			"login",
			"me",
			"orders",
			"cart",
			"all-products",
			"product_search",
			"auctions",
			"auctions/x-abc123",
			"auction-hold",
		):
			with self.subTest(route=route), self.assertRaises(frappe.PageDoesNotExistError):
				resolve_path(route)

	def test_store_routes_pass_through_with_store(self) -> None:
		frappe.db.set_value("Public Site", HUB, "webshop_store", "_Test Any Store", update_modified=False)
		frappe.clear_document_cache("Public Site", HUB)
		for route in (
			"login",
			"update-password",
			"orders",
			"cart",
			"all-products",
			"shop-by-category/x",
			"order/SO-1",
			"auctions",
			"auctions/booster-box-6mlukb",
			"auction-hold",
			"square_hold",
			"helcim_hold",
			"square_checkout",
			"helcim_checkout",
			"moneris_checkout",
			"moneris_hold",
			"payment-success",
			"payment-failed",
		):
			# passed through unchanged: resolved exactly as on a host with no Public Site
			on_host("erp.example.test")
			expected = resolve_path(route)
			on_host("3shub.test")
			self.assertEqual(resolve_path(route), expected)
		for route in ("about", "app", "shared-legal"):
			with self.subTest(route=route), self.assertRaises(frappe.PageDoesNotExistError):
				resolve_path(route)

	def test_site_without_later_columns_still_routes(self) -> None:
		# Between a router upgrade swapping in new code and its migrate adding new Public Site columns,
		# a loaded site has only the original fields. Routing must treat the absent ones as unset.
		from public_site_router.router import is_shared_route, is_site_blog_post, site_home

		pre_migrate = cast("PublicSite", frappe._dict(name=ZX, route_prefix="zx", home_route="home"))
		self.assertEqual(site_home(pre_migrate), "zx/home")
		self.assertFalse(is_site_blog_post(pre_migrate, "anything"))
		self.assertFalse(is_shared_route(pre_migrate, "cart"))
		self.assertTrue(is_shared_route(pre_migrate, "404"))

	def test_erp_host_keeps_everything(self) -> None:
		on_host("erp.example.test")
		for route in ("login", "app", "about", "shared-legal"):
			self.assertEqual(resolve_path(route), route)

	def test_unmapped_host_is_unchanged(self) -> None:
		on_host("erp.example.test")
		self.assertEqual(resolve_path("zx/home"), "zx/home")

	def test_disabled_site_is_not_routed(self) -> None:
		frappe.db.set_value("Public Site", HUB, "enabled", 0)
		clear_site_map()
		on_host("3shub.test")
		self.assertIsNone(get_request_site())

	def test_disabled_site_hosts_serve_nothing(self) -> None:
		frappe.db.set_value("Public Site", HUB, "enabled", 0)
		clear_site_map()
		on_host("3shub.test")
		for route in ("", "login", "about", "3sh/home", "404"):
			with self.subTest(route=route), self.assertRaises(frappe.PageDoesNotExistError):
				resolve_path(route)
		on_host("erp.example.test")  # hosts of no site at all are still untouched
		self.assertEqual(resolve_path("login"), "login")

	def test_duplicate_domain_rejected(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_site("_Test Clash Site", "clash", ["3shub.test"])

	def test_bad_prefix_rejected(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_site("_Test Bad Prefix Site", "two/segments", ["bad.test"])

	def test_web_form_and_sub_pages_map_into_site_prefix(self) -> None:
		frappe.db.delete("Web Form", {"route": "zx/contact"})
		frappe.get_doc(
			{
				"doctype": "Web Form",
				"title": "_Test ZX Contact",
				"route": "zx/contact",
				"doc_type": "ToDo",
				"module": "Website",
				"published": 1,
				"web_form_fields": [
					{"fieldname": "description", "fieldtype": "Text", "label": "Description"}
				],
			}
		).insert()
		on_host("zephyrex.test")
		self.assertEqual(resolve_path("contact"), "zx/contact")
		self.assertEqual(resolve_path("contact/new"), "zx/contact/new")
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("contact/new")

	def test_redirect_to_own_prefix_is_cleaned(self) -> None:
		on_host("www.zephyrex.test")
		for location, expected in (
			("/zx/contact/new", "/contact/new"),
			("/zx/contact/new?key=abc", "/contact/new?key=abc"),
			("/zx/home", "/"),
			("/zx", "/"),
			("https://www.zephyrex.test/zx/contact/new", "https://www.zephyrex.test/contact/new"),
			("https://3shub.test/zx/contact/new", "https://3shub.test/zx/contact/new"),
			("/zxother/page", "/zxother/page"),
			("/login", "/login"),
		):
			response = Response(status=302, headers={"Location": location})
			clean_redirect(response, frappe.local.request)
			self.assertEqual(response.headers["Location"], expected)

	def test_refused_page_is_served_as_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("infrastructure/firewalls")
		response = Response(status=200)
		not_found_status(response, frappe.local.request)
		self.assertEqual(response.status_code, 404)

	def test_served_page_keeps_its_status(self) -> None:
		on_host("zephyrex.test")
		resolve_path("infrastructure/firewalls")
		for status in (200, 302):
			response = Response(status=status)
			not_found_status(response, frappe.local.request)
			self.assertEqual(response.status_code, status)

	def test_redirect_untouched_off_site_or_not_redirect(self) -> None:
		on_host("erp.example.test")
		response = Response(status=302, headers={"Location": "/zx/contact/new"})
		clean_redirect(response, frappe.local.request)
		self.assertEqual(response.headers["Location"], "/zx/contact/new")
		on_host("zephyrex.test")
		response = Response(status=201, headers={"Location": "/zx/contact/new"})
		clean_redirect(response, frappe.local.request)
		self.assertEqual(response.headers["Location"], "/zx/contact/new")

	def test_no_store_without_webshop_store(self) -> None:
		on_host("zephyrex.test")
		self.assertIsNone(get_request_store())


@unittest.skipUnless("blog" in frappe.get_installed_apps(), "blog app not installed")
class TestPublicSiteBlog(FrappeTestCase):
	"""Blog Posts routed under their site's prefix, served only on the site whose Blog Category they belong to."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.delete("Blogger", {"name": "_test-blogger"})
		frappe.get_doc(
			{"doctype": "Blogger", "short_name": "_test-blogger", "full_name": "Test Blogger"}
		).insert()
		self.hub_category: str = self.category("_Test Hub Blog")
		self.zx_category: str = self.category("_Test ZX Blog")
		make_site(ZX, "zx", ["zephyrex.test"], blog_category=self.zx_category)
		make_site(HUB, "3sh", ["3shub.test"], blog_category=self.hub_category)
		make_web_page("3sh/clash", "Hub Clash Page")
		self.post("hub-guide", self.hub_category)
		self.post("zx-notes", self.zx_category)
		self.post("hub-draft", self.hub_category, published=0)
		self.post("clash", self.hub_category)
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	@staticmethod
	def category(title: str) -> str:
		name = frappe.db.get_value("Blog Category", {"title": title})
		return cast(
			"str",
			name
			or frappe.get_doc({"doctype": "Blog Category", "title": title, "published": 1}).insert().name,
		)

	@staticmethod
	def post(route: str, category: str, published: int = 1) -> None:
		frappe.db.delete("Blog Post", {"title": f"_Test {route}"})
		frappe.get_doc(
			{
				"doctype": "Blog Post",
				"title": f"_Test {route}",
				"route": route,
				"blog_category": category,
				"blogger": "_test-blogger",
				"content_type": "HTML",
				"content_html": f"<p>{route}</p>",
				"published": published,
			}
		).insert()

	def test_sitemap_lists_the_listing_and_own_published_posts(self) -> None:
		on_host("3shub.test")
		xml = site_seo.sitemap_xml()
		self.assertIn("<loc>https://3shub.test/</loc>", xml)
		self.assertIn("<loc>https://3shub.test/hub-guide</loc>", xml)
		self.assertIn("<loc>https://3shub.test/clash</loc>", xml)
		self.assertNotIn("hub-draft", xml)
		self.assertNotIn("zx-notes", xml)

	@staticmethod
	def route_of(title: str) -> FieldValue | None:
		return frappe.db.get_value("Blog Post", {"title": f"_Test {title}"}, "route")

	def test_post_route_gets_the_site_prefix(self) -> None:
		self.assertEqual(self.route_of("hub-guide"), "3sh/hub-guide")

	def test_prefixing_twice_is_a_no_op(self) -> None:
		doc = frappe.get_doc("Blog Post", {"title": "_Test hub-guide"})
		doc.save()
		doc.save()
		self.assertEqual(self.route_of("hub-guide"), "3sh/hub-guide")

	def test_change_of_site_re_prefixes(self) -> None:
		doc = cast("BlogPost", frappe.get_doc("Blog Post", {"title": "_Test hub-guide"}))
		doc.blog_category = self.zx_category
		doc.save()
		self.assertEqual(self.route_of("hub-guide"), "zx/hub-guide")

	def test_post_of_no_site_is_untouched(self) -> None:
		self.post("loose-notes", self.category("_Test Siteless Blog"))
		self.assertEqual(self.route_of("loose-notes"), "loose-notes")

	def test_prefix_change_re_routes_the_posts(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", HUB))
		site.route_prefix = "hub"
		site.save()
		self.assertEqual(self.route_of("hub-guide"), "hub/hub-guide")
		self.assertEqual(self.route_of("hub-draft"), "hub/hub-draft")
		self.assertEqual(self.route_of("zx-notes"), "zx/zx-notes")
		site_blog.reroute_posts(self.hub_category, "3sh")
		self.assertEqual(self.route_of("hub-guide"), "hub/hub-guide")

	def test_many_posts_re_route_in_the_background(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", HUB))
		site.route_prefix = "hub"
		with (
			patch.object(site_blog, "REROUTE_INLINE_LIMIT", 0),
			patch.object(site_blog.frappe, "enqueue") as enqueue,
		):
			site.save()
		enqueue.assert_called_once_with(
			"public_site_router.site_blog.reroute_posts",
			category=self.hub_category,
			old_prefix="3sh",
			enqueue_after_commit=True,
		)
		self.assertEqual(self.route_of("hub-guide"), "3sh/hub-guide")

	def test_post_without_category_is_untouched(self) -> None:
		doc = cast("BlogPost", frappe.new_doc("Blog Post"))
		doc.route = "loose-notes"
		site_blog.prefix_post_route(doc)
		self.assertEqual(doc.route, "loose-notes")

	def test_own_post_served_at_its_slug(self) -> None:
		on_host("erp.example.test")
		expected = resolve_path("3sh/hub-guide")
		on_host("3shub.test")
		self.assertEqual(resolve_path("hub-guide"), expected)

	def test_blog_apps_own_link_serves_the_post(self) -> None:
		on_host("3shub.test")
		self.assertEqual(resolve_path("3sh/hub-guide"), resolve_path("hub-guide"))

	def test_other_sites_prefixed_post_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("zx/zx-notes")

	def test_root_routed_post_still_served(self) -> None:
		frappe.db.set_value("Blog Post", {"title": "_Test hub-guide"}, "route", "hub-guide")
		on_host("erp.example.test")
		expected = resolve_path("hub-guide")
		on_host("3shub.test")
		self.assertEqual(resolve_path("hub-guide"), expected)

	def test_other_sites_post_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("zx-notes")
		on_host("zephyrex.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("hub-guide")

	def test_unpublished_post_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("hub-draft")

	def test_root_is_category_listing(self) -> None:
		on_host("3shub.test")
		self.assertEqual(
			resolve_path(""),
			resolve_path_off_site(
				cast("str", frappe.db.get_value("Blog Category", self.hub_category, "route"))
			),
		)

	def test_site_page_wins_over_post(self) -> None:
		on_host("3shub.test")
		self.assertEqual(resolve_path("clash"), "3sh/clash")

	def test_blog_category_unique_per_site(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_site("_Test Clash Site", "clash", ["clash.test"], blog_category=self.hub_category)

	def test_unknown_blog_category_rejected(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_site(
				"_Test Bad Blog Site", "badblog", ["badblog.test"], blog_category="_Test No Such Category"
			)


def resolve_path_off_site(route: str) -> str:
	"""``route`` as a host with no Public Site resolves it (the router passes it on unchanged)."""
	host = get_request_host()
	on_host("erp.example.test")
	try:
		return resolve_path(route)
	finally:
		on_host(host)


@unittest.skipUnless("webshop" in frappe.get_installed_apps(), "frappe-webshop fork not installed")
class TestPublicSiteWebshop(FrappeTestCase):
	"""End-to-end through the frappe-webshop fork's webshop_store_resolver hook."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		settings = frappe.get_doc("Webshop Settings")
		settings.update(
			{
				"enabled": 1,
				"company": "_Test Company",
				"default_customer_group": "_Test Customer Group",
				"quotation_series": "_T-Quotation-",
				"price_list": "_Test Price List India",
			}
		)
		settings.save()
		for store, company, price_list in (
			(ZX_STORE, "_Test Company", "_Test Price List India"),
			(HUB_STORE, "_Test Company 1", "_Test Price List"),
		):
			frappe.db.delete("Webshop Store", {"name": store})
			frappe.get_doc(
				{
					"doctype": "Webshop Store",
					"store_name": store,
					"enabled": 1,
					"company": company,
					"price_list": price_list,
					"default_customer_group": "_Test Customer Group",
					"quotation_series": "_T-Quotation-",
				}
			).insert()
		make_site(ZX, "zx", ["zephyrex.test"], company="_Test Company", webshop_store=ZX_STORE)
		make_site(HUB, "3sh", ["3shub.test"], company="_Test Company 1", webshop_store=HUB_STORE)
		clear_site_map()

		def web_item(item_code: str, store: str) -> str:
			make_website_item = cast(
				"Callable[[Document], list[str]]",
				import_module("webshop.webshop.doctype.website_item.website_item").make_website_item,
			)
			frappe.db.delete("Website Item", {"item_code": item_code})
			name = make_website_item(frappe.get_cached_doc("Item", item_code))[0]
			frappe.db.set_value("Website Item", name, {"webshop_store": store, "published": 1})
			return name

		self.zx_item: str = web_item("_Test Item", ZX_STORE)
		self.hub_item: str = web_item("_Test Item 2", HUB_STORE)

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_store_follows_host(self) -> None:
		from webshop.webshop.doctype.webshop_settings.webshop_settings import get_shopping_cart_settings

		on_host("3shub.test")
		self.assertEqual(get_request_store(), HUB_STORE)
		self.assertEqual(get_shopping_cart_settings().company, "_Test Company 1")
		on_host("erp.example.test")
		self.assertEqual(get_shopping_cart_settings().company, "_Test Company")

	def test_listing_is_store_scoped(self) -> None:
		on_host("zephyrex.test")
		names = [r["name"] for r in product_query().query(fields={})["items"]]
		self.assertIn(self.zx_item, names)
		self.assertNotIn(self.hub_item, names)

	def test_search_is_store_scoped(self) -> None:
		on_host("3shub.test")
		codes = [r.item_code for r in product_data(search="_Test Item", limit=50)]
		self.assertIn("_Test Item 2", codes)
		self.assertNotIn("_Test Item", codes)

	def test_other_stores_product_page_is_404(self) -> None:
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			cast("WebsiteItem", frappe.get_doc("Website Item", self.zx_item)).get_context(frappe._dict())

	def test_product_page_not_cached_in_multi_store(self) -> None:
		on_host("zephyrex.test")
		doc = cast("WebsiteItem", frappe.get_doc("Website Item", self.zx_item))
		# the context Frappe's document renderer starts from: the document's own fields
		context = frappe._dict(doc.as_dict())
		doc.get_context(context)
		self.assertEqual(context.no_cache, 1)

	def test_sitemap_lists_only_the_sites_store_items(self) -> None:
		zx_route = frappe.db.get_value("Website Item", self.zx_item, "route")
		hub_route = frappe.db.get_value("Website Item", self.hub_item, "route")
		on_host("zephyrex.test")
		xml = site_seo.sitemap_xml()
		self.assertIn(f"<loc>https://zephyrex.test/{zx_route}</loc>", xml)
		self.assertNotIn(hub_route, xml)

	def test_prefixed_store_item_is_served_at_its_clean_path_on_its_own_host_only(self) -> None:
		frappe.db.set_value("Website Item", self.zx_item, "route", "zx/etsy-mug", update_modified=False)
		on_host("zephyrex.test")
		self.assertEqual(resolve_path("etsy-mug"), "zx/etsy-mug")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("zx/etsy-mug")  # one URL per page: never by its prefixed route
		on_host("3shub.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("etsy-mug")

	def test_prefixed_store_item_group_is_served_at_its_clean_path(self) -> None:
		group = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "_Test Etsy Section - ZX",
				"parent_item_group": "All Item Groups",
				"show_in_website": 1,
				"route": "zx/etsy-section",
			}
		).insert()
		on_host("zephyrex.test")
		self.assertEqual(resolve_path("etsy-section"), "zx/etsy-section")
		frappe.db.set_value("Item Group", group.name, "show_in_website", 0, update_modified=False)
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("etsy-section")

	def test_unpublished_prefixed_store_item_is_404(self) -> None:
		frappe.db.set_value(
			"Website Item", self.zx_item, {"route": "zx/etsy-mug", "published": 0}, update_modified=False
		)
		on_host("zephyrex.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			resolve_path("etsy-mug")

	def test_public_route_drops_only_the_hosts_own_prefix(self) -> None:
		from public_site_router.router import get_request_public_route

		on_host("zephyrex.test")
		self.assertEqual(get_request_public_route("zx/etsy-mug"), "etsy-mug")
		self.assertEqual(get_request_public_route("3sh/etsy-mug"), "3sh/etsy-mug")
		self.assertEqual(get_request_public_route("zxetsy-mug"), "zxetsy-mug")
		self.assertEqual(get_request_public_route("plain-item"), "plain-item")
		self.assertIsNone(get_request_public_route(cast("str", None)))
		on_host("erp.example.test")
		self.assertEqual(get_request_public_route("zx/etsy-mug"), "zx/etsy-mug")

	def test_sitemap_lists_a_prefixed_store_item_at_its_clean_url(self) -> None:
		frappe.db.set_value("Website Item", self.zx_item, "route", "zx/etsy-mug", update_modified=False)
		on_host("zephyrex.test")
		xml = site_seo.sitemap_xml()
		self.assertIn("<loc>https://zephyrex.test/etsy-mug</loc>", xml)
		self.assertNotIn("zx/etsy-mug", xml)

	def test_store_links_drop_the_hosts_own_prefix(self) -> None:
		frappe.db.set_value("Website Item", self.zx_item, "route", "zx/etsy-mug", update_modified=False)
		on_host("zephyrex.test")
		listing = {r["name"]: r["route"] for r in product_query().query(fields={})["items"]}
		self.assertEqual(listing[self.zx_item], "etsy-mug")
		found = {r.item_code: r.route for r in product_data(search="_Test Item", limit=50)}
		self.assertEqual(found["_Test Item"], "etsy-mug")
		self.assertEqual(frappe.render_template("{{ public_route('/zx/etsy-mug') }}", {}), "/etsy-mug")
		on_host("erp.example.test")
		self.assertEqual(frappe.render_template("{{ public_route('/zx/etsy-mug') }}", {}), "/zx/etsy-mug")

	def test_cart_quotation_uses_store_company(self) -> None:
		from webshop.webshop.shopping_cart.cart import _get_cart_quotation

		on_host("3shub.test")
		quotation = _get_cart_quotation(frappe.get_doc("Customer", "_Test Customer"))
		self.assertEqual(quotation.company, "_Test Company 1")


class TestPublicSiteSeo(FrappeTestCase):
	"""Per-host sitemap, robots.txt, canonical link and Open Graph URLs, against a real test site."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_site(ZX, "zx", ["www.zephyrex.test", "zephyrex.test"])
		make_site(HUB, "3sh", ["3shub.test"])
		for route, title in (
			("zx/home", "ZX Home"),
			("zx/about", "ZX About"),
			("zx/infrastructure/firewalls", "ZX Firewalls"),
			("3sh/home", "Hub Home"),
			("shared-legal", "Shared Legal"),
		):
			make_web_page(route, title)
		make_web_page("zx/draft", "ZX Draft")
		frappe.db.set_value("Web Page", {"route": "zx/draft"}, "published", 0)
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.local.path = None
		frappe.db.rollback()
		clear_site_map()

	def test_sitemap_lists_only_the_sites_published_pages_on_its_canonical_host(self) -> None:
		on_host("www.zephyrex.test")
		xml = site_seo.sitemap_xml()
		for path in ("", "about", "infrastructure/firewalls"):
			self.assertIn(f"<loc>https://zephyrex.test/{path}</loc>", xml)
		# "www.zephyrex" rather than "www.": the sitemap's own namespace is http://www.sitemaps.org/
		for absent in ("zx/", "/home<", "draft", "shared-legal", "3sh", "www.zephyrex"):
			self.assertNotIn(absent, xml)

	def test_robots_names_the_sites_sitemap(self) -> None:
		on_host("www.zephyrex.test")
		self.assertIn("Sitemap: https://zephyrex.test/sitemap.xml", site_seo.robots_txt())

	def test_seo_pages_are_404_off_a_site_host(self) -> None:
		on_host("erp.example.test")
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_seo.sitemap_xml()
		with self.assertRaises(frappe.PageDoesNotExistError):
			site_seo.robots_txt()

	def context(self, endpoint: str, **values: object) -> SeoContext:
		frappe.local.path = endpoint
		return cast(
			"SeoContext",
			frappe._dict(
				{"metatags": cast("frappe._dict[str, str]", frappe._dict()), "head_html": "<meta name=x>"}
				| values
			),
		)

	def test_canonical_and_og_url_name_the_clean_url_on_the_canonical_host(self) -> None:
		on_host("www.zephyrex.test")
		context = self.context("zx/infrastructure/firewalls")
		site_seo.update_website_context(context)
		url = "https://zephyrex.test/infrastructure/firewalls"
		self.assertEqual(context.head_html, f'<meta name=x><link rel="canonical" href="{url}">')
		self.assertEqual(context.metatags["og:url"], url)
		self.assertEqual(context.metatags["og:site_name"], ZX)

	def test_home_canonical_is_the_root(self) -> None:
		on_host("zephyrex.test")
		context = self.context("zx/home")
		site_seo.update_website_context(context)
		self.assertEqual(context.metatags["og:url"], "https://zephyrex.test/")

	def test_home_canonical_follows_the_resolved_endpoint_not_frappes_home_page(self) -> None:
		# For `/` Frappe's own path is its global home page (here: login); the router's resolution is the site's home.
		on_host("zephyrex.test")
		resolve_path("")
		context = self.context("login")
		site_seo.update_website_context(context)
		self.assertEqual(context.metatags["og:url"], "https://zephyrex.test/")
		self.assertIn('href="https://zephyrex.test/"', context.head_html)

	def test_builder_page_gets_its_url_in_context_and_no_second_canonical(self) -> None:
		on_host("www.zephyrex.test")
		context = self.context("zx/about", _head_html="<meta name=b>")
		site_seo.update_website_context(context)
		self.assertEqual(context.public_site_canonical_host, "zephyrex.test")
		self.assertEqual(context.public_site_canonical_path, "/about")
		rendered = frappe.render_template(seo.BUILDER_CANONICAL_TEMPLATE, context)
		self.assertEqual(rendered, "https://zephyrex.test/about")
		self.assertNotIn("canonical", context.head_html)
		self.assertNotIn("canonical", context._head_html)

	def test_not_found_builder_page_prints_no_template_as_its_canonical(self) -> None:
		on_host("zephyrex.test")
		for template in seo.BUILDER_CANONICAL_TEMPLATES:
			context = self.context("zx/missing", http_status_code=404, _head_html="", canonical_url=template)
			site_seo.update_website_context(context)
			self.assertEqual(context.canonical_url, "")

	def test_not_found_builder_page_drops_a_canonical_builder_already_rendered(self) -> None:
		# Builder 1.35 renders canonical_url before the hooks run: the 404 must still print none
		on_host("zephyrex.test")
		context = self.context(
			"zx/missing", http_status_code=404, _head_html="", canonical_url="https://zephyrex.test/missing"
		)
		site_seo.update_website_context(context)
		self.assertEqual(context.canonical_url, "")

	def test_builder_page_off_a_site_host_names_its_own_address(self) -> None:
		on_host("erp.example.test")
		context = self.context("zx/about", _head_html="")
		site_seo.update_website_context(context)
		self.assertEqual(context.public_site_canonical_host, "erp.example.test")

	def test_canonical_template_passes_frappes_url_field_check(self) -> None:
		# canonical_url is a Data field with options URL: Frappe validates it on every save, after validate hooks.
		self.assertTrue(frappe.utils.validate_url(seo.BUILDER_CANONICAL_TEMPLATE))

	def test_site_builder_pages_get_the_canonical_template(self) -> None:
		page = frappe._dict(route="zx/about", canonical_url=None)
		site_seo.set_builder_canonical(cast("Document", page))
		self.assertEqual(page.canonical_url, seo.BUILDER_CANONICAL_TEMPLATE)
		legacy = frappe._dict(route="zx/about", canonical_url="{{ public_site_canonical_url }}")
		site_seo.set_builder_canonical(cast("Document", legacy))
		self.assertEqual(legacy.canonical_url, seo.BUILDER_CANONICAL_TEMPLATE)
		own = frappe._dict(route="zx/about", canonical_url="https://example.test/x")
		site_seo.set_builder_canonical(cast("Document", own))
		self.assertEqual(own.canonical_url, "https://example.test/x")
		other = frappe._dict(route="landing/x", canonical_url=None)
		site_seo.set_builder_canonical(cast("Document", other))
		self.assertIsNone(other.canonical_url)

	def test_images_on_the_erp_host_move_to_the_site_host(self) -> None:
		on_host("zephyrex.test")
		erp_image = frappe.utils.get_url("/files/card.png")
		context = self.context("zx/about", metatags=frappe._dict({"image": erp_image, "og:image": erp_image}))
		site_seo.update_website_context(context)
		self.assertEqual(context.metatags["og:image"], "https://zephyrex.test/files/card.png")
		self.assertEqual(context.metatags["image"], "https://zephyrex.test/files/card.png")

	def test_images_on_a_separate_erp_host_move_to_the_site_host(self) -> None:
		# Production: the ERP has its own https host (get_url() is a whole URL). The rewrite must compare hosts, not
		# the URL's scheme: zephyrex.ca's og:image stayed on erp.zephyrex.ca until this was fixed (2026-11-16).
		on_host("zephyrex.test")
		erp_image = "https://erp.example.test/files/card.png"
		context = self.context("zx/about", metatags=frappe._dict({"image": erp_image, "og:image": erp_image}))
		with patch.object(site_seo, "get_url", return_value="https://erp.example.test"):
			site_seo.update_website_context(context)
		self.assertEqual(context.metatags["og:image"], "https://zephyrex.test/files/card.png")
		self.assertEqual(context.metatags["image"], "https://zephyrex.test/files/card.png")

	def test_site_favicon_is_the_tab_and_home_screen_icon_on_its_host(self) -> None:
		frappe.db.set_value("Public Site", ZX, "favicon", "/files/zephyrex.png")
		clear_site_map()
		on_host("www.zephyrex.test")
		context = self.context("zx/about")
		site_seo.update_website_context(context)
		self.assertEqual(context.favicon, "https://zephyrex.test/files/zephyrex.png")
		self.assertIn(
			'<link rel="apple-touch-icon" href="https://zephyrex.test/files/zephyrex.png">', context.head_html
		)

	def test_no_favicon_keeps_the_website_settings_one(self) -> None:
		on_host("zephyrex.test")
		context = self.context("zx/about", favicon="/assets/erpnext/images/erpnext-favicon.svg")
		site_seo.update_website_context(context)
		self.assertEqual(context.favicon, "/assets/erpnext/images/erpnext-favicon.svg")
		self.assertNotIn("apple-touch-icon", context.head_html)

	def test_nothing_added_off_site_or_on_technical_pages(self) -> None:
		on_host("erp.example.test")
		context = self.context("zx/about")
		site_seo.update_website_context(context)
		self.assertEqual(context.head_html, "<meta name=x>")
		on_host("zephyrex.test")
		for endpoint in ("404", "message"):
			context = self.context(endpoint)
			site_seo.update_website_context(context)
			self.assertNotIn("og:url", context.metatags)

	def test_not_found_page_gets_no_canonical(self) -> None:
		on_host("zephyrex.test")
		context = self.context("zx/missing", http_status_code=404)
		site_seo.update_website_context(context)
		self.assertNotIn("canonical", context.head_html)

	def test_renders_sitemap_and_robots_through_frappe(self) -> None:
		from frappe.website.serve import get_response

		on_host("zephyrex.test")
		sitemap = get_response("sitemap.xml")
		self.assertEqual(sitemap.status_code, 200)
		# Frappe takes the type from the endpoint's extension; the system's mime.types decides which.
		self.assertIn(sitemap.mimetype, ("application/xml", "text/xml"))
		self.assertIn(b"<loc>https://zephyrex.test/about</loc>", sitemap.data)
		robots = get_response("robots.txt")
		self.assertEqual(robots.status_code, 200)
		self.assertEqual(robots.mimetype, "text/plain")
		self.assertIn(b"Sitemap: https://zephyrex.test/sitemap.xml", robots.data)


class TestPublicSiteChrome(FrappeTestCase):
	"""Public Site pages render without Frappe's standard navbar; other hosts keep it."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_site(ZX, "zx", ["zephyrex.test"])
		for route, title in (("zx/home", "ZX Home"), ("shared-legal", "Shared Legal")):
			make_web_page(route, title)
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	def test_site_host_pages_use_the_base_without_navbar(self) -> None:
		on_host("zephyrex.test")
		context: frappe._dict[str, object] = frappe._dict(base_template_path=site_chrome.FRAPPE_BASE)
		site_chrome.update_website_context(context)
		self.assertEqual(context.base_template_path, site_chrome.PUBLIC_SITE_BASE)

	def test_other_hosts_keep_frappes_base(self) -> None:
		on_host("erp.example.test")
		context: frappe._dict[str, object] = frappe._dict(base_template_path=site_chrome.FRAPPE_BASE)
		site_chrome.update_website_context(context)
		self.assertEqual(context.base_template_path, site_chrome.FRAPPE_BASE)

	def test_a_pages_own_base_template_is_kept(self) -> None:
		on_host("zephyrex.test")
		context: frappe._dict[str, object] = frappe._dict(
			base_template_path="some_app/templates/own_base.html"
		)
		site_chrome.update_website_context(context)
		self.assertEqual(context.base_template_path, "some_app/templates/own_base.html")

	def render(self, host: str, path: str) -> str:
		from frappe.website.serve import get_response

		on_host(host)
		frappe.local.path = path
		return get_response(path).data.decode()

	def test_rendered_site_page_and_its_not_found_page_have_no_navbar(self) -> None:
		for path in ("", "no-such-page"):
			html = self.render("zephyrex.test", path)
			self.assertNotIn('class="navbar', html, path or "/")
			self.assertNotIn("/all-products", html, path or "/")
			self.assertIn("<body", html, path or "/")

	def test_rendered_page_off_site_keeps_the_navbar(self) -> None:
		self.assertIn('class="navbar', self.render("erp.example.test", "shared-legal"))


class TestPublicSiteAnalytics(FrappeTestCase):
	"""Per-site analytics providers and site-stamped Frappe view tracking, against a real test site."""

	GA4 = "G-B30D03ZZWZ"

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site_analytics.ensure_custom_fields()
		self.zx: PublicSite = make_site(ZX, "zx", ["zephyrex.test", "www.zephyrex.test"])
		make_site(HUB, "3sh", ["3shub.test"])
		make_web_page("zx/home", "ZX Home")
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.local.path = None
		frappe.db.rollback()
		clear_site_map()

	def configure(self, **values: object) -> None:
		self.zx.update(values)
		self.zx.save()
		clear_site_map()

	def page_head(self, endpoint: str = "zx/home") -> str:
		frappe.local.path = endpoint
		context: frappe._dict[str, object] = frappe._dict(
			{"metatags": cast("frappe._dict[str, str]", frappe._dict()), "head_html": ""}
		)
		site_analytics.update_website_context(context)
		return cast("str", context.head_html)

	def test_ga4_id_is_validated_and_normalised(self) -> None:
		self.configure(ga4_measurement_id=" g-b30d03zzwz ")
		self.assertEqual(self.zx.ga4_measurement_id, self.GA4)
		with self.assertRaises(frappe.ValidationError):
			self.configure(ga4_measurement_id="UA-1234-1")

	def test_matomo_needs_an_https_url_and_a_site_id(self) -> None:
		self.configure(matomo_url="https://matomo.zephyrex.test", matomo_site_id="4")
		self.assertEqual(self.zx.matomo_url, "https://matomo.zephyrex.test/")
		with self.assertRaises(frappe.ValidationError):
			self.configure(matomo_url="http://matomo.zephyrex.test", matomo_site_id="4")
		with self.assertRaises(frappe.ValidationError):
			self.configure(matomo_url="https://matomo.zephyrex.test", matomo_site_id="")

	def test_configured_providers_are_on_the_sites_pages_only(self) -> None:
		self.configure(
			view_tracking=1,
			ga4_measurement_id=self.GA4,
			matomo_url="https://m.zephyrex.test",
			matomo_site_id="4",
		)
		on_host("zephyrex.test")
		head = self.page_head()
		self.assertIn(site_analytics.LOG_ENDPOINT, head)
		self.assertIn(self.GA4, head)
		self.assertIn("matomo.php", head)
		on_host("3shub.test")
		self.assertNotIn(self.GA4, self.page_head("3sh/home"))
		on_host("erp.example.test")
		self.assertEqual(self.page_head(), "")

	def test_no_snippets_on_technical_pages(self) -> None:
		self.configure(ga4_measurement_id=self.GA4)
		on_host("zephyrex.test")
		self.assertEqual(self.page_head("404"), "")

	def beacon(self, host: str, referer: str) -> int:
		frappe.local.request = Request(
			EnvironBuilder(
				base_url=f"https://{host}/",
				method="POST",
				headers=[("Referer", referer), ("User-Agent", "test")],
			).get_environ()
		)
		# log_view is rate limited by client IP, which Frappe sets per request; a test sets its own rather than
		# inheriting whatever an earlier test left behind
		frappe.local.request_ip = "203.0.113.7"
		before = frappe.db.count("Web Page View")
		site_analytics.log_view(
			referrer="https://search.test/?q=private", user_tz="America/Edmonton", source="news"
		)
		from frappe.deferred_insert import save_to_db

		save_to_db()
		return frappe.db.count("Web Page View") - before

	def test_view_is_stamped_with_its_site(self) -> None:
		self.configure(view_tracking=1)
		self.assertEqual(
			self.beacon("www.zephyrex.test", "https://www.zephyrex.test/about?utm_source=news"), 1
		)
		view: PsrWebPageView = cast("PsrWebPageView", frappe.get_last_doc("Web Page View"))
		self.assertEqual((view.path, view.public_site), ("about", ZX))
		self.assertEqual(view.referrer, "https://search.test/")
		self.assertEqual((view.time_zone, view.source), ("America/Edmonton", "news"))

	def test_views_off_site_or_disabled_are_ignored(self) -> None:
		self.configure(view_tracking=1)
		self.assertEqual(self.beacon("zephyrex.test", "https://3shub.test/"), 0)
		self.assertEqual(self.beacon("erp.example.test", "https://erp.example.test/"), 0)
		self.assertEqual(self.beacon("zephyrex.test", "https://zephyrex.test/app/lead"), 0)
		self.configure(view_tracking=0)
		self.assertEqual(self.beacon("zephyrex.test", "https://zephyrex.test/"), 0)

	def test_web_page_view_has_the_public_site_field(self) -> None:
		self.assertTrue(frappe.get_meta("Web Page View").has_field("public_site"))

	def test_renaming_a_site_carries_its_views_and_hosts(self) -> None:
		view = frappe.get_doc({"doctype": "Web Page View", "path": "/", "public_site": ZX}).insert()
		on_host("zephyrex.test")
		self.assertEqual(cast("PublicSite", get_request_site()).name, ZX)
		renamed = frappe.rename_doc("Public Site", ZX, f"{ZX} Renamed")
		self.assertEqual(frappe.db.get_value("Public Site", renamed, "site_name"), renamed)
		self.assertEqual(frappe.db.get_value("Web Page View", view.name, "public_site"), renamed)
		self.assertEqual(cast("PublicSite", get_request_site()).name, renamed)


class TestFormProtectionOnNotFound(FrappeTestCase):
	"""A protected site's Not Found page carries the Turnstile script too: it renders the site's header and footer,
	whose forms (zephyrex.ca's Contact popover) are refused with 403 without a token (2026-11-13)."""

	KEY = "0x4AAAAAAATestSiteKey"

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.site: PublicSite = make_site(ZX, "zx", ["zephyrex.test"])
		self.site.turnstile_site_key = self.KEY
		self.site.save()
		clear_site_map()

	def head(self, endpoint: str, status: int | None = None) -> str:
		from public_site_router import site_forms

		on_host("zephyrex.test")
		frappe.local.path = endpoint
		frappe.local.flags.public_site_endpoint = endpoint
		context: frappe._dict[str, object] = frappe._dict(
			{"head_html": "", "metatags": cast("frappe._dict[str, str]", frappe._dict())}
		)
		if status:
			context.http_status_code = status
		site_forms.update_website_context(context)
		return cast("str", context.head_html)

	def test_turnstile_on_a_normal_page(self) -> None:
		self.assertIn("challenges.cloudflare.com/turnstile", self.head("zx/about"))

	def test_turnstile_on_the_not_found_page(self) -> None:
		self.assertIn("challenges.cloudflare.com/turnstile", self.head("zx/not-found", status=404))

	def test_no_turnstile_off_a_site_host(self) -> None:
		from public_site_router import site_forms

		on_host("erp.example.test")
		context: frappe._dict[str, object] = frappe._dict(
			{"head_html": "", "metatags": cast("frappe._dict[str, str]", frappe._dict())}
		)
		site_forms.update_website_context(context)
		self.assertNotIn("turnstile", cast("str", context.head_html))
