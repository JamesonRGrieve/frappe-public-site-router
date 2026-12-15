# SPDX-License-Identifier: AGPL-3.0-or-later
"""hreflang for a Public Site in several languages (issue #4): a page's address in each language, its alternates with
x-default, the head links and the sitemap's xhtml:link alternates. Pure: no site needed."""

import unittest
import xml.etree.ElementTree as ET
from datetime import date

from public_site_router import languages, seo

EN = {"language": "en", "is_default": 1, "url_prefix": None, "domain": None}
FR = {"language": "fr", "is_default": 0, "url_prefix": "fr", "domain": None}
DE = {"language": "de", "is_default": 0, "url_prefix": None, "domain": "de.example.com"}
NS = {"s": seo.SITEMAP_NAMESPACE, "x": seo.XHTML_NAMESPACE}


class TestAddresses(unittest.TestCase):
	def test_each_language_has_its_address(self) -> None:
		self.assertEqual(languages.address(EN, "example.com", "about"), ("example.com", "about"))
		self.assertEqual(languages.address(FR, "example.com", "about"), ("example.com", "fr/about"))
		self.assertEqual(languages.address(FR, "example.com", ""), ("example.com", "fr"))
		self.assertEqual(languages.address(DE, "example.com", "/about/"), ("de.example.com", "about"))

	def test_alternates_name_every_version_and_x_default(self) -> None:
		links = languages.alternates([EN, FR, DE], "example.com", "about", seo.page_url)
		self.assertEqual(
			links,
			[
				("en", "https://example.com/about"),
				("fr", "https://example.com/fr/about"),
				("de", "https://de.example.com/about"),
				("x-default", "https://example.com/about"),
			],
		)

	def test_without_a_default_there_is_no_x_default(self) -> None:
		links = languages.alternates([FR, DE], "example.com", "about", seo.page_url)
		self.assertEqual(
			links, [("fr", "https://example.com/fr/about"), ("de", "https://de.example.com/about")]
		)

	def test_a_page_in_one_language_has_no_alternates(self) -> None:
		self.assertEqual(languages.alternates([EN], "example.com", "about", seo.page_url), [])

	def test_the_head_links(self) -> None:
		html = seo.hreflang_links([("fr", "https://example.com/fr/a&b")])
		self.assertEqual(html, '<link rel="alternate" hreflang="fr" href="https://example.com/fr/a&amp;b">')
		self.assertEqual(seo.hreflang_links([]), "")


class TestLanguageSitemap(unittest.TestCase):
	def test_entries_keep_the_newest_date_and_their_alternates(self) -> None:
		alternates = (("en", "https://example.com/a"), ("x-default", "https://example.com/a"))
		entries = seo.language_sitemap_entries(
			[
				("https://example.com/fr/a", date(2026, 1, 1), alternates),
				("https://example.com/a", date(2026, 1, 2), alternates),
				("https://example.com/a", date(2026, 1, 3), alternates),
			]
		)
		self.assertEqual(
			[(e.loc, e.lastmod) for e in entries][0], ("https://example.com/a", date(2026, 1, 3))
		)
		self.assertEqual(entries[1].alternates, alternates)

	def test_an_older_listing_keeps_the_newer_date(self) -> None:
		entries = seo.language_sitemap_entries(
			[("https://example.com/a", date(2026, 1, 3), ()), ("https://example.com/a", date(2026, 1, 2), ())]
		)
		self.assertEqual([(e.loc, e.lastmod) for e in entries], [("https://example.com/a", date(2026, 1, 3))])

	def test_the_xml_carries_the_alternates(self) -> None:
		alternates = (("fr", "https://example.com/fr/a"), ("x-default", "https://example.com/a"))
		root = ET.fromstring(seo.sitemap_xml([seo.SitemapEntry("https://example.com/a", None, alternates)]))
		links = root.findall("s:url/x:link", NS)
		self.assertEqual([(link.get("hreflang"), link.get("href")) for link in links], list(alternates))

	def test_no_alternates_no_namespace(self) -> None:
		self.assertNotIn("xhtml", seo.sitemap_xml([seo.SitemapEntry("https://example.com/a", None)]))
