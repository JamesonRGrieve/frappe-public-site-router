# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Site Editor's Company User Permissions, kept in step with the sites that list them (rules in ``editor_companies``).

Public Site ``on_update`` and ``after_delete`` re-sync every user who was or is on the site's Editors table. Their
wanted pairs are the companies of every Public Site that lists them, while they are a scoped Site Editor
(``editor_scope.is_scoped``). A System Manager or Website Manager never gets one, because a Company User Permission
would narrow their whole ERP. The permission applies to all doctypes. That is how frappe-crm-multi-company reads it
for CRM Leads and Deals, and ERPNext reads it the same way for every Company-linked document.

The marker is the ``psr_site_editor`` Check custom field on User Permission (after_migrate). It survives a manual
edit of the row, and a row without it is never touched.

Known limit: a sync runs when a site is saved or deleted. If an editor gains or loses the Site Editor role later,
their permissions change at the next save of one of their sites."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, cast

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.model.document import Document
from public_site_router import editor_companies
from public_site_router import editor_scope as es

USER_PERMISSION = "User Permission"
MARKER = "psr_site_editor"
USER_PERMISSION_FIELDS: dict[str | tuple[str, ...], list[dict[str, object]]] = {
	"User Permission": [
		{
			"fieldname": "psr_site_editor",
			"fieldtype": "Check",
			"label": "Granted for a Site Editor",
			"read_only": 1,
			"insert_after": "hide_descendants",
			"description": "Granted by Public Site Router for a site's editor; removed when they edit "
			"no site of this company.",
			"module": "Public Site Router",
		}
	],
}


class _Editor(Protocol):
	"""A Public Site Editor row, as ``site_users`` reads it."""

	user: str | None


class _EditorRow(Protocol):
	"""A Public Site Editor row of the ``wanted_pairs`` query."""

	user: str
	parent: str


class _HeldRow(Protocol):
	"""A User Permission row of the ``sync`` query."""

	name: str
	user: str
	for_value: str

	def get(self, key: str, /) -> object: ...


def ensure_custom_fields() -> None:
	"""after_migrate hook: the marker on User Permission (idempotent)."""
	create_custom_fields(USER_PERMISSION_FIELDS, update=True)


def site_users(site: Document) -> set[str]:
	"""Everyone on the site's Editors table now or before this save."""
	before = site.get_doc_before_save()
	rows = [
		*cast("list[_Editor]", site.get("editors") or []),
		*cast("list[_Editor]", (before.get("editors") or []) if before else []),
	]
	return {row.user for row in rows if row.user}


def sync_site(site: Document, method: str | None = None) -> None:
	"""Public Site ``on_update`` / ``after_delete``: re-sync the site's editors, past and present."""
	sync(site_users(site))


def wanted_pairs(users: Iterable[str]) -> set[editor_companies.Pair]:
	users = list(users)
	rows = cast(
		"list[_EditorRow]",
		frappe.get_all(
			"Public Site Editor",
			filters={"user": ["in", users], "parenttype": "Public Site"},
			fields=["user", "parent"],
		),
	)
	companies = dict(
		cast(
			"list[tuple[str, str]]",
			frappe.get_all(
				"Public Site",
				filters={"name": ["in", [row.parent for row in rows] or [""]]},
				fields=["name", "company"],
				as_list=True,
			),
		)
	)
	scoped = {user for user in users if es.is_scoped(frappe.get_roles(user))}
	return {
		(row.user, companies[row.parent]) for row in rows if row.user in scoped and companies.get(row.parent)
	}


def sync(users: Iterable[str]) -> None:
	"""Grant the users' wanted Company User Permissions and remove their marked ones no longer wanted."""
	users = sorted(set(users) - {"Administrator", "Guest"})
	if not users or not frappe.db.has_column(USER_PERMISSION, MARKER):
		return
	held = cast(
		"list[_HeldRow]",
		frappe.get_all(
			USER_PERMISSION,
			filters={"user": ["in", users], "allow": "Company"},
			fields=["name", "user", "for_value", MARKER],
		),
	)
	granted = {(row.user, row.for_value): row.name for row in held if row.get(MARKER)}
	by_hand = [(row.user, row.for_value) for row in held if not row.get(MARKER)]
	grant, revoke = editor_companies.changes(wanted_pairs(users), granted, by_hand)
	for user, company in sorted(grant):
		frappe.get_doc(
			{
				"doctype": USER_PERMISSION,
				"user": user,
				"allow": "Company",
				"for_value": company,
				"apply_to_all_doctypes": 1,
				MARKER: 1,
			}
		).insert(ignore_permissions=True)
	for pair in sorted(revoke):
		frappe.delete_doc(USER_PERMISSION, granted[pair], ignore_permissions=True)
