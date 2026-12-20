# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for the pure per-host SEO logic (no bench): canonical host, clean paths, URLs, the
sitemap, robots.txt, the canonical link and moving ERP-host URLs onto a site's host."""

import xml.etree.ElementTree as ET
from datetime import date, datetime
from typing import cast
from urllib.parse import urlsplit

import pytest

from public_site_router import seo

NS = {"s": seo.SITEMAP_NAMESPACE}


class TestPrimaryDomain:
	def test_first_non_www_domain(self) -> None:
		assert seo.primary_domain(["www.zephyrex.ca", "zephyrex.ca"]) == "zephyrex.ca"
		assert seo.primary_domain(["3shub.com", "www.3shub.com"]) == "3shub.com"

	def test_subdomain_host(self) -> None:
		assert seo.primary_domain(["hannah.thegrieves.ca"]) == "hannah.thegrieves.ca"

	def test_only_www_aliases_fall_back_to_the_bare_host(self) -> None:
		assert seo.primary_domain(["www.stifle.ca"]) == "stifle.ca"

	def test_no_domains_is_an_error(self) -> None:
		with pytest.raises(ValueError):
			seo.primary_domain([])


class TestCleanPath:
	@pytest.mark.parametrize(
		("endpoint", "expected"),
		[
			("zephyrex-ca/home", ""),
			("/zephyrex-ca/home/", ""),
			("zephyrex-ca/about", "about"),
			("zephyrex-ca/infrastructure/firewalls", "infrastructure/firewalls"),
			("changing-fuel-injectors", "changing-fuel-injectors"),
			("zephyrex-ca-home", "zephyrex-ca-home"),
		],
	)
	def test_maps_endpoints_to_their_public_paths(self, endpoint: str, expected: str) -> None:
		assert seo.clean_path(endpoint, "zephyrex-ca", "zephyrex-ca/home") == expected

	def test_blog_listing_home(self) -> None:
		assert seo.clean_path("blog/3s-hub", "3shub-ca", "blog/3s-hub") == ""


class TestPageUrl:
	def test_home_and_paths(self) -> None:
		assert seo.page_url("zephyrex.ca", "") == "https://zephyrex.ca/"
		assert seo.page_url("zephyrex.ca", "/about/") == "https://zephyrex.ca/about"

	def test_quotes_unsafe_characters(self) -> None:
		assert seo.page_url("3shub.ca", "posts/a b&c") == "https://3shub.ca/posts/a%20b%26c"


class TestBuilderCanonicalUrl:
	PREFIXES = ("omg-ca", "zx")

	def test_site_page_without_its_own_gets_the_template(self) -> None:
		assert seo.builder_canonical_url("omg-ca/seo", self.PREFIXES, None) == (
			"https://{{ public_site_canonical_host }}{{ public_site_canonical_path }}"
		)
		assert seo.builder_canonical_url("/zx/home", self.PREFIXES, "  ") == seo.BUILDER_CANONICAL_TEMPLATE

	def test_legacy_template_is_replaced(self) -> None:
		legacy = "{{ public_site_canonical_url }}"
		assert (
			seo.builder_canonical_url("omg-ca/seo", self.PREFIXES, legacy) == seo.BUILDER_CANONICAL_TEMPLATE
		)

	def test_template_passes_frappes_url_check(self) -> None:
		# frappe.utils.validate_url (version-16): a scheme and a host (or path), or a leading "/". canonical_url is a URL
		# field checked on every save, after the validate hook has set it.
		parts = urlsplit(seo.BUILDER_CANONICAL_TEMPLATE)
		assert parts.scheme == "https" and parts.netloc
		for legacy in seo.LEGACY_BUILDER_CANONICAL_TEMPLATES:
			legacy_parts = urlsplit(legacy)
			assert not (
				legacy_parts.scheme and (legacy_parts.netloc or legacy_parts.path)
			) and not legacy.startswith("/")

	def test_template_renders_the_clean_url(self) -> None:
		host, path = seo.url_host_and_path("https://zephyrex.test/infrastructure/firewalls")
		rendered = seo.BUILDER_CANONICAL_TEMPLATE.replace("{{ public_site_canonical_host }}", host).replace(
			"{{ public_site_canonical_path }}", path
		)
		assert rendered == "https://zephyrex.test/infrastructure/firewalls"
		assert seo.url_host_and_path("https://zephyrex.test/") == ("zephyrex.test", "/")

	@pytest.mark.parametrize(
		("route", "current"),
		[
			("omg-ca/seo", "https://example.com/seo"),  # the page chose its own
			("omg-ca/seo", seo.BUILDER_CANONICAL_TEMPLATE),  # already set
			("omg-builder-preview/seo", None),  # not under a site prefix
			("omg-cax/seo", None),
			("", None),
			(None, None),
		],
	)
	def test_other_pages_are_left_alone(self, route: str | None, current: str | None) -> None:
		assert seo.builder_canonical_url(route, self.PREFIXES, current) is None

	def test_template_names_the_context_keys(self) -> None:
		assert seo.CANONICAL_HOST_KEY in seo.BUILDER_CANONICAL_TEMPLATE
		assert seo.CANONICAL_PATH_KEY in seo.BUILDER_CANONICAL_TEMPLATE


class TestDynamicRoutes:
	@pytest.mark.parametrize("route", ["project/<name>", "blog/:name", ":id"])
	def test_dynamic(self, route: str) -> None:
		assert seo.is_dynamic_route(route)

	def test_static(self) -> None:
		assert not seo.is_dynamic_route("zephyrex-ca/services/email-calendar")


class TestSitemap:
	ROUTES: list[tuple[str, date | datetime | None]] = [
		("zephyrex-ca/services", datetime(2026, 10, 3, 18, 45)),
		("zephyrex-ca/home", datetime(2026, 10, 9, 13, 0)),
		("zephyrex-ca/about", date(2026, 10, 1)),
		("zephyrex-ca/contact", None),
		("zephyrex-ca/projects/<name>", datetime(2026, 1, 1)),
		("", datetime(2026, 1, 1)),
	]

	def entries(
		self, routes: list[tuple[str, date | datetime | None]] | None = None
	) -> list[seo.SitemapEntry]:
		return seo.sitemap_entries("zephyrex.ca", "zephyrex-ca", "zephyrex-ca/home", routes or self.ROUTES)

	def test_home_first_then_sorted_and_dynamic_or_empty_routes_dropped(self) -> None:
		assert [e.loc for e in self.entries()] == [
			"https://zephyrex.ca/",
			"https://zephyrex.ca/about",
			"https://zephyrex.ca/contact",
			"https://zephyrex.ca/services",
		]

	def test_lastmod_is_the_day(self) -> None:
		by_loc = {e.loc: e.lastmod for e in self.entries()}
		assert by_loc["https://zephyrex.ca/"] == date(2026, 10, 9)
		assert by_loc["https://zephyrex.ca/about"] == date(2026, 10, 1)
		assert by_loc["https://zephyrex.ca/contact"] is None

	def test_a_url_listed_twice_keeps_its_newest_date(self) -> None:
		routes: list[tuple[str, date | datetime | None]] = [
			("blog/hub", None),
			("blog/hub", datetime(2026, 5, 1)),
			("blog/hub", datetime(2026, 4, 1)),
		]
		entries = seo.sitemap_entries("3shub.ca", "3shub-ca", "blog/hub", routes)
		assert entries == [seo.SitemapEntry("https://3shub.ca/", date(2026, 5, 1))]

	def test_xml_is_a_valid_urlset(self) -> None:
		root = ET.fromstring(seo.sitemap_xml(self.entries()))
		assert root.tag == f"{{{seo.SITEMAP_NAMESPACE}}}urlset"
		urls = root.findall("s:url", NS)
		assert [u.findtext("s:loc", namespaces=NS) for u in urls][0] == "https://zephyrex.ca/"
		assert urls[0].findtext("s:lastmod", namespaces=NS) == "2026-10-09"
		contact = next(
			u for u in urls if cast("str", u.findtext("s:loc", namespaces=NS)).endswith("/contact")
		)
		assert contact.find("s:lastmod", NS) is None

	def test_xml_escapes_locations(self) -> None:
		xml = seo.sitemap_xml([seo.SitemapEntry("https://a.ca/x?y=1&z=2", None)])
		assert "<loc>https://a.ca/x?y=1&amp;z=2</loc>" in xml
		ET.fromstring(xml)

	def test_empty_sitemap(self) -> None:
		assert ET.fromstring(seo.sitemap_xml([])).findall("s:url", NS) == []


class TestRobots:
	def test_names_the_sitemap_on_the_canonical_host(self) -> None:
		text = seo.robots_txt("3shub.com")
		assert text.startswith("User-agent: *\n")
		assert text.endswith("\nSitemap: https://3shub.com/sitemap.xml\n")

	def test_disallows_desk_api_and_account_pages(self) -> None:
		lines = seo.robots_txt("3shub.com").splitlines()
		for path in ("/app", "/api/", "/login", "/cart"):
			assert f"Disallow: {path}" in lines
		assert "Disallow: /" not in lines

	def test_no_content_signal_by_default(self) -> None:
		assert "Content-Signal" not in seo.robots_txt("zephyrex.ca")

	def test_content_signal_sits_in_the_all_agents_group(self) -> None:
		text = seo.robots_txt("zephyrex.ca", signal="search=yes, ai-input=yes, ai-train=no")
		lines = text.splitlines()
		group = lines.index("User-agent: *")
		assert lines[group + 1] == "Content-Signal: search=yes, ai-input=yes, ai-train=no"
		assert all(line.startswith("#") for line in lines[:group])
		assert text.endswith("\nSitemap: https://zephyrex.ca/sitemap.xml\n")


class TestContentSignal:
	def test_normalises(self) -> None:
		assert seo.content_signal(" Search=YES ,ai-train = no ") == "search=yes, ai-train=no"

	def test_empty_is_no_signal(self) -> None:
		assert seo.content_signal("") == "" and seo.content_signal(None) == ""

	@pytest.mark.parametrize(
		"value", ["search=maybe", "ai=yes", "search", "search=yes, search=no", "search=yes\nDisallow: /"]
	)
	def test_rejects_anything_else(self, value: str) -> None:
		assert seo.content_signal(value) is None


class TestSecurityHeaders:
	def test_all_four_when_none_are_set(self) -> None:
		assert seo.missing_security_headers(set()) == {
			"Strict-Transport-Security": "max-age=31536000",
			"X-Content-Type-Options": "nosniff",
			"X-Frame-Options": "SAMEORIGIN",
			"Referrer-Policy": "strict-origin-when-cross-origin",
		}

	def test_hsts_has_no_subdomains_or_preload(self) -> None:
		hsts = seo.SECURITY_HEADERS["Strict-Transport-Security"]
		assert "includeSubDomains" not in hsts and "preload" not in hsts

	def test_a_header_the_response_sets_wins_in_any_case(self) -> None:
		missing = seo.missing_security_headers({"x-frame-options", "Content-Type"})
		assert "X-Frame-Options" not in missing and len(missing) == 3


class TestBing:
	def test_site_auth_file(self) -> None:
		assert seo.bing_site_auth_xml("ABCDEF0123456789ABCDEF0123456789") == (
			'<?xml version="1.0"?>\n<users>\n\t<user>ABCDEF0123456789ABCDEF0123456789</user>\n</users>\n'
		)

	@pytest.mark.parametrize("code", ["", None, "short", "<x>injected</x>", "A" * 65])
	def test_rejects_anything_but_a_code(self, code: str | None) -> None:
		assert not seo.valid_bing_code(code)
		with pytest.raises(ValueError):
			seo.bing_site_auth_xml(cast("str", code))


class TestCanonicalLink:
	def test_link(self) -> None:
		assert (
			seo.canonical_link("https://zephyrex.ca/") == '<link rel="canonical" href="https://zephyrex.ca/">'
		)

	def test_escapes_the_href(self) -> None:
		assert (
			seo.canonical_link('https://a.ca/"x"&y')
			== '<link rel="canonical" href="https://a.ca/&quot;x&quot;&amp;y">'
		)


class TestRehost:
	ERP = {"erp.zephyrex.ca"}

	def test_moves_erp_host_urls_onto_the_site_host(self) -> None:
		url = "https://erp.zephyrex.ca/files/site-og-3shub-com__home.png"
		assert seo.rehost(url, self.ERP, "3shub.com") == "https://3shub.com/files/site-og-3shub-com__home.png"

	def test_upgrades_to_https(self) -> None:
		assert (
			seo.rehost("http://erp.zephyrex.ca/files/a.png", self.ERP, "zephyrex.ca")
			== "https://zephyrex.ca/files/a.png"
		)

	def test_keeps_other_hosts_and_relative_urls(self) -> None:
		assert (
			seo.rehost("https://cdn.example.com/a.png", self.ERP, "zephyrex.ca")
			== "https://cdn.example.com/a.png"
		)
		assert seo.rehost("/files/a.png", self.ERP, "zephyrex.ca") == "/files/a.png"

	def test_host_match_ignores_case(self) -> None:
		assert seo.rehost("https://ERP.zephyrex.ca/x", self.ERP, "zephyrex.ca") == "https://zephyrex.ca/x"

	def test_host_match_ignores_the_port(self) -> None:
		assert seo.rehost("http://erp.zephyrex.ca:6380/x", self.ERP, "zephyrex.ca") == "https://zephyrex.ca/x"


class TestSiteAssetUrl:
	ERP = {"erp.zephyrex.ca"}

	def test_site_relative_file_gains_the_canonical_host(self) -> None:
		assert (
			seo.site_asset_url("/files/zephyrex.png", self.ERP, "zephyrex.ca")
			== "https://zephyrex.ca/files/zephyrex.png"
		)

	def test_erp_host_file_moves_onto_the_site(self) -> None:
		url = "https://erp.zephyrex.ca/files/3shub.png"
		assert seo.site_asset_url(url, self.ERP, "3shub.com") == "https://3shub.com/files/3shub.png"

	def test_other_absolute_and_protocol_relative_urls_are_kept(self) -> None:
		assert (
			seo.site_asset_url("https://cdn.example.com/i.png", self.ERP, "3shub.com")
			== "https://cdn.example.com/i.png"
		)
		assert (
			seo.site_asset_url("//cdn.example.com/i.png", self.ERP, "3shub.com") == "//cdn.example.com/i.png"
		)


class TestTouchIcon:
	def test_link_is_escaped(self) -> None:
		assert (
			seo.touch_icon_link('https://a.ca/f "x".png')
			== '<link rel="apple-touch-icon" href="https://a.ca/f &quot;x&quot;.png">'
		)


class TestDynamicRouteMatching:
	@pytest.mark.parametrize(
		("route", "path"),
		[
			("3shub-ca/storyteller/paint/<code>", "3shub-ca/storyteller/paint/T87"),
			("3shub-ca/storyteller/option/<model>/<code>", "3shub-ca/storyteller/option/Z16A/302"),
			("3shub-ca/docs/<path:rest>", "3shub-ca/docs/a/b/c"),
			("3shub-ca/storyteller/paint/:code", "3shub-ca/storyteller/paint/T87/"),
		],
	)
	def test_matches(self, route: str, path: str) -> None:
		assert seo.matches_dynamic_route(route, path)

	@pytest.mark.parametrize(
		("route", "path"),
		[
			("3shub-ca/storyteller/paint/<code>", "3shub-ca/storyteller/paint"),
			("3shub-ca/storyteller/paint/<code>", "3shub-ca/storyteller/paint/T87/extra"),
			("3shub-ca/storyteller/paint/<code>", "zephyrex-ca/storyteller/paint/T87"),
			(
				"3shub-ca/storyteller/paint",
				"3shub-ca/storyteller/paint",
			),  # a static route is not a dynamic one
			("3shub-ca/a.b/<code>", "3shub-ca/aXb/T87"),  # literal parts are matched literally
		],
	)
	def test_does_not_match(self, route: str, path: str) -> None:
		assert not seo.matches_dynamic_route(route, path)
