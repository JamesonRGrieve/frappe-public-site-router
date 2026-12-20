# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tenant portal on a landlord's public site: a signed-in tenant's rentals and leases with the site's
company.

The agreements are frappe-rentals' Rental Agreements (submitted), of the customers the user's Contact links
to. This app doesn't require rentals: without it, off a site host, or on a site with no company, the page is a
404. A guest gets no agreements, and the page shows a sign-in link back to itself.

Only Rental Agreement's own fields are read here (``AGREEMENT_FIELDS``). The lease's details (term, current
rent, notices and the like) are the renting app's: it adds them through the ``public_site_tenancy_details``
hook, dotted paths each ``fn(agreement) -> dict`` given the agreement's row and returning the keys to add to
it. This app holds no tenancy fields of its own (FDM 2026-12-15).

The page is a Builder Page (or Web Page) whose HTML calls the Jinja method ``site_tenancies()``."""

from __future__ import annotations

from typing import TypedDict, cast
from urllib.parse import quote

import frappe
from frappe.utils import cstr
from public_site_router.router import get_request_site

AGREEMENT = "Rental Agreement"
HOOK = "public_site_tenancy_details"
AGREEMENT_FIELDS = [
	"name",
	"unit_type",
	"unit",
	"item",
	"status",
	"starts_on",
	"ends_on",
	"uom",
	"rate",
	"periods",
	"amount",
	"deposit",
]


def rentals_installed() -> bool:
	return "rentals" in frappe.get_installed_apps()


def _company() -> str:
	"""The request's site's company: a 404 off a site host, on a site with no company, or without
	rentals."""
	site = get_request_site()
	if not site or not site.get("company") or not rentals_installed():
		raise frappe.PageDoesNotExistError
	return cstr(site.get("company"))


def customers_of(user: str) -> list[str]:
	"""The customers the user's Contacts link to."""
	contacts = frappe.get_all("Contact", filters={"user": user}, pluck="name")
	if not contacts:
		return []
	links = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Contact", "parent": ["in", contacts], "link_doctype": "Customer"},
		pluck="link_name",
	)
	return sorted({cstr(link) for link in links if link})


class Answer(TypedDict):
	"""What the tenant portal page shows."""

	signed_in: bool
	login_url: str
	tenancies: list[dict[str, object]]


def site_tenancies() -> Answer:
	"""Jinja method: ``{"signed_in", "login_url", "tenancies"}`` for the site's tenant portal page. Each
	tenancy is a submitted Rental Agreement of the user's customers with the site's company, newest first,
	with whatever the ``public_site_tenancy_details`` hook adds.

	The agreements are read with ``get_all``, limited to the customers the user's own Contact links to (App
	Map rule 12: each tenant sees only their own records)."""
	company = _company()
	path = "/" + cstr(getattr(frappe.local, "path", "")).strip("/")
	login_url = f"/login?redirect-to={quote(path)}"
	answer: Answer = {"signed_in": False, "login_url": login_url, "tenancies": []}
	user = frappe.session.user
	if user == "Guest":
		return answer
	answer["signed_in"] = True
	customers = customers_of(user)
	if not customers:
		return answer
	rows = frappe.get_all(
		AGREEMENT,
		filters={"docstatus": 1, "company": company, "customer": ["in", customers]},
		fields=AGREEMENT_FIELDS,
		order_by="starts_on desc",
	)
	details = [frappe.get_attr(dotted) for dotted in cast("list[str]", frappe.get_hooks(HOOK))]
	tenancies: list[dict[str, object]] = []
	for row in rows:
		tenancy = dict(row)
		for detail in details:
			tenancy.update(detail(dict(row)) or {})
		tenancies.append(tenancy)
	answer["tenancies"] = tenancies
	return answer
