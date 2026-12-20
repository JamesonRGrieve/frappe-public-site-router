# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Public Site in several languages (issue #4; with frappe-webshop #12).

A site's **Languages** (child Public Site Language: ``language``, ``is_default``, ``url_prefix``, ``domain``,
``price_list``) say which languages it is served in. Empty: one language, exactly as before. Otherwise
(``languages.py`` picks the row):

* a host that is a row's domain serves only that language; on the site's other hosts ``/<url_prefix>/<path>`` serves
  ``<path>`` in that row's language, and a site page at its own path is in the default language;
* the router sets ``frappe.local.lang`` (Frappe's page cache is kept per language, ``_()`` and Translation records
  follow it) and Frappe's ``preferred_language`` cookie, so shared routes after it (cart, login, API calls of a
  guest) keep the language; a shared route reached without a prefix leaves the language as the cookie says;
* a Web Page or Blog Post translated into the language (a published record with ``psr_translation_of`` = the original
  and ``psr_language``; custom fields made after migrate) is served in the original's place; its own route is a 404,
  so each page has one address per language. A page with no translation is the original, with the site's chrome and
  webshop text in the language;
* a page's **versions** (``versions``) are the default language and each language it exists in (``has_version``: a
  Web Page or Blog Post with a published translation; never a Builder Page; any other page, whose text is ``_()``).
  Its canonical (``site_seo.language_urls``) is its address in the request's language when it has a version there,
  else the default's, so an untranslated page under a prefix is never a duplicate; every version, ``x-default`` (the
  default's address) included, is an ``hreflang`` alternate in its head and in the sitemap, which lists each version
  on the host that serves it (a language's own domain lists that language);
* the row's ``price_list`` answers frappe-webshop's ``webshop_price_list_resolver`` (``router.get_request_price_list``),
  so the store sells in that language's currency.

* a site redirect (``site_redirects``) matched under a language's URL prefix is matched without the prefix and sends a
  same-host target under it, so the visitor stays in their language (``redirects.language_location``)."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import TYPE_CHECKING, Any, cast

import frappe
from frappe import _
from public_site_router import languages
from public_site_router.app_routing import normalize_host

if TYPE_CHECKING:
	from public_site_router.public_site_router.doctype.public_site_domain.public_site_domain import (
		PublicSiteDomain,
	)
	from public_site_router.public_site_router.doctype.public_site_language.public_site_language import (
		PublicSiteLanguage,
	)
	from public_site_router.router import PublicSite

TRANSLATION_OF = "psr_translation_of"
TRANSLATION_LANGUAGE = "psr_language"
LANGUAGE_COOKIE = "preferred_language"
# Blog Post is the blog app's (a soft dependency): its fields are made only where it is installed.
TRANSLATION_FIELDS = {
	"Web Page": [
		{
			"fieldname": "psr_language",
			"fieldtype": "Link",
			"options": "Language",
			"label": "Language",
			"insert_after": "route",
			"description": "With Translation Of: this page is that page in this language on its Public Site.",
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_translation_of",
			"fieldtype": "Link",
			"options": "Web Page",
			"label": "Translation Of",
			"insert_after": "psr_language",
			"depends_on": "psr_language",
			"module": "Public Site Router",
		},
	],
	"Blog Post": [
		{
			"fieldname": "psr_language",
			"fieldtype": "Link",
			"options": "Language",
			"label": "Language",
			"insert_after": "route",
			"description": "With Translation Of: this post is that post in this language on its Public Site.",
			"module": "Public Site Router",
		},
		{
			"fieldname": "psr_translation_of",
			"fieldtype": "Link",
			"options": "Blog Post",
			"label": "Translation Of",
			"insert_after": "psr_language",
			"depends_on": "psr_language",
			"module": "Public Site Router",
		},
	],
}


def ensure_custom_fields() -> None:
	"""after_migrate hook: the translation fields on Web Page, and on Blog Post where the blog app is (idempotent)."""
	create_custom_fields = cast(
		"Callable[..., Any]",
		import_module("frappe.custom.doctype.custom_field.custom_field").create_custom_fields,
	)
	present = {
		doctype: rows for doctype, rows in TRANSLATION_FIELDS.items() if frappe.db.table_exists(doctype)
	}
	create_custom_fields(present, update=True)


def validate_languages(site: PublicSite) -> None:
	"""Public Site ``validate``: the rows normalised (prefix lowercase, domain as a host) and servable."""
	rows = cast("list[PublicSiteLanguage]", site.get("languages") or [])
	for row in rows:
		row.url_prefix = (row.url_prefix or "").strip().strip("/").lower() or None
		row.domain = normalize_host(row.domain) if row.domain else None
	route_prefixes = cast("list[str]", frappe.get_all("Public Site", pluck="route_prefix"))
	domains = [row.domain for row in cast("list[PublicSiteDomain]", site.get("domains") or [])]
	found = languages.problems(
		cast("list[languages.Row]", rows), domains, [*route_prefixes, site.route_prefix]
	)
	if found:
		frappe.throw("<br>".join(_(problem) for problem in found), title=_("Languages"))


def request_language(site: PublicSite, path: str, host: str) -> tuple[PublicSiteLanguage | None, str, bool]:
	"""``(row, path, explicit)``: the row the request is in, the path without its language prefix, and whether the
	host or the prefix chose it (else the row is the default one, or None for a site without languages)."""
	rows = cast("list[languages.Row]", site.get("languages") or [])
	if not rows:
		return None, path, False
	row = cast("PublicSiteLanguage | None", languages.host_row(rows, host))
	if row:
		return row, path, True
	found, rest = languages.prefix_row(rows, path)
	row = cast("PublicSiteLanguage | None", found)
	if row:
		return row, rest, True
	return cast("PublicSiteLanguage | None", languages.default_row(rows)), path, False


def use_language(row: PublicSiteLanguage, endpoint: str) -> None:
	"""The request rendered in ``row``'s language: ``frappe.local.lang``, the router's flag and the cookie."""
	frappe.local.lang = row.language
	frappe.local.flags.public_site_language = row.language
	frappe.local.flags.public_site_language_url = (row.domain, row.url_prefix, endpoint)
	manager = getattr(frappe.local, "cookie_manager", None)
	if manager is not None:
		manager.set_cookie(LANGUAGE_COOKIE, row.language)


def translated_doctypes() -> list[str]:
	return [
		doctype
		for doctype in TRANSLATION_FIELDS
		if frappe.db.table_exists(doctype) and frappe.get_meta(doctype).has_field(TRANSLATION_OF)
	]


def is_translation(endpoint: str) -> bool:
	"""Whether ``endpoint`` is a translation's own route (served only in its original's place)."""
	return any(
		frappe.db.exists(doctype, {"route": endpoint, TRANSLATION_OF: ["is", "set"]})
		for doctype in translated_doctypes()
	)


def translated_endpoint(endpoint: str, language: str) -> str:
	"""The route of the published translation into ``language`` of the page routed ``endpoint``; else ``endpoint``."""
	for doctype in translated_doctypes():
		original = frappe.db.get_value(doctype, {"route": endpoint}, "name")
		if not original:
			continue
		filters = {TRANSLATION_OF: original, TRANSLATION_LANGUAGE: language, "published": 1}
		translated = frappe.db.get_value(doctype, filters, "route")
		return str(translated) if translated else endpoint
	return endpoint


def has_version(endpoint: str, language: str) -> bool:
	"""Whether the page at ``endpoint`` exists in ``language``: a Web Page or Blog Post only with a published
	translation into it; a Builder Page never (its text is its own, not ``_()``); any other page (webshop, blog
	listing, forms: their text comes through ``_()`` and Translation records) always."""
	for doctype in translated_doctypes():
		original = frappe.db.get_value(doctype, {"route": endpoint}, "name")
		if original:
			filters = {TRANSLATION_OF: original, TRANSLATION_LANGUAGE: language, "published": 1}
			return bool(frappe.db.exists(doctype, filters))
	return not (
		frappe.db.table_exists("Builder Page") and frappe.db.exists("Builder Page", {"route": endpoint})
	)


def versions(site: PublicSite, endpoint: str) -> list[PublicSiteLanguage]:
	"""``site``'s language rows the page at ``endpoint`` has a version in: the default, and each other with one."""
	return [
		row
		for row in cast("list[PublicSiteLanguage]", site.get("languages") or [])
		if row.is_default or has_version(endpoint, row.language)
	]


def price_list(site: PublicSite, language: str) -> str | None:
	"""The price list ``site``'s row for ``language`` sells from, or None."""
	rows = cast("list[PublicSiteLanguage]", site.get("languages") or [])
	row = next((row for row in rows if row.language == language), None)
	return (str(row.price_list) or None) if row and row.price_list else None
