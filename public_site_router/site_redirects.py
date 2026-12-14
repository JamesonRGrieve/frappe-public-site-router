# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-site redirects (issue #2): a Public Site's Redirects table answered on its own hosts, from ``before_request``,
so before Frappe's routing and its global Website Route Redirects. ``redirects`` holds the logic."""

from typing import TYPE_CHECKING

import werkzeug.utils
from werkzeug.exceptions import HTTPException

import frappe
from public_site_router import redirects
from public_site_router.router import get_request_site

if TYPE_CHECKING:
	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite


def site_rules(site: PublicSite) -> list[redirects.Rule]:
	"""A Public Site's Redirects rows as rules, in table order."""
	return [
		redirects.Rule(
			source=row.source,
			target=row.target,
			status=int(row.redirect_http_status or redirects.DEFAULT_STATUS),
			forward_query=bool(row.forward_query_parameters),
		)
		for row in site.redirects
	]


def before_request() -> None:
	"""before_request hook: a page request on an enabled Public Site's host that one of its rules matches is
	answered with that rule's redirect."""
	request = frappe.local.request
	if request.method not in redirects.NAVIGATION_METHODS:
		return
	site = get_request_site()
	if not site:
		return
	found = redirects.location(site_rules(site), request.path, request.query_string.decode("latin-1"))
	if found:
		target, status = found
		raise HTTPException(response=werkzeug.utils.redirect(target, status))
