# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tenant portal on a landlord's site (site_tenancies). The gate's bench has no frappe-rentals, so its
records are stood in for at frappe's reads: what is tested is which agreements a signed-in tenant sees, what a
guest gets, and the details the renting app adds through the hook."""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import site_tenancies

COMPANY = "_Test Landlord"
SITE: frappe._dict[str, object] = frappe._dict(name="_Test Landlord Site", company=COMPANY, domains=[])
TENANT = "tenant@example.com"


def lease_details(agreement: dict[str, object]) -> dict[str, object]:
	"""A renting app's hook: the lease's term."""
	return {"term": "Periodic"} if agreement["name"] == "RA-1" else {}


def no_details(_agreement: dict[str, object]) -> None:
	return None


class Records:
	"""The Contacts, links and agreements a site holds; each read records its filters."""

	def __init__(self) -> None:
		self.reads: list[tuple[str, dict[str, object]]] = []

	def get_all(
		self, doctype: str, filters: dict[str, object] | None = None, **_kwargs: object
	) -> list[object]:
		self.reads.append((doctype, dict(filters or {})))
		if doctype == "Contact":
			return ["CONTACT-1"] if (filters or {}).get("user") == TENANT else []
		if doctype == "Dynamic Link":
			return ["Tenant B", "Tenant A", "Tenant A"]
		return [frappe._dict(name="RA-1", status="Out"), frappe._dict(name="RA-2", status="Returned")]


class TestSiteTenancies(FrappeTestCase):
	"""The tenancy page: a tenant's agreements on a site whose company runs rentals."""

	def setUp(self) -> None:
		self.records: Records = Records()

	def on_site(
		self, site: object = SITE, apps: tuple[str, ...] = ("frappe", "rentals"), user: str = TENANT
	) -> ExitStack:
		stack = ExitStack()
		# This app is always installed: frappe.get_attr checks the hook's app against get_installed_apps.
		apps = (*apps, "public_site_router")
		stack.enter_context(patch.object(site_tenancies, "get_request_site", return_value=site))
		stack.enter_context(patch.object(frappe, "get_installed_apps", return_value=list(apps)))
		stack.enter_context(patch.object(frappe, "get_all", side_effect=self.records.get_all))
		stack.enter_context(patch.dict(frappe.session, {"user": user}))
		stack.enter_context(patch.object(frappe.local, "path", "portal/tenancy", create=True))
		hooks = [f"{__name__}.lease_details", f"{__name__}.no_details"]
		stack.enter_context(patch.object(frappe, "get_hooks", return_value=hooks))
		return stack

	def test_a_404_without_rentals_a_site_or_its_company(self) -> None:
		no_company: frappe._dict[str, object] = frappe._dict(company="")
		cases: list[tuple[object, tuple[str, ...]]] = [
			(None, ("rentals",)),
			(no_company, ("rentals",)),
			(SITE, ("frappe",)),
		]
		for site, apps in cases:
			with self.on_site(site=site, apps=apps), self.assertRaises(frappe.PageDoesNotExistError):
				site_tenancies.site_tenancies()

	def test_a_guest_is_asked_to_sign_in(self) -> None:
		with self.on_site(user="Guest"):
			answer = site_tenancies.site_tenancies()
		self.assertEqual(
			answer, {"signed_in": False, "login_url": "/login?redirect-to=/portal/tenancy", "tenancies": []}
		)
		self.assertEqual(self.records.reads, [], "nothing is read for a guest")

	def test_a_user_with_no_customer(self) -> None:
		with self.on_site(user="stranger@example.com"):
			answer = site_tenancies.site_tenancies()
		self.assertEqual((answer["signed_in"], answer["tenancies"]), (True, []))
		self.assertEqual([doctype for doctype, _filters in self.records.reads], ["Contact"])

	def test_a_tenants_agreements_with_the_sites_company(self) -> None:
		with self.on_site():
			answer = site_tenancies.site_tenancies()
		self.assertEqual(
			answer["tenancies"],
			[{"name": "RA-1", "status": "Out", "term": "Periodic"}, {"name": "RA-2", "status": "Returned"}],
		)
		doctype, filters = self.records.reads[-1]
		self.assertEqual(doctype, site_tenancies.AGREEMENT)
		self.assertEqual(
			filters, {"docstatus": 1, "company": COMPANY, "customer": ["in", ["Tenant A", "Tenant B"]]}
		)
