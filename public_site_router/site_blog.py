# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog Posts of a Public Site routed under its prefix (issue #1). ``blog_routes`` holds the logic."""

from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol, cast

import frappe
from frappe.model.document import Document
from public_site_router import blog_routes

if TYPE_CHECKING:
	from public_site_router.router import PublicSite


class _BlogPost(Protocol):
	"""What ``prefix_post_route`` sets on the blog app's Blog Post."""

	route: str


# A site whose prefix changes re-routes up to this many posts in the save itself; more go to a background job.
REROUTE_INLINE_LIMIT = 200


def post_route(route: str, category: str, retired: Iterable[str] = ()) -> str:
	"""The route a post of ``category`` routed ``route`` should carry: ``<prefix>/<slug>`` on the Public Site of that
	category (enabled or not), else ``route`` unchanged. ``retired`` names prefixes no site holds any more (a site's
	old prefix), stripped like a live one. The one code path for the validate hook and a prefix change."""
	prefix = frappe.db.get_value("Public Site", {"blog_category": category}, "route_prefix")
	if not prefix:
		return route
	prefixes = [*cast("list[str]", frappe.get_all("Public Site", pluck="route_prefix")), *retired]
	return blog_routes.site_post_route(route, str(prefix), prefixes)


def prefix_post_route(doc: Document, method: str | None = None) -> None:
	"""Blog Post validate hook: routes a post of a Public Site's Blog Category ``<prefix>/<slug>``. Runs after the
	blog app's own validate, which fills in a missing route."""
	category = cast("str | None", doc.get("blog_category"))
	if not category:
		return
	cast("_BlogPost", doc).route = post_route(cast("str", doc.get("route") or ""), category)


def reroute_posts(category: str, old_prefix: str) -> None:
	"""Re-route every post of ``category`` after its site's prefix changed from ``old_prefix``."""
	for post in frappe.get_all("Blog Post", filters={"blog_category": category}, fields=["name", "route"]):
		route = post_route(post.route or "", category, [old_prefix])
		if route != post.route:
			frappe.db.set_value("Blog Post", post.name, "route", route)


def reroute_on_prefix_change(site: PublicSite) -> None:
	"""Public Site on_update: a changed ``route_prefix`` re-routes the site's posts, in the save when there are few
	and in a background job (after the save commits) when there are more than ``REROUTE_INLINE_LIMIT``."""
	before = site.get_doc_before_save()
	category = cast("str | None", site.get("blog_category"))
	if not before or not category or before.route_prefix == site.route_prefix:
		return
	if frappe.db.count("Blog Post", {"blog_category": category}) <= REROUTE_INLINE_LIMIT:
		reroute_posts(category, before.route_prefix)
		return
	frappe.enqueue(
		"public_site_router.site_blog.reroute_posts",
		category=category,
		old_prefix=before.route_prefix,
		enqueue_after_commit=True,
	)
