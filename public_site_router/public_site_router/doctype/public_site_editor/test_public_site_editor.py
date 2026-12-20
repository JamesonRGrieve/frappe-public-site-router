# SPDX-License-Identifier: AGPL-3.0-or-later
"""Site Editors against a real site with Builder installed: a user listed on one Public Site sees and changes only
that site's Builder Pages, Components, patterns, client scripts and snapshots; can't add Jinja or change a data
script; can't reach another site's documents through Builder's own methods; and a Website Manager is unaffected."""

import json
import unittest
from collections.abc import Callable
from typing import TYPE_CHECKING, cast

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import site_editor_companies, site_editors
from public_site_router.tests import schema

if TYPE_CHECKING:
	from frappe.core.doctype.user.user import User
	from frappe.model.document import Document
	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite

	class BuilderPage(Document):
		"""Builder's Builder Page, with the fields these tests set."""

		page_title: str
		route: str | None
		blocks: str
		head_html: str | None
		body_html: str | None
		page_data_script: str | None
		canonical_url: str | None
		client_scripts: list[Document]

	class BuilderComponent(Document):
		"""Builder's Builder Component, with the fields these tests set."""

		component_name: str
		component_data_script: str | None

	class BlockTemplate(Document):
		"""Builder's Block Template (a pattern), with the field these tests set."""

		preview: str


class TestPublicSiteEditorSchema(schema.SchemaCase):
	DOCTYPE = "Public Site Editor"


OWN = "_Test Editor Own Site"
OTHER = "_Test Editor Other Site"
EDITOR = "site-editor@psr.test"
OTHER_EDITOR = "other-editor@psr.test"
MANAGER = "website-manager@psr.test"
BLOCKS = json.dumps([{"blockId": "root", "element": "div", "children": [], "innerHTML": "Hello"}])
HAS_BUILDER = "builder" in frappe.get_installed_apps()
component_data: Callable[..., object] = site_editors.get_component_data


def make_user(email: str, roles: list[str]) -> User:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert()
	user = frappe.get_doc("User", email)
	user.set("roles", [])
	user.add_roles(*roles)
	return user


def make_site(name: str, prefix: str, domain: str, editors: list[str]) -> PublicSite:
	if frappe.db.exists("Public Site", name):
		frappe.delete_doc("Public Site", name, force=True)
	site = frappe.get_doc(
		{
			"doctype": "Public Site",
			"site_name": name,
			"enabled": 1,
			"route_prefix": prefix,
			"home_route": "home",
			"domains": [{"domain": domain}],
			"editors": [{"user": u} for u in editors],
		}
	).insert()
	return cast("PublicSite", site)


def get_page(name: str) -> BuilderPage:
	return cast("BuilderPage", frappe.get_doc("Builder Page", name))


def make_page(route: str, owner: str = "Administrator", **fields: object) -> BuilderPage:
	frappe.set_user(owner)
	page = cast(
		"BuilderPage",
		frappe.get_doc(
			{
				"doctype": "Builder Page",
				"page_title": route or "draft",
				"route": route,
				"blocks": BLOCKS,
				**fields,
			}
		),
	)
	page.insert()
	frappe.set_user("Administrator")
	return page


def make_component(component_id: str, **fields: object) -> BuilderComponent:
	if frappe.db.exists("Builder Component", component_id):
		frappe.delete_doc("Builder Component", component_id, force=True)
	component = frappe.get_doc(
		{
			"doctype": "Builder Component",
			"component_id": component_id,
			"component_name": component_id,
			"block": BLOCKS,
			**fields,
		}
	).insert()
	return cast("BuilderComponent", component)


def make_pattern(name: str) -> Document:
	frappe.db.delete("Block Template", {"name": name})
	return frappe.get_doc(
		{
			"doctype": "Block Template",
			"template_name": name,
			"block": BLOCKS,
			"category": "Structure",
			"preview": "/files/p.png",
		}
	).insert()


def make_script(name: str) -> Document:
	frappe.db.delete("Builder Client Script", {"name": name})
	return frappe.get_doc(
		{
			"doctype": "Builder Client Script",
			"name": name,
			"script": "1",
			"script_type": "JavaScript",
		}
	).insert()


def as_user(user: str) -> None:
	frappe.set_user(user)
	site_editors.clear_scope_cache()


@unittest.skipUnless(HAS_BUILDER, "Builder is not installed")
class TestSiteEditors(FrappeTestCase):
	"""Site Editors against two sites' Builder documents."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site_editors.ensure_role()
		make_user(EDITOR, ["Site Editor"])
		make_user(OTHER_EDITOR, ["Site Editor"])
		make_user(MANAGER, ["Website Manager"])
		make_site(OWN, "own-test", "own.psr.test", [EDITOR])
		make_site(OTHER, "other-test", "other.psr.test", [OTHER_EDITOR])
		frappe.db.delete("Builder Page", {"route": ["like", "%-test%"]})
		self.own: BuilderPage = make_page("own-test/home")
		self.preview: BuilderPage = make_page("own-test-builder/home")
		self.other: BuilderPage = make_page("other-test/home")
		site_editors.clear_scope_cache()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		site_editors.clear_scope_cache()

	# ---- reading ----------------------------------------------------------------------------------------------

	def test_list_shows_only_own_sites_pages(self) -> None:
		as_user(EDITOR)
		routes = set(frappe.get_list("Builder Page", pluck="route"))
		self.assertIn("own-test/home", routes)
		self.assertIn("own-test-builder/home", routes)
		self.assertNotIn("other-test/home", routes)

	def test_other_sites_page_is_unreadable(self) -> None:
		as_user(EDITOR)
		self.assertTrue(frappe.has_permission("Builder Page", "read", self.own.name))
		self.assertFalse(frappe.has_permission("Builder Page", "read", self.other.name))
		with self.assertRaises(frappe.PermissionError):
			get_page(cast("str", self.other.name)).check_permission("read")

	def test_website_manager_sees_every_site(self) -> None:
		as_user(MANAGER)
		routes = set(frappe.get_list("Builder Page", pluck="route"))
		self.assertTrue({"own-test/home", "other-test/home"} <= routes)

	def test_site_editor_role_alone_reaches_nothing(self) -> None:
		make_user("nobody-editor@psr.test", ["Site Editor"])
		as_user("nobody-editor@psr.test")
		self.assertFalse(frappe.has_permission("Builder Page", "read", self.own.name))
		self.assertFalse(
			{"own-test/home", "other-test/home"} & set(frappe.get_list("Builder Page", pluck="route"))
		)

	# ---- writing ----------------------------------------------------------------------------------------------

	def test_editor_saves_own_page(self) -> None:
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.page_title = "New title"
		page.save()
		self.assertEqual(frappe.db.get_value("Builder Page", self.own.name, "page_title"), "New title")

	def test_editor_cannot_save_other_sites_page(self) -> None:
		as_user(EDITOR)
		page = frappe.get_doc({**self.other.as_dict(), "page_title": "Hijacked"})
		with self.assertRaises(frappe.PermissionError):
			page.save()

	def test_editor_cannot_move_own_page_to_another_site(self) -> None:
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.route = "other-test/stolen"
		with self.assertRaises(frappe.PermissionError):
			page.save()

	def test_editor_cannot_pull_another_sites_page_into_own_prefix(self) -> None:
		# the new values pass the per-document check; the stored document must not
		as_user(EDITOR)
		page = frappe.get_doc({**self.other.as_dict(), "route": "own-test/taken"})
		with self.assertRaises(frappe.PermissionError):
			page.save()
		self.assertEqual(frappe.db.get_value("Builder Page", self.other.name, "route"), "other-test/home")

	def test_editor_creates_unrouted_page_only_they_see(self) -> None:
		draft = make_page(cast("str", None), owner=EDITOR)
		as_user(OTHER_EDITOR)
		self.assertFalse(frappe.has_permission("Builder Page", "read", draft.name))
		as_user(EDITOR)
		self.assertTrue(frappe.has_permission("Builder Page", "write", draft.name))
		draft = get_page(cast("str", draft.name))
		draft.route = "own-test/new"
		draft.save()

	def test_editor_cannot_create_page_on_another_site(self) -> None:
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{"doctype": "Builder Page", "page_title": "x", "route": "other-test/x", "blocks": BLOCKS}
			).insert()

	# ---- server-side code ---------------------------------------------------------------------------------------

	def test_editor_cannot_add_jinja(self) -> None:
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.blocks = BLOCKS.replace("Hello", "{{ frappe.db.sql('select name from tabUser') }}")
		with self.assertRaises(frappe.PermissionError):
			page.save()
		page = get_page(cast("str", self.own.name))
		page.head_html = "{% set x = 1 %}"
		with self.assertRaises(frappe.PermissionError):
			page.save()

	def test_existing_jinja_may_stay(self) -> None:
		self.own.db_set("body_html", "<p>{{ title }}</p>")
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.body_html = "<div>{{ title }}</div>"
		page.save()

	def test_editor_cannot_change_page_data_script(self) -> None:
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.page_data_script = "data.users = frappe.get_all('User')"
		with self.assertRaises(frappe.PermissionError):
			page.save()

	def test_website_manager_may_add_jinja_and_scripts(self) -> None:
		as_user(MANAGER)
		page = get_page(cast("str", self.own.name))
		page.body_html = "<p>{{ title }}</p>"
		page.page_data_script = "data.x = 1"
		page.save()

	# ---- components, patterns, scripts, snapshots ----------------------------------------------------------------

	def test_components_by_site(self) -> None:
		make_component("own-test-header")
		make_component("other-test-header")
		as_user(EDITOR)
		names = set(frappe.get_list("Builder Component", pluck="name"))
		self.assertIn("own-test-header", names)
		self.assertNotIn("other-test-header", names)
		self.assertFalse(frappe.has_permission("Builder Component", "write", "other-test-header"))
		component = cast("BuilderComponent", frappe.get_doc("Builder Component", "own-test-header"))
		component.component_data_script = "data.x = frappe.get_all('User')"
		with self.assertRaises(frappe.PermissionError):
			component.save()

	def test_editor_cannot_name_a_component_for_another_site(self) -> None:
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "Builder Component",
					"component_id": "other-test-footer",
					"component_name": "x",
					"block": BLOCKS,
				}
			).insert()

	def test_patterns_by_site(self) -> None:
		make_pattern(f"{OWN} · Hero")
		make_pattern(f"{OTHER} · Hero")
		as_user(EDITOR)
		names = set(frappe.get_list("Block Template", pluck="name"))
		self.assertIn(f"{OWN} · Hero", names)
		self.assertNotIn(f"{OTHER} · Hero", names)

	def test_client_scripts_follow_the_pages_using_them(self) -> None:
		for name, page in (("_test-own-script", self.own), ("_test-other-script", self.other)):
			make_script(name)
			doc = get_page(cast("str", page.name))
			doc.append("client_scripts", {"builder_script": name})
			doc.save()
		as_user(EDITOR)
		self.assertTrue(frappe.has_permission("Builder Client Script", "write", "_test-own-script"))
		self.assertFalse(frappe.has_permission("Builder Client Script", "read", "_test-other-script"))
		names = set(frappe.get_list("Builder Client Script", pluck="name"))
		self.assertIn("_test-own-script", names)
		self.assertNotIn("_test-other-script", names)

	def test_snapshots_follow_their_page(self) -> None:
		own = frappe.get_doc(
			{
				"doctype": "Builder Snapshot",
				"reference_doctype": "Builder Page",
				"reference_name": self.own.name,
				"data": "{}",
			}
		).insert(ignore_permissions=True)
		other = frappe.get_doc(
			{
				"doctype": "Builder Snapshot",
				"reference_doctype": "Builder Page",
				"reference_name": self.other.name,
				"data": "{}",
			}
		).insert(ignore_permissions=True)
		as_user(EDITOR)
		self.assertTrue(frappe.has_permission("Builder Snapshot", "read", own.name))
		self.assertFalse(frappe.has_permission("Builder Snapshot", "read", other.name))
		names = set(frappe.get_list("Builder Snapshot", pluck="name"))
		self.assertIn(own.name, names)
		self.assertNotIn(other.name, names)

	# ---- Builder's whitelisted methods ---------------------------------------------------------------------------

	def test_duplicate_page_checks_the_source(self) -> None:
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			site_editors.duplicate_page(cast("str", self.other.name))
		copy = cast("BuilderPage", site_editors.duplicate_page(cast("str", self.own.name)))
		# Builder gives the copy its default draft route, pages/<hash>
		self.assertTrue(cast("str", copy.route).startswith("pages/"))
		self.assertEqual(copy.owner, EDITOR)

	def test_update_page_folder_checks_every_page(self) -> None:
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			site_editors.update_page_folder(cast("list[str]", [self.own.name, self.other.name]), "Stolen")
		self.assertFalse(frappe.db.get_value("Builder Page", self.other.name, "project_folder"))

	def test_sync_component_checks_the_component(self) -> None:
		make_component("other-test-header")
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			site_editors.sync_component("other-test-header")

	def test_component_data_runs_only_the_stored_script(self) -> None:
		make_component("own-test-header")
		as_user(EDITOR)
		with self.assertRaises(frappe.PermissionError):
			component_data("own-test-header", "{}", "data.x = frappe.get_all('User')")

	def test_refused_methods_raise_for_editors_only(self) -> None:
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		previous = getattr(frappe.local, "request", None)
		frappe.local.request = Request(EnvironBuilder(path="/api/method/builder.ai.api.run").get_environ())
		try:
			as_user(EDITOR)
			with self.assertRaises(frappe.PermissionError):
				site_editors.before_request()
			as_user(MANAGER)
			site_editors.before_request()
		finally:
			# later tests (view tracking's rate limit) read the request; leave it as it was
			frappe.local.request = previous

	# ---- the role ----------------------------------------------------------------------------------------------

	def test_ensure_role_is_idempotent(self) -> None:
		site_editors.ensure_role()
		site_editors.ensure_role()
		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": "Builder Page", "role": "Site Editor"},
			fields=["read", "write", "create", "delete"],
		)
		self.assertEqual(len(rows), 1)
		self.assertEqual(dict(rows[0]), {"read": 1, "write": 1, "create": 1, "delete": 1})

	def test_editor_listed_twice_is_refused(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_site("_Test Editor Twice", "twice-test", "twice.psr.test", [EDITOR, EDITOR])

	# ---- the rest of each gate ------------------------------------------------------------------------------------

	def test_pattern_rights_follow_the_site(self) -> None:
		make_pattern(f"{OWN} · Hero")
		make_pattern(f"{OTHER} · Hero")
		as_user(EDITOR)
		self.assertTrue(frappe.has_permission("Block Template", "write", f"{OWN} · Hero"))
		self.assertFalse(frappe.has_permission("Block Template", "write", f"{OTHER} · Hero"))

	def test_editor_creates_and_saves_own_pattern(self) -> None:
		as_user(EDITOR)
		pattern = cast(
			"BlockTemplate",
			frappe.get_doc(
				{
					"doctype": "Block Template",
					"template_name": f"{OWN} · Footer",
					"block": BLOCKS,
					"category": "Structure",
					"preview": "/files/p.png",
				}
			).insert(),
		)
		pattern.preview = "/files/q.png"
		pattern.save()
		self.assertEqual(frappe.db.get_value("Block Template", pattern.name, "preview"), "/files/q.png")

	def test_editor_creates_and_saves_own_component(self) -> None:
		as_user(EDITOR)
		component = cast(
			"BuilderComponent",
			frappe.get_doc(
				{
					"doctype": "Builder Component",
					"component_id": "own-test-footer",
					"component_name": "x",
					"block": BLOCKS,
				}
			).insert(),
		)
		component.component_name = "Footer"
		component.save()
		saved = frappe.db.get_value("Builder Component", "own-test-footer", "component_name")
		self.assertEqual(saved, "Footer")

	def test_a_website_manager_may_use_any_client_script(self) -> None:
		script = make_script("_test-unused-script")
		as_user(MANAGER)
		self.assertTrue(site_editors.script_permission(script))

	def test_a_website_manager_reads_every_snapshot_and_an_editor_only_page_snapshots(self) -> None:
		make_component("own-test-header")
		snapshot = frappe.get_doc(
			{
				"doctype": "Builder Snapshot",
				"reference_doctype": "Builder Component",
				"reference_name": "own-test-header",
				"data": "{}",
			}
		).insert(ignore_permissions=True)
		as_user(MANAGER)
		self.assertTrue(site_editors.snapshot_permission(snapshot))
		as_user(EDITOR)
		self.assertFalse(site_editors.snapshot_permission(snapshot))

	def test_editor_may_set_a_plain_canonical_url_but_no_template_code(self) -> None:
		as_user(EDITOR)
		page = get_page(cast("str", self.own.name))
		page.canonical_url = "https://own.psr.test/elsewhere"
		page.save()
		page.canonical_url = "https://own.psr.test/{{ frappe.session.user }}"
		with self.assertRaises(frappe.PermissionError):
			page.save()

	def test_before_request_without_a_request_does_nothing(self) -> None:
		previous = getattr(frappe.local, "request", None)
		frappe.local.request = None
		try:
			as_user(EDITOR)
			site_editors.before_request()
		finally:
			frappe.local.request = previous

	def test_builder_methods_run_for_permitted_documents(self) -> None:
		from unittest.mock import patch

		make_component("own-test-header")
		as_user(EDITOR)
		with (
			patch("builder.api.update_page_folder") as update_page_folder,
			patch("builder.api.sync_component") as sync_component,
			patch("builder.api.get_component_data", return_value={"x": 1}) as get_component_data,
		):
			site_editors.update_page_folder(json.dumps([self.own.name]), "Own folder")
			site_editors.sync_component("own-test-header")
			self.assertEqual(component_data("own-test-header", "{}"), {"x": 1})
		update_page_folder.assert_called_once_with([self.own.name], "Own folder")
		sync_component.assert_called_once_with("own-test-header")
		get_component_data.assert_called_once_with("own-test-header", "{}", None)

	def test_a_website_manager_skips_the_checks(self) -> None:
		from unittest.mock import patch

		as_user(MANAGER)
		with (
			patch("builder.api.sync_component") as sync_component,
			patch("builder.api.get_component_data", return_value={}) as get_component_data,
		):
			site_editors.sync_component("other-test-anything")
			component_data("other-test-anything", "{}", "data.x = 1")
		sync_component.assert_called_once_with("other-test-anything")
		get_component_data.assert_called_once_with("other-test-anything", "{}", "data.x = 1")

	def test_reorder_client_scripts_checks_each_rows_page(self) -> None:
		from unittest.mock import patch

		make_script("_test-order-script")
		rows = {}
		for page in (self.own, self.other):
			doc = get_page(cast("str", page.name))
			doc.append("client_scripts", {"builder_script": "_test-order-script"})
			doc.save()
			rows[page.name] = doc.client_scripts[-1].name
		as_user(EDITOR)
		with patch("builder.api.reorder_client_scripts") as reorder:
			site_editors.reorder_client_scripts(json.dumps([rows[self.own.name]]))
			with self.assertRaises(frappe.PermissionError):
				site_editors.reorder_client_scripts([rows[self.other.name]])
			with self.assertRaises(frappe.ValidationError):
				site_editors.reorder_client_scripts(["no-such-row"])
		reorder.assert_called_once_with([rows[self.own.name]])
		as_user(MANAGER)
		with patch("builder.api.reorder_client_scripts") as reorder:
			site_editors.reorder_client_scripts(["no-such-row"])
		reorder.assert_called_once_with(["no-such-row"])

	def test_ensure_role_restores_the_role_and_its_rights(self) -> None:
		from unittest.mock import patch

		frappe.db.delete("Custom DocPerm", {"parent": "Builder Page", "role": "Site Editor"})
		frappe.db.delete("Role", {"name": "Site Editor"})
		with patch.dict(site_editors.ROLE_PERMISSIONS, {"_Test Doctype Never Installed": ("read",)}):
			site_editors.ensure_role()
		self.assertTrue(frappe.db.exists("Role", "Site Editor"))
		self.assertTrue(frappe.db.exists("Custom DocPerm", {"parent": "Builder Page", "role": "Site Editor"}))
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": "_Test Doctype Never Installed"}))


COMPANY_EDITOR = "company-editor@psr.test"
COMPANY_SITE = "_Test Editor Company Site"
COMPANY_SITE_2 = "_Test Editor Company Site 2"


class TestEditorCompanies(FrappeTestCase):
	"""A Site Editor gets a Company User Permission for each of their sites' companies (FDM ruling 2026-12-14: what
	frappe-crm-multi-company scopes CRM Leads and Deals by), and loses it once no site of that company lists them."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		companies = frappe.get_all("Company", pluck="name", order_by="name", limit=1)
		self.company: str = companies[0] if companies else ""
		if not self.company:
			self.skipTest("no Company on this site")
		site_editors.ensure_role()
		site_editor_companies.ensure_custom_fields()
		make_user(COMPANY_EDITOR, ["Site Editor"])
		frappe.db.delete("User Permission", {"user": COMPANY_EDITOR})
		for name in (COMPANY_SITE, COMPANY_SITE_2):
			if frappe.db.exists("Public Site", name):
				frappe.delete_doc("Public Site", name, force=True)

	def make_site(self, name: str, prefix: str, editors: list[str]) -> PublicSite:
		site = make_site(name, prefix, f"{prefix}.psr.test", editors)
		site.company = self.company
		site.save()
		return site

	def granted(self, marked: int = 1) -> list[str]:
		filters = {"user": COMPANY_EDITOR, "allow": "Company", site_editor_companies.MARKER: marked}
		return cast("list[str]", frappe.get_all("User Permission", filters=filters, pluck="for_value"))

	def test_assigning_grants_and_unassigning_removes(self) -> None:
		site = self.make_site(COMPANY_SITE, "company-test", [COMPANY_EDITOR])
		self.assertEqual(self.granted(), [self.company])
		site.set("editors", [])
		site.save()
		self.assertEqual(self.granted(), [])

	def test_a_second_site_of_the_company_keeps_it(self) -> None:
		self.make_site(COMPANY_SITE, "company-test", [COMPANY_EDITOR])
		self.make_site(COMPANY_SITE_2, "company-test-2", [COMPANY_EDITOR])
		frappe.delete_doc("Public Site", COMPANY_SITE)
		self.assertEqual(self.granted(), [self.company])
		frappe.delete_doc("Public Site", COMPANY_SITE_2)
		self.assertEqual(self.granted(), [])

	def test_a_permission_granted_by_hand_is_left_alone(self) -> None:
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": COMPANY_EDITOR,
				"allow": "Company",
				"for_value": self.company,
			}
		).insert()
		site = self.make_site(COMPANY_SITE, "company-test", [COMPANY_EDITOR])
		self.assertEqual(self.granted(), [])
		site.set("editors", [])
		site.save()
		self.assertEqual(self.granted(marked=0), [self.company])

	def test_a_website_manager_is_never_narrowed(self) -> None:
		make_user(COMPANY_EDITOR, ["Site Editor", "Website Manager"])
		self.make_site(COMPANY_SITE, "company-test", [COMPANY_EDITOR])
		self.assertEqual(self.granted(), [])
