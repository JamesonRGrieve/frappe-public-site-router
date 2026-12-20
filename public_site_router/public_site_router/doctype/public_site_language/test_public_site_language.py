# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Public Site in several languages (issue #4) against a real test site: a language prefix or domain sets the
request's language and serves the page's translation in its place, a translation's own route is a 404, a shared
route keeps the visitor's language, the canonical names the page's address in the language, the language's price
list answers the webshop, and rows that can't be served are refused."""

from typing import TYPE_CHECKING, cast

import frappe
from frappe.auth import CookieManager
from frappe.tests.utils import FrappeTestCase
from public_site_router import router, site_languages, site_seo
from public_site_router.public_site_router.doctype.public_site.test_public_site import (
	make_site,
	make_web_page,
	on_host,
)
from public_site_router.router import clear_site_map
from public_site_router.tests import schema

if TYPE_CHECKING:
	from public_site_router.router import PublicSite

SITE = "_Test Language Site"
PREFIX = "zxl"
HOST = "lang.test"
DE_HOST = "de.lang.test"


class TestPublicSiteLanguageSchema(schema.SchemaCase):
	DOCTYPE = "Public Site Language"


class TestPublicSiteLanguages(FrappeTestCase):
	"""A Public Site served in English, French and German."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site_languages.ensure_custom_fields()
		for language in ("en", "fr", "de"):
			if not frappe.db.exists("Language", language):
				row = {"language_code": language, "language_name": language}
				frappe.get_doc({"doctype": "Language", **row}).insert()
		site = make_site(SITE, PREFIX, [HOST, DE_HOST])
		site.set(
			"languages",
			[
				{"language": "en", "is_default": 1},
				{"language": "fr", "url_prefix": "fr", "price_list": "_Test Price List France"},
				{"language": "de", "domain": DE_HOST},
			],
		)
		site.save()
		clear_site_map()
		make_web_page(f"{PREFIX}/home", "Home")
		make_web_page(f"{PREFIX}/about", "About")
		make_web_page(f"{PREFIX}/fr-about", "À propos")
		original = frappe.db.get_value("Web Page", {"route": f"{PREFIX}/about"})
		frappe.db.set_value(
			"Web Page",
			{"route": f"{PREFIX}/fr-about"},
			{site_languages.TRANSLATION_OF: original, site_languages.TRANSLATION_LANGUAGE: "fr"},
		)
		self.lang: str = frappe.local.lang

	def tearDown(self) -> None:
		frappe.local.lang = self.lang
		frappe.local.flags.pop("public_site_language_url", None)
		frappe.local.flags.pop("public_site_language", None)
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	def site_path(self, host: str, path: str) -> str:
		on_host(host)
		return router.site_path(frappe.get_cached_doc("Public Site", SITE), path)

	def test_a_prefix_serves_the_translation(self) -> None:
		self.assertEqual(self.site_path(HOST, "fr/about"), f"{PREFIX}/fr-about")
		self.assertEqual(frappe.local.lang, "fr")
		self.assertEqual(frappe.local.flags.public_site_language_url, (None, "fr", f"{PREFIX}/about"))

	def test_a_page_without_translation_is_the_original_in_the_language(self) -> None:
		self.assertEqual(self.site_path(HOST, "fr"), f"{PREFIX}/home")
		self.assertEqual(frappe.local.lang, "fr")

	def test_a_domain_serves_its_language(self) -> None:
		self.assertEqual(self.site_path(DE_HOST, "about"), f"{PREFIX}/about")
		self.assertEqual(frappe.local.lang, "de")

	def test_the_default_language_and_shared_routes(self) -> None:
		self.assertEqual(self.site_path(HOST, "about"), f"{PREFIX}/about")
		self.assertEqual(frappe.local.lang, "en")
		frappe.local.lang = "fr"
		self.assertEqual(self.site_path(HOST, "404"), "404")
		self.assertEqual(frappe.local.lang, "fr", "a shared route keeps the visitor's language")

	def test_canonical_and_hreflang(self) -> None:
		site = cast("PublicSite", frappe.get_cached_doc("Public Site", SITE))
		self.site_path(HOST, "fr/about")
		url, alternates = site_seo.language_urls(site, HOST, f"{PREFIX}/fr-about")
		self.assertEqual(url, f"https://{HOST}/fr/about")
		expected = [
			("en", f"https://{HOST}/about"),
			("fr", f"https://{HOST}/fr/about"),
			("x-default", f"https://{HOST}/about"),
		]
		self.assertEqual(alternates, expected, "no German version: it has no translation")
		frappe.local.flags.pop("public_site_language_url", None)
		self.site_path(HOST, "fr")
		url, alternates = site_seo.language_urls(site, HOST, f"{PREFIX}/home")
		self.assertEqual((url, alternates), (f"https://{HOST}/", []), "untranslated: the default's address")

	def test_the_sitemap_lists_each_version_on_its_host(self) -> None:
		site = cast("PublicSite", frappe.get_cached_doc("Public Site", SITE))
		on_host(HOST)
		locs = {entry.loc: entry for entry in site_seo.language_sitemap_entries(site)}
		self.assertIn(f"https://{HOST}/fr/about", locs)
		self.assertIn(f"https://{HOST}/about", locs)
		self.assertNotIn(
			f"https://{HOST}/fr-about", locs, "a translation is listed as its original's version"
		)
		self.assertNotIn(f"https://{HOST}/fr", locs, "the home page has no French version")
		self.assertIn(("x-default", f"https://{HOST}/about"), locs[f"https://{HOST}/fr/about"].alternates)
		on_host(DE_HOST)
		self.assertEqual(site_seo.language_sitemap_entries(site), [], "no page has a German version")

	def test_the_language_is_kept_in_frappes_cookie(self) -> None:
		saved = getattr(frappe.local, "cookie_manager", None)
		frappe.local.cookie_manager = CookieManager()
		try:
			self.site_path(HOST, "fr/about")
			cookie = frappe.local.cookie_manager.cookies[site_languages.LANGUAGE_COOKIE]
			self.assertEqual(cookie["value"], "fr")
		finally:
			frappe.local.cookie_manager = saved

	def test_a_page_that_is_no_web_page_or_post(self) -> None:
		endpoint = f"{PREFIX}/nowhere"
		self.assertEqual(site_languages.translated_endpoint(endpoint, "fr"), endpoint, "nothing to translate")
		self.assertTrue(site_languages.has_version(endpoint, "fr"), "its text comes through _()")

	def test_rows_naming_no_default_give_the_page_no_alternates(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", SITE))
		for row in site.languages:
			row.is_default = 0
		on_host(HOST)
		url, alternates = site_seo.language_urls(site, HOST, f"{PREFIX}/home")
		self.assertEqual((url, alternates), (f"https://{HOST}/", []), "no version: the page's own address")

	def test_the_sitemap_xml_lists_the_versions(self) -> None:
		on_host(HOST)
		xml = site_seo.sitemap_xml()
		self.assertIn(f"https://{HOST}/fr/about", xml)
		self.assertIn('hreflang="x-default"', xml)

	def test_a_translations_own_route_is_not_found(self) -> None:
		with self.assertRaises(frappe.PageDoesNotExistError):
			self.site_path(HOST, "fr-about")

	def test_the_languages_price_list(self) -> None:
		on_host(HOST)
		frappe.local.lang = "fr"
		self.assertEqual(router.get_request_price_list(), "_Test Price List France")
		frappe.local.lang = "en"
		self.assertIsNone(router.get_request_price_list())
		on_host(None)
		self.assertIsNone(router.get_request_price_list())

	def test_rows_that_cant_be_served_are_refused(self) -> None:
		site = cast("PublicSite", frappe.get_doc("Public Site", SITE))
		site.append("languages", {"language": "fr", "url_prefix": "fr2"})
		with self.assertRaises(frappe.ValidationError):
			site.save()
		site.reload()
		site.languages[1].url_prefix = " /FR/ "
		site.save()
		self.assertEqual(site.languages[1].url_prefix, "fr")
