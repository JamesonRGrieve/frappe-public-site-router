# SPDX-License-Identifier: AGPL-3.0-or-later
"""Site Editors' scope (editor_scope): what pages, components and patterns a scoped editor may touch."""

import pytest

from public_site_router import editor_scope as es

EDITOR = "editor@example.test"
SCOPE = es.EditorScope((es.SiteRef("Example Shop", "editor-example-test"),))
TWO_SITES = es.EditorScope(
	(es.SiteRef("Stifle", "stifle-ca"), es.SiteRef("Stifle Apiary", "apiary-stifle-ca")),
)


@pytest.mark.parametrize(
	("roles", "scoped"),
	[
		({"Site Editor"}, True),
		({"Site Editor", "Sales Manager"}, True),
		({"Site Editor", "Website Manager"}, False),
		({"Site Editor", "System Manager"}, False),
		({"Website Manager"}, False),
		(set[str](), False),
	],
)
def test_only_a_site_editor_without_a_manager_role_is_scoped(roles: set[str], scoped: bool) -> None:
	assert es.is_scoped(roles) is scoped


@pytest.mark.parametrize(
	("route", "allowed"),
	[
		("editor-example-test/home", True),
		("editor-example-test", True),
		("editor-example-test-builder/home", True),
		("/editor-example-test/shop/cups/", True),
		("zephyrex-ca/home", False),
		# a prefix that merely starts the same way is another site
		("editor-example-test2/home", False),
		("editor-example-testx", False),
		("editor-example-test-builderx/home", False),
		("", False),
		(None, False),
	],
)
def test_route_allowed_only_under_own_and_preview_prefixes(route: str | None, allowed: bool) -> None:
	assert SCOPE.route_allowed(route) is allowed


def test_an_unrouted_page_is_allowed_only_to_its_creator() -> None:
	assert SCOPE.page_allowed(None, EDITOR, EDITOR)
	assert SCOPE.page_allowed("", EDITOR, EDITOR)
	assert not SCOPE.page_allowed(None, "other@example.test", EDITOR)


def test_a_routed_page_follows_its_route_whoever_made_it() -> None:
	# a page the editor created and moved to another site's route is no longer theirs to edit
	assert not SCOPE.page_allowed("zephyrex-ca/about", EDITOR, EDITOR)
	assert SCOPE.page_allowed("editor-example-test/about", "other@example.test", EDITOR)


def test_editors_of_several_sites_reach_each() -> None:
	assert TWO_SITES.route_allowed("stifle-ca/home")
	assert TWO_SITES.route_allowed("apiary-stifle-ca-builder/home")
	assert not TWO_SITES.route_allowed("manufacturing-stifle-ca/home")


def test_an_editor_with_no_sites_reaches_nothing() -> None:
	empty = es.EditorScope(())
	assert not empty.route_allowed("zephyrex-ca/home")
	assert not empty.component_allowed("zephyrex-ca-header", "x", EDITOR)


def test_components_by_prefix_or_owner() -> None:
	assert SCOPE.component_allowed("editor-example-test-header", "Administrator", EDITOR)
	assert SCOPE.component_allowed("a1b2c3", EDITOR, EDITOR)
	assert not SCOPE.component_allowed("zephyrex-ca-header", "Administrator", EDITOR)
	assert not SCOPE.component_allowed("editor-example-testx-header", "Administrator", EDITOR)


def test_patterns_by_site_name_or_owner() -> None:
	assert SCOPE.pattern_allowed("Example Shop · Hero", "Administrator", EDITOR)
	assert SCOPE.pattern_allowed("My section", EDITOR, EDITOR)
	assert not SCOPE.pattern_allowed("Zephyrex · Hero", "Administrator", EDITOR)
	assert not SCOPE.pattern_allowed("Example Shop Hero", "Administrator", EDITOR)


@pytest.mark.parametrize(
	("before", "after", "added"),
	[
		("<p>Hi</p>", "<p>Hi there</p>", []),
		("<p>Hi</p>", "<p>{{ frappe.db.sql('select 1') }}</p>", ["{{ frappe.db.sql('select 1') }}"]),
		("", "{% for x in y %}{% endfor %}", ["{% endfor %}", "{% for x in y %}"]),
		(None, "{# note #}", ["{# note #}"]),
		# an expression already on the page may stay or move
		("<p>{{ title }}</p>", "<h1>{{ title }}</h1>", []),
		# a second copy of an existing one is new
		("{{ title }}", "{{ title }}{{ title }}", ["{{ title }}"]),
		# spanning lines
		("", "{{\n frappe.get_all('User')\n}}", ["{{\n frappe.get_all('User')\n}}"]),
		("<p>{ not a template }</p>", "<p>{ not a template } {single}</p>", []),
	],
)
def test_new_template_expressions(before: str | None, after: str | None, added: list[str]) -> None:
	assert es.new_template_expressions(before, after) == sorted(added)


def test_page_condition_matches_own_prefixes_and_own_unrouted_pages() -> None:
	sql = es.page_condition(SCOPE, EDITOR, table="p")
	assert "p.route = 'editor-example-test'" in sql
	assert "p.route like 'editor-example-test/%'" in sql
	assert "p.route like 'editor-example-test-builder/%'" in sql
	assert "p.owner = 'editor@example.test'" in sql
	assert "zephyrex" not in sql


def test_like_patterns_escape_wildcards_and_quotes() -> None:
	scope = es.EditorScope((es.SiteRef("O'Brien_%", "a_b"),))
	# like_escape's backslashes are doubled again inside the SQL string literal
	assert "like 'a\\\\_b/%'" in es.page_condition(scope, "x")
	assert "like 'O''Brien\\\\_\\\\% · %'" in es.name_condition(["O'Brien_% · "], "x", "t")
	assert "t.owner = 'o''x'" in es.name_condition([], "o'x", "t")


def test_an_editor_with_no_sites_lists_only_their_own_drafts() -> None:
	sql = es.page_condition(es.EditorScope(()), EDITOR, table="p")
	assert sql == (
		"(((coalesce(p.route, '') = '' or (p.route like 'pages/%' and p.route not like 'pages/%/%'))"
		" and p.owner = 'editor@example.test'))"
	)


@pytest.mark.parametrize(
	("route", "draft"),
	[
		(None, True),
		("", True),
		("pages/page-1a2b", True),
		("pages/", False),
		("pages/a/b", False),
		("pagesx/a", False),
	],
)
def test_draft_routes(route: str | None, draft: bool) -> None:
	assert es.is_draft_route(route) is draft


def test_builders_default_route_is_a_draft_only_for_its_creator() -> None:
	# Builder routes a new or duplicated page to pages/<hash>
	assert SCOPE.page_allowed("pages/page-1a2b", EDITOR, EDITOR)
	assert not SCOPE.page_allowed("pages/page-1a2b", "other@example.test", EDITOR)
	assert not SCOPE.page_allowed("pages/a/b", EDITOR, EDITOR)


@pytest.mark.parametrize(
	("path", "cmd", "method"),
	[
		("/api/method/builder.ai.api.run", None, "builder.ai.api.run"),
		("/api/v2/method/builder.ai.api.run", None, "builder.ai.api.run"),
		("/api/v1/method/builder.api.delete_folder/", None, "builder.api.delete_folder"),
		("/", "builder.ai.api.run", "builder.ai.api.run"),
		("/api/resource/Builder Page", None, None),
		("/editor-example-test/home", None, None),
	],
)
def test_requested_method_by_any_route(path: str, cmd: str | None, method: str | None) -> None:
	assert es.requested_method(path, cmd) == method


@pytest.mark.parametrize(
	("method", "refused"),
	[
		("builder.ai.api.run", True),
		("builder.ai.agent.anything", True),
		("builder.api.delete_folder", True),
		("builder.builder.doctype.builder_settings.builder_settings.replace_component", True),
		("builder.builder.doctype.builder_page.builder_page.get_block_data", True),
		("builder.api.duplicate_page", False),
		("builder.aix.api.run", False),
		("frappe.client.save", False),
		(None, False),
	],
)
def test_refused_methods(method: str | None, refused: bool) -> None:
	assert es.refused_method(method) is refused


def test_new_names_may_not_follow_another_sites_naming() -> None:
	everyone = (*SCOPE.sites, es.SiteRef("Zephyrex", "zephyrex-ca"))
	assert es.names_of_other_sites("zephyrex-ca-header", SCOPE, everyone)
	assert es.names_of_other_sites("Zephyrex · Hero", SCOPE, everyone)
	assert not es.names_of_other_sites("editor-example-test-header", SCOPE, everyone)
	assert not es.names_of_other_sites("a1b2c3", SCOPE, everyone)
