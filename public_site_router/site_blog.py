# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog Posts of a Public Site routed under its prefix (issue #1). ``blog_routes`` holds the logic."""

from typing import TYPE_CHECKING

import frappe
from public_site_router import blog_routes

if TYPE_CHECKING:
	from frappe.model.document import Document


def prefix_post_route(doc: Document, method: str | None = None) -> None:
	"""Blog Post validate hook: a post of a Public Site's Blog Category (the site whose ``blog_category`` it is, enabled
	or not) is routed ``<prefix>/<slug>``. Runs after the blog app's own validate, which fills in a missing route."""
	category = doc.get("blog_category")
	if not category:
		return
	prefix = frappe.db.get_value("Public Site", {"blog_category": category}, "route_prefix")
	if not prefix:
		return
	prefixes = frappe.get_all("Public Site", pluck="route_prefix")
	doc.route = blog_routes.site_post_route(doc.get("route") or "", str(prefix), prefixes)
