# SPDX-License-Identifier: AGPL-3.0-or-later
"""Host-isolated public websites on one Frappe site.

Each ``Public Site`` owns a set of host names and a route prefix. On one of its hosts:

* ``/`` serves the page routed ``<prefix>/<home_route>``;
* ``/<path>`` serves the page routed ``<prefix>/<path>`` when one exists (a Web Page or
  Builder Page, or a Web Form and its sub-pages), and a redirect to ``/<prefix>/<path>``
  is sent to ``/<path>`` instead;
* any path whose first segment is a site prefix (its own or another's) is a 404, so a
  site's pages are reachable only through its own clean URLs;
* ``/sitemap.xml``, ``/robots.txt``, ``/llms.txt`` and ``/BingSiteAuth.xml`` are the site's own
  (``site_seo``), naming its canonical host;
* a missing page is a real 404, rendered as the site's own Not Found page when it has one;
* a few technical pages (404/error/message, website_script.js) pass through
  everywhere; account, portal and webshop routes (login, cart, listing, product and item-group
  pages) pass through only on a site with a Webshop Store;
* on a site with a Blog Category, ``/`` serves that category's post listing and ``/<slug>``
  serves a published Blog Post (blog app) of that category routed ``<prefix>/<slug>`` (``site_blog``
  writes the prefix on save). The blog app's own ``/<prefix>/<slug>`` links serve the same post, with
  ``/<slug>`` as its canonical. A post still routed at the root (saved before) is served at ``/<route>``;
* anything else (ERPNext's generic about/contact pages, desk, the global sitemap, other
  pages) is a 404, so a site shows nothing it did not publish.

Hosts of a disabled Public Site serve nothing (every website route is a 404). Static files and
the API are not website routes and are never affected. Hosts that belong to no Public Site
(e.g. the ERP's own host) are not rewritten.

Rendered pages are cached by endpoint, and endpoints are host-specific here, so one
site's cached HTML is never served on another site's host."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Protocol, TypedDict, cast
from urllib.parse import urlsplit, urlunsplit

import frappe
from frappe.website.path_resolver import resolve_path as frappe_resolve_path
from public_site_router import analytics, csp, seo, site_languages
from public_site_router.app_routing import normalize_host

if TYPE_CHECKING:
	from werkzeug.wrappers import Request, Response

	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite

SITE_MAP_CACHE_KEY = "public_site_router_site_map"
HTTP_OK = 200
HTTP_NOT_FOUND = 404
OWN_RESOLVER = "public_site_router.router.resolve_path"
ROUTED_DOCTYPES = ("Web Page", "Builder Page")
# Frappe's session-info cookies, written without HttpOnly for its desk JavaScript (frappe/auth.py set_user_info).
INFO_COOKIES = ("system_user", "full_name", "user_id", "user_image", "user_lang")
# Website routes every Public Site host serves besides its own pages. builder_assets/tokens.css is Builder's
# site-wide colour-token stylesheet, which every Builder Page links.
TECHNICAL_ROUTES = frozenset({"404", "error", "message", "website_script.js", "builder_assets/tokens.css"})
# A site host's sitemap and robots.txt are the site's own (www/public_site_*, built in site_seo).
SEO_ENDPOINTS = {
	"sitemap.xml": "public_site_sitemap.xml",
	"robots.txt": "public_site_robots.txt",
	"llms.txt": "public_site_llms.txt",
	"BingSiteAuth.xml": "public_site_bing.xml",
}
# Website routes served only on a site with a Webshop Store: customer account + portal pages
# and the webshop's own pages (first path segment). Item/Item Group pages are matched by route.
STORE_ACCOUNT_ROUTES = frozenset(
	{
		"login",
		"logout",
		"update-password",
		"complete_signup",
		"me",
		"orders",
		"quotations",
		"invoices",
		"addresses",
	}
)
STORE_PAGE_SEGMENTS = frozenset(
	{"cart", "all-products", "shop-by-category", "product_search", "order", "wishlist", "customer_reviews"}
)
# frappe-auction's pages (first path segment), served like the webshop's own on a site with a Webshop Store:
# the listing and each Auction (`auctions`, `auctions/<slug>`) and the signed-in card-hold page.
# frappe-auction scopes them to the host's store (a WebsiteGenerator with no_cache, so the per-route page
# cache never carries one store's auctions to another host); never in a site's sitemap.
AUCTION_PAGE_SEGMENTS = frozenset({"auctions", "auction-hold"})
# The card pages a store's checkout and an auction's hold send the buyer to (first path segment), served on a
# site with a Webshop Store: the payment apps' checkout and hold pages, and the payments app's result pages
# they return to. Each is the buyer's own payment request, never in a site's sitemap.
PAYMENT_PAGE_SEGMENTS = frozenset(
	{
		"square_checkout",
		"square_hold",
		"helcim_checkout",
		"helcim_hold",
		"moneris_checkout",
		"moneris_hold",
		"payment-success",
		"payment-failed",
	}
)
# The webshop's page generators and the field that publishes each (an Item Group is shown by its
# website generator's condition field; it has no ``published``).
STORE_GENERATOR_DOCTYPES = {"Website Item": "published", "Item Group": "show_in_website"}


class _SiteRow(Protocol):
	"""A row of the Public Site query in ``get_site_map``."""

	name: str
	route_prefix: str
	enabled: int


class _DomainRow(Protocol):
	"""A row of the Public Site Domain query in ``get_site_map``."""

	parent: str
	domain: str


class SiteMap(TypedDict):
	hosts: dict[str, str]
	closed_hosts: dict[str, str]
	prefixes: dict[str, str]


def get_site_map() -> SiteMap:
	"""{"hosts": {host: site}, "prefixes": {prefix: site}} for every enabled Public Site, plus
	"closed_hosts": {host: site} for disabled ones (a site not yet launched, or taken down)."""

	def build() -> SiteMap | None:
		# Installed but not yet migrated (hooks live, tables absent): route nothing rather
		# than fail every web request. Not cached, so the map appears once migrate runs.
		if not frappe.db.table_exists("Public Site"):
			return None
		sites = cast(
			"list[_SiteRow]", frappe.get_all("Public Site", fields=["name", "route_prefix", "enabled"])
		)
		enabled = {s.name for s in sites if s.enabled}
		domains = cast(
			"list[_DomainRow]",
			frappe.get_all(
				"Public Site Domain", filters={"parenttype": "Public Site"}, fields=["parent", "domain"]
			),
		)
		return {
			"hosts": {normalize_host(d.domain): d.parent for d in domains if d.parent in enabled},
			"closed_hosts": {normalize_host(d.domain): d.parent for d in domains if d.parent not in enabled},
			"prefixes": {s.route_prefix: s.name for s in sites if s.enabled},
		}

	return cast("SiteMap | None", frappe.cache.get_value(SITE_MAP_CACHE_KEY, build)) or {
		"hosts": {},
		"closed_hosts": {},
		"prefixes": {},
	}


def clear_site_map() -> None:
	frappe.cache.delete_value(SITE_MAP_CACHE_KEY)


def get_request_host() -> str:
	request = getattr(frappe.local, "request", None)
	return normalize_host(request.host) if request else ""


def get_request_site() -> PublicSite | None:
	"""The Public Site serving this request, or None."""
	host = get_request_host()
	site = get_site_map()["hosts"].get(host) if host else None
	return cast("PublicSite", frappe.get_cached_doc("Public Site", site)) if site else None


def page_site(context: Mapping[str, object]) -> tuple[PublicSite, str] | None:
	"""``(site, endpoint)`` for a page render on a Public Site's host, for update_website_context hooks;
	None off a site host, on technical pages and on 404s."""
	site = get_request_site()
	# The endpoint this router resolved for the request; Frappe's own path for `/` is its global home page (e.g.
	# login), not the site's home.
	resolved = frappe.local.flags.get("public_site_endpoint")
	endpoint = str(resolved or getattr(frappe.local, "path", None) or context.get("path") or "").strip("/")
	not_found = context.get("http_status_code") == HTTP_NOT_FOUND or frappe.local.flags.get(
		"public_site_not_found"
	)
	if not site or endpoint in TECHNICAL_ROUTES or not_found:
		return None
	return site, endpoint


def page_site_or_not_found(context: Mapping[str, object]) -> tuple[PublicSite, str] | None:
	"""``(site, endpoint)`` like ``page_site``, but also on the site's own Not Found page: it renders the site's header
	and footer, with their forms (zephyrex.ca's Contact popover), so it needs what makes those forms work."""
	site = get_request_site()
	resolved = frappe.local.flags.get("public_site_endpoint")
	endpoint = str(resolved or getattr(frappe.local, "path", None) or context.get("path") or "").strip("/")
	if not site or endpoint in TECHNICAL_ROUTES:
		return None
	return site, endpoint


def get_request_store() -> str | None:
	"""webshop_store_resolver hook (frappe-webshop fork): this request's Webshop Store."""
	site = get_request_site()
	return cast("str | None", site.get("webshop_store") or None) if site else None


def get_request_public_route(route: str) -> str:
	"""webshop_route_resolver hook (frappe-webshop fork): the path a stored route is served at on this
	request's host. A store page routed under the site's own prefix (``<prefix>/<slug>``, as an importer
	names a business's items so two stores never collide) is linked as ``<slug>``; any other route, or
	any request off a site host, is unchanged."""
	site = get_request_site()
	if not site or not route:
		return route
	prefix = f"{site.route_prefix}/"
	return route[len(prefix) :] if route.startswith(prefix) else route


def page_exists(route: str) -> bool:
	for doctype in ROUTED_DOCTYPES:
		if frappe.db.table_exists(doctype) and frappe.db.exists(doctype, {"route": route, "published": 1}):
			return True
	return is_web_form_route(route) or is_dynamic_page_route(route)


def is_dynamic_page_route(route: str) -> bool:
	"""A page of a published Web Page with a dynamic route (``<prefix>/storyteller/paint/<code>``); Frappe resolves
	it to that Web Page and passes the parameters to its context."""
	routes = cast(
		"list[str]",
		frappe.get_all("Web Page", filters={"published": 1, "dynamic_route": 1}, pluck="route"),
	)
	return any(seo.matches_dynamic_route(page_route, route) for page_route in routes)


def is_web_form_route(route: str) -> bool:
	"""A published Web Form's own route or one of its sub-pages (new, list, <name>, <name>/edit)."""
	routes = cast("list[str]", frappe.get_all("Web Form", filters={"published": 1}, pluck="route"))
	return any(route == form_route or route.startswith(f"{form_route}/") for form_route in routes)


def is_store_generator_route(route: str) -> bool:
	"""A published Website Item or Item Group page (the webshop's product and category pages)."""
	return any(
		frappe.db.table_exists(doctype) and frappe.db.exists(doctype, {"route": route, field: 1})
		for doctype, field in STORE_GENERATOR_DOCTYPES.items()
	)


def is_site_blog_post(site: PublicSite, route: str) -> bool:
	"""A published Blog Post (blog app) in ``site``'s Blog Category, routed ``route``."""
	category = cast("str | None", site.get("blog_category"))
	return bool(
		category
		and frappe.db.table_exists("Blog Post")
		and frappe.db.exists("Blog Post", {"route": route, "published": 1, "blog_category": category})
	)


def site_home(site: PublicSite) -> str:
	"""The route ``/`` maps to: a blog site's category listing, else its home page."""
	category = cast("str | None", site.get("blog_category"))
	if category:
		return str(frappe.db.get_value("Blog Category", category, "route") or "")
	return f"{site.route_prefix}/{site.home_route}"


def is_shared_route(site: PublicSite, path: str) -> bool:
	"""Whether ``path`` (not one of ``site``'s own pages) may be served on ``site``'s hosts."""
	if path in TECHNICAL_ROUTES:
		return True
	if not site.get("webshop_store"):
		return False
	return (
		path in STORE_ACCOUNT_ROUTES
		or path.split("/", 1)[0] in STORE_PAGE_SEGMENTS | AUCTION_PAGE_SEGMENTS | PAYMENT_PAGE_SEGMENTS
		or is_store_generator_route(path)
	)


def not_found_endpoint(site: PublicSite) -> str | None:
	"""The endpoint of ``site``'s own Not Found page (its ``not_found_route`` under its prefix), or None."""
	route = cast("str", site.get("not_found_route") or "").strip("/")
	return f"{site.route_prefix}/{route}" if route else None


def site_endpoint(site: PublicSite, path: str, prefixes: dict[str, str]) -> str | None:
	"""The route ``path`` maps to on ``site``'s hosts (None = pass through unchanged)."""
	if not path:
		return site_home(site)
	if path in SEO_ENDPOINTS:
		return SEO_ENDPOINTS[path]
	if path.split("/", 1)[0] in prefixes:
		if is_site_blog_post(site, path):
			return path  # the blog app's own link to one of the site's posts (/<route>); canonical is /<slug>
		raise frappe.PageDoesNotExistError
	candidate = f"{site.route_prefix}/{path}"
	if candidate == not_found_endpoint(site):
		raise frappe.PageDoesNotExistError  # the Not Found page is never a page of its own
	if page_exists(candidate):
		return candidate
	if site.get("webshop_store") and is_store_generator_route(candidate):
		return candidate  # the store's own product or category page, routed under its prefix
	if is_site_blog_post(site, candidate):
		return candidate  # one of the site's posts, routed under its prefix (site_blog)
	if is_site_blog_post(site, path) or is_shared_route(site, path):
		return None
	raise frappe.PageDoesNotExistError


def site_path(site: PublicSite, path: str) -> str:
	"""The route ``path`` resolves to on ``site``'s hosts, in the request's language (``site_languages``): a language
	prefix is taken off first, a translation's own route is a 404, and the language's translation of a page is served
	in its place. A site's own page without a prefix is in its default language; a shared route without one keeps the
	visitor's language."""
	row, path, explicit = site_languages.request_language(site, path, get_request_host())
	endpoint = site_endpoint(site, path, get_site_map()["prefixes"])
	if endpoint and site_languages.is_translation(endpoint):
		raise frappe.PageDoesNotExistError
	if row and (explicit or endpoint):
		site_languages.use_language(row, endpoint or path)
		if endpoint and not row.is_default:
			endpoint = site_languages.translated_endpoint(endpoint, row.language)
	return endpoint or path


def get_request_price_list() -> str | None:
	"""webshop_price_list_resolver hook (frappe-webshop fork, #12): the price list of the request's language on its
	Public Site, or None."""
	site = get_request_site()
	return site_languages.price_list(site, frappe.local.lang) if site else None


def resolve_path(path: str) -> str:
	"""website_path_resolver hook. A disabled site's hosts serve nothing (404), so a domain can go
	live in DNS before its site launches without exposing the ERP's own website on it. A missing page on a
	site with its own Not Found page (``not_found_route``) is that page, in the site's own design."""
	site = None
	try:
		site = get_request_site()
		if site:
			path = site_path(site, path)
			frappe.local.flags.public_site_endpoint = path
		elif get_request_host() in get_site_map().get("closed_hosts", {}):
			raise frappe.PageDoesNotExistError
	except frappe.PageDoesNotExistError:
		# Frappe renders a resolver's PageDoesNotExistError as its Not Found page with the request's
		# default status (200); not_found_status gives that response, and the site's own Not Found page,
		# their real 404.
		frappe.local.flags.public_site_not_found = True
		own = not_found_endpoint(site) if site else None
		if own and page_exists(own):
			return resolve_with_other_resolvers(own)
		raise
	return resolve_with_other_resolvers(path)


def not_found_status(response: Response, request: Request) -> None:
	"""after_request hook: a page this router refused is a 404, not a 200 Not Found page, so search
	engines drop it instead of indexing a soft 404."""
	del request
	if frappe.local.flags.get("public_site_not_found") and response.status_code == HTTP_OK:
		response.status_code = HTTP_NOT_FOUND


def security_headers(response: Response, request: Request) -> None:
	"""after_request hook: on a site with Security Headers, every response on its hosts carries HSTS, nosniff, a
	same-origin frame policy and a referrer policy, unless it already sets them; its Content-Security-Policy (or
	the Report-Only form) when CSP is switched on; and none of Frappe's script-readable session-info cookies.

	Frappe writes ``system_user``, ``full_name``, ``user_id``, ``user_image`` and ``user_lang`` on every response,
	without HttpOnly, for its own desk JavaScript. A site host has no use for them: a guest's carry only "Guest", so
	they are dropped, and a signed-in user's are made HttpOnly on a site whose pages load none of Frappe's scripts
	(Standalone Pages). This hook runs before Frappe writes its cookies, so it edits them in the cookie manager."""
	del request
	site = get_request_site()
	if not (site and site.get("security_headers")):
		return
	mode = cast("str", site.get("csp_mode") or "")
	missing = seo.missing_security_headers(set(response.headers.keys()))
	if csp.replaces_frame_options(mode, cast("str", site.get("csp_sources") or "")):
		missing.pop("X-Frame-Options", None)
	response.headers.update(missing)
	if mode in csp.MODES:
		value = csp.policy(
			ga4=bool(site.get("ga4_measurement_id")),
			matomo_base=analytics.matomo_base(cast("str", site.get("matomo_url") or "")) or "",
			turnstile=bool(site.get("turnstile_site_key")),
			extra=cast("str", site.get("csp_sources") or ""),
		)
		for name, header_value in csp.header(mode, value).items():
			response.headers.setdefault(name, header_value)
	manager = getattr(frappe.local, "cookie_manager", None)
	if manager is not None:
		guest = getattr(frappe.session, "user", "Guest") == "Guest"
		for name in INFO_COOKIES:
			if name not in manager.cookies:
				continue
			if guest:
				del manager.cookies[name]
			elif site.get("standalone_pages"):
				manager.cookies[name]["httponly"] = True


def clean_location(site: PublicSite, location: str) -> str:
	"""``location`` with ``site``'s own route prefix removed, so it names the clean URL."""
	url = urlsplit(location)
	if url.netloc and normalize_host(url.netloc) != get_request_host():
		return location
	prefix = f"/{site.route_prefix}"
	if url.path == f"{prefix}/{site.home_route}":
		path = "/"
	elif url.path == prefix or url.path.startswith(f"{prefix}/"):
		path = url.path[len(prefix) :] or "/"
	else:
		return location
	return urlunsplit(url._replace(path=path))


def clean_redirect(response: Response, request: Request) -> None:
	"""after_request hook: pages that redirect to their own route (a Web Form sends ``/<route>``
	to ``/<route>/new``) name the prefixed endpoint, which is a 404 on the site's hosts."""
	del request
	location = response.headers.get("Location")
	if not location or not 300 <= response.status_code < 400:
		return
	site = get_request_site()
	if site:
		response.headers["Location"] = clean_location(site, location)


def resolve_with_other_resolvers(path: str) -> str:
	"""Resolve ``path`` as the remaining chain would have (other apps' resolvers, else Frappe's)."""
	endpoint: str | None = None
	get_attr = cast("Callable[[str], Callable[[str], str | None]]", frappe.get_attr)
	for handler in frappe.get_hooks("website_path_resolver"):
		if handler != OWN_RESOLVER:
			endpoint = get_attr(handler)(path)
	return endpoint if endpoint is not None else frappe_resolve_path(path)
