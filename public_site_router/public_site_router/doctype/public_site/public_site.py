# SPDX-License-Identifier: AGPL-3.0-or-later
import re
from typing import cast

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.website.utils import clear_website_cache
from public_site_router import (
	analytics,
	csp,
	forms,
	menus,
	redirects,
	seo,
	site_blog,
	site_editor_companies,
	site_languages,
	site_redirects,
)
from public_site_router.router import clear_site_map, normalize_host
from public_site_router.site_editors import clear_scope_cache

PREFIX_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ROUTE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9/_-]*$")


class PublicSite(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from public_site_router.public_site_router.doctype.public_site_domain.public_site_domain import (
			PublicSiteDomain,
		)
		from public_site_router.public_site_router.doctype.public_site_editor.public_site_editor import (
			PublicSiteEditor,
		)
		from public_site_router.public_site_router.doctype.public_site_language.public_site_language import (
			PublicSiteLanguage,
		)
		from public_site_router.public_site_router.doctype.public_site_menu_item.public_site_menu_item import (
			PublicSiteMenuItem,
		)
		from public_site_router.public_site_router.doctype.public_site_redirect.public_site_redirect import (
			PublicSiteRedirect,
		)

		bing_site_auth: DF.Data | None
		blog_category: DF.Data | None
		company: DF.Link | None
		content_signal: DF.Data | None
		csp_mode: DF.Literal["", "Report only", "Enforce"]
		csp_sources: DF.SmallText | None
		domains: DF.Table[PublicSiteDomain]
		editors: DF.Table[PublicSiteEditor]
		enabled: DF.Check
		favicon: DF.AttachImage | None
		footer_items: DF.Table[PublicSiteMenuItem]
		ga4_debug: DF.Check
		ga4_measurement_id: DF.Data | None
		home_route: DF.Data
		languages: DF.Table[PublicSiteLanguage]
		llms_txt: DF.LongText | None
		matomo_site_id: DF.Data | None
		matomo_url: DF.Data | None
		not_found_route: DF.Data | None
		primary_domain: DF.Data | None
		privacy_route: DF.Data | None
		redirects: DF.Table[PublicSiteRedirect]
		route_prefix: DF.Data
		runs_ads: DF.Check
		security_headers: DF.Check
		site_name: DF.Data
		standalone_pages: DF.Check
		timesheet_approval_route: DF.Data | None
		top_bar_items: DF.Table[PublicSiteMenuItem]
		turnstile_secret_key: DF.Password | None
		turnstile_site_key: DF.Data | None
		view_tracking: DF.Check
		visitor_ids: DF.Check
		webshop_store: DF.Data | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_route_prefix()
		self.normalize_domains()
		self.validate_unique_domains()
		# The list's Primary Domain column: the first domain is the site's canonical host.
		self.primary_domain = self.domains[0].domain if self.domains else None
		self.validate_webshop_store()
		self.validate_blog_category()
		self.validate_analytics()
		self.validate_form_protection()
		self.validate_crawler_files()
		self.validate_editors()
		self.validate_csp()
		self.validate_redirects()
		self.validate_menus()
		site_languages.validate_languages(self)
		self.home_route = self.home_route.strip("/")
		for field in ("not_found_route", "privacy_route", "timesheet_approval_route"):
			route = (cast("str | None", self.get(field)) or "").strip().strip("/")
			if route and not ROUTE_PATTERN.match(route):
				frappe.throw(
					_("{0} must be a route of lowercase letters, digits, dashes and slashes.").format(
						self.meta.get_label(field)
					)
				)
			self.set(field, route)

	def on_update(self) -> None:
		clear_site_map()
		clear_scope_cache()
		site_blog.reroute_on_prefix_change(self)
		# Each editor's Company User Permissions follow the sites that list them (FDM ruling, 2026-12-14).
		site_editor_companies.sync_site(self)
		# Rendered pages carry the site's analytics and canonical host; drop them so a change shows at once.
		clear_website_cache()

	def on_trash(self) -> None:
		clear_site_map()
		clear_website_cache()

	def after_delete(self) -> None:
		# The site's editors lose the Company User Permission it granted, unless another site of theirs needs it.
		site_editor_companies.sync_site(self)

	def after_rename(self, _old_name: str, _new_name: str, _merge: bool = False) -> None:
		# The site map and rendered pages (og:site_name) name the site; Frappe updates links to it.
		clear_site_map()
		clear_website_cache()

	def validate_csp(self) -> None:
		"""A bad Extra CSP Sources line is refused here, so it is never served (a broken policy would block the
		site's own assets once enforced)."""
		if self.csp_mode and self.csp_mode not in csp.MODES:
			frappe.throw(_("Content Security Policy must be Report only or Enforce."))
		try:
			csp.parse_extra(self.csp_sources or "")
		except ValueError as error:
			frappe.throw(_("Extra CSP Sources: {0}").format(error))

	def validate_redirects(self) -> None:
		"""A redirect that can't be served (a bad pattern or target, a loop) is refused here (issue #2)."""
		for rule, row in zip(site_redirects.site_rules(self), self.redirects, strict=True):
			try:
				redirects.validate(rule)
			except ValueError as error:
				frappe.throw(_("Redirects, row {0}: {1}").format(row.idx, error))

	def validate_menus(self) -> None:
		"""A child item must sit under one top-level item without a URL, as in Website Settings (issue #3)."""
		for fieldname, rows in (("top_bar_items", self.top_bar_items), ("footer_items", self.footer_items)):
			try:
				menus.validate([menus.Item(row.label, row.parent_label or "", row.url or "") for row in rows])
			except ValueError as error:
				frappe.throw(_("{0}, {1}").format(self.meta.get_label(fieldname), error))

	def validate_editors(self) -> None:
		seen: set[str] = set()
		for row in self.editors:
			if row.user in seen:
				frappe.throw(_("{0} is listed twice under Editors.").format(row.user))
			seen.add(row.user)

	def validate_route_prefix(self) -> None:
		self.route_prefix = (self.route_prefix or "").strip("/").lower()
		if not PREFIX_PATTERN.match(self.route_prefix):
			frappe.throw(_("Route Prefix must be one URL segment of lowercase letters, digits and dashes."))

	def normalize_domains(self) -> None:
		for row in self.domains:
			row.domain = normalize_host(row.domain)

	def validate_unique_domains(self) -> None:
		mine = [row.domain for row in self.domains]
		if len(mine) != len(set(mine)):
			frappe.throw(_("A domain is listed twice on this site."))
		taken = frappe.get_all(
			"Public Site Domain",
			filters={"parenttype": "Public Site", "parent": ["!=", self.name], "domain": ["in", mine]},
			fields=["domain", "parent"],
		)
		if taken:
			frappe.throw(
				_("Domain {0} already belongs to site {1}.").format(taken[0].domain, taken[0].parent)
			)
		# An App Host serves an app of the ERP, and its login host holds the ERP's sign-in: neither is a website.
		if mine and frappe.db.table_exists("App Host"):
			for field in ("host", "login_host"):
				host = frappe.db.get_value("App Host", {field: ["in", mine]}, field)
				if host:
					frappe.throw(_("Domain {0} is an App Host or an App Host's Login Host.").format(host))

	def validate_webshop_store(self) -> None:
		if not self.webshop_store:
			return
		if not frappe.db.table_exists("Webshop Store"):
			frappe.throw(_("Webshop Store needs the frappe-webshop fork installed."))
		if not frappe.db.exists("Webshop Store", self.webshop_store):
			frappe.throw(_("Webshop Store {0} does not exist.").format(self.webshop_store))

	def validate_analytics(self) -> None:
		self.ga4_measurement_id = (self.ga4_measurement_id or "").strip().upper()
		if self.ga4_measurement_id and not analytics.valid_ga4_id(self.ga4_measurement_id):
			frappe.throw(_("GA4 Measurement ID must look like G-XXXXXXXXXX."))
		self.matomo_url = (self.matomo_url or "").strip()
		self.matomo_site_id = (self.matomo_site_id or "").strip()
		if not (self.matomo_url or self.matomo_site_id):
			return
		base = analytics.matomo_base(self.matomo_url)
		if base is None:
			frappe.throw(_("Matomo URL must be a plain https:// URL."))
		if not analytics.valid_matomo_site_id(self.matomo_site_id):
			frappe.throw(_("Matomo needs both its URL and this site's numeric Site ID."))
		self.matomo_url = base

	def validate_form_protection(self) -> None:
		self.turnstile_site_key = (self.turnstile_site_key or "").strip()
		if self.turnstile_site_key and not forms.valid_site_key(self.turnstile_site_key):
			frappe.throw(_("Turnstile Site Key must be a Cloudflare Turnstile site key (0x…)."))

	def validate_crawler_files(self) -> None:
		signal = seo.content_signal(self.content_signal)
		if signal is None:
			frappe.throw(
				_(
					"Content Signal must be signals set to yes or no, e.g. search=yes, ai-input=yes, ai-train=no."
				)
			)
		self.content_signal = signal
		self.bing_site_auth = (self.bing_site_auth or "").strip()
		if self.bing_site_auth and not seo.valid_bing_code(self.bing_site_auth):
			frappe.throw(_("Bing Site Auth must be the code from BingSiteAuth.xml (letters and digits)."))

	def validate_blog_category(self) -> None:
		if not self.blog_category:
			return
		if not frappe.db.table_exists("Blog Category"):
			frappe.throw(_("Blog Category needs the blog app installed."))
		if not frappe.db.exists("Blog Category", self.blog_category):
			frappe.throw(_("Blog Category {0} does not exist.").format(self.blog_category))
		taken = frappe.db.get_value(
			"Public Site", {"blog_category": self.blog_category, "name": ["!=", self.name]}, "name"
		)
		if taken:
			frappe.throw(
				_("Blog Category {0} already belongs to site {1}.").format(self.blog_category, taken)
			)


def backfill_primary_domains() -> None:
	"""after_migrate: sites saved before Primary Domain existed get it from their first domain (idempotent)."""
	for site in frappe.get_all("Public Site", fields=["name", "primary_domain"]):
		first = frappe.get_all(
			"Public Site Domain",
			filters={"parent": site.name, "parenttype": "Public Site"},
			fields=["domain"],
			order_by="idx asc",
			limit=1,
		)
		domain = first[0].domain if first else None
		if site.primary_domain != domain:
			frappe.db.set_value("Public Site", site.name, "primary_domain", domain, update_modified=False)
