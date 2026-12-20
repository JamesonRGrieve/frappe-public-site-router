# SPDX-License-Identifier: AGPL-3.0-or-later
from . import __version__ as _version

app_name = "public_site_router"
app_title = "Public Site Router"
app_publisher = "Zephyrex Technologies Limited"
app_description = "Isolate several businesses' public websites and webshop stores on one Frappe site, by host"
app_email = "info@zephyrex.ca"
app_license = "AGPL-3.0-or-later"
app_version: str = _version

# bench reads the assignment as text and needs `required_apps = [`, so the type is declared on its own line.
required_apps: list[str]
required_apps = ["frappe"]

# Doctype saves in developer mode regenerate each controller's TYPE_CHECKING field block.
export_python_type_annotations = True

# Maps each request path to its host's site before the rest of the chain (Frappe's own
# resolver and any other app's, e.g. Builder) resolves it. Frappe keeps only the LAST
# handler's endpoint, so this app must be installed after any other app that registers
# website_path_resolver; router.resolve_path then calls those handlers itself.
website_path_resolver = "public_site_router.router.resolve_path"

# Rewrites a redirect to a site's prefixed route into its clean URL on that site's hosts, gives a page the
# router refused its real 404 status (Frappe renders a resolver's refusal as a 200 Not Found), and adds the
# security headers on sites that ask for them.
after_request: list[str] = [
	"public_site_router.router.clean_redirect",
	"public_site_router.router.not_found_status",
	"public_site_router.router.security_headers",
]

# Canonical link, og:url and og:site_name naming the request's site's canonical host, the site's
# analytics providers (Frappe view tracking, GA4, Matomo), and the base template without Frappe's navbar.
update_website_context: list[str] = [
	"public_site_router.site_seo.update_website_context",
	"public_site_router.site_analytics.update_website_context",
	"public_site_router.site_forms.update_website_context",
	"public_site_router.site_chrome.update_website_context",
	# On a login or app host: the desk's apps screen / app switcher link each app with an App Host on its host.
	"public_site_router.app_hosts.update_website_context",
	# An App Readme page: the app's own title and description (app_readmes).
	"public_site_router.app_readmes.update_website_context",
]

# The apps screen's "Web Pages" tile: website editors (Website Manager, not System Manager) cannot open Frappe's
# Framework app, so this is the app they land in and pick as their default.
add_to_apps_screen: list[dict[str, str]] = [
	{
		"name": "public_site_router",
		"logo": "/assets/public_site_router/images/web-pages.svg",
		"title": "Web Pages",
		"route": "/desk/web-page",
		"has_permission": "public_site_router.web_pages_app.can_open_web_pages",
	}
]

# App Hosts: on an app's own host, / opens the app and a signed-out visitor is handed off to the login host. Site
# Editors: Builder's AI agent and its every-site methods are refused. Site redirects: a Public Site's Redirects on its
# own hosts.
before_request: list[str] = [
	"public_site_router.app_hosts.before_request",
	"public_site_router.site_editors.before_request",
	"public_site_router.site_redirects.before_request",
]

# Frappe apps' own app menus (e.g. CRM's) read frappe.apps.get_apps; on a login or app host it links each app with
# an App Host on its host.
override_whitelisted_methods: dict[str, str] = {
	"frappe.apps.get_apps": "public_site_router.app_hosts.get_apps",
	# Web Form submissions: Turnstile verified on a protected Public Site's hosts, then Frappe's own accept.
	"frappe.website.doctype.web_form.web_form.accept": "public_site_router.site_forms.accept",
	# Builder's own app menu (only called where Builder is installed).
	"builder.api.get_apps": "public_site_router.app_hosts.get_builder_apps",
	# Site Editors: Builder methods that write past the per-document checks, checked first (site_editors).
	"builder.api.duplicate_page": "public_site_router.site_editors.duplicate_page",
	"builder.api.update_page_folder": "public_site_router.site_editors.update_page_folder",
	"builder.api.reorder_client_scripts": "public_site_router.site_editors.reorder_client_scripts",
	"builder.api.sync_component": "public_site_router.site_editors.sync_component",
	"builder.api.get_component_data": "public_site_router.site_editors.get_component_data",
}

# Site Editors (Public Site → Editors, role Site Editor): Builder documents of their own sites only.
has_permission: dict[str, str] = {
	"Builder Page": "public_site_router.site_editors.page_permission",
	"Builder Component": "public_site_router.site_editors.component_permission",
	"Block Template": "public_site_router.site_editors.pattern_permission",
	"Builder Client Script": "public_site_router.site_editors.script_permission",
	"Builder Snapshot": "public_site_router.site_editors.snapshot_permission",
}
permission_query_conditions: dict[str, str] = {
	"Builder Page": "public_site_router.site_editors.page_conditions",
	"Builder Component": "public_site_router.site_editors.component_conditions",
	"Block Template": "public_site_router.site_editors.pattern_conditions",
	"Builder Client Script": "public_site_router.site_editors.script_conditions",
	"Builder Snapshot": "public_site_router.site_editors.snapshot_conditions",
}

# Web Page View's public_site field (views stamped with their site), and the canonical-URL template on site Builder
# Pages saved before it existed.
after_migrate: list[str] = [
	"public_site_router.site_analytics.ensure_custom_fields",
	"public_site_router.site_seo.backfill_builder_canonicals",
	"public_site_router.site_editors.ensure_role",
	"public_site_router.site_form_answers.ensure_custom_fields",
	"public_site_router.public_site_router.doctype.public_site.public_site.backfill_primary_domains",
	# A translated Web Page / Blog Post names its original and language (site_languages).
	"public_site_router.site_languages.ensure_custom_fields",
	# The marker on the Company User Permissions granted to Site Editors (site_editor_companies).
	"public_site_router.site_editor_companies.ensure_custom_fields",
	# CRM Lead's Animal link, for a breeder site's inquiries (site_animals; only with crm and farm).
	"public_site_router.site_animals.ensure_custom_fields",
	# Timesheet's client-approval fields (site_timesheets; only with ERPNext).
	"public_site_router.site_timesheets.ensure_custom_fields",
]

# A site's Builder Pages name their clean URL as canonical (Builder prints its own canonical link from canonical_url).
# Site Editors' saves are checked against the stored document too (site_editors).
doc_events: dict[str, dict[str, str | list[str]]] = {
	"Builder Page": {
		"validate": [
			"public_site_router.site_seo.set_builder_canonical",
			"public_site_router.site_editors.validate_page",
		]
	},
	"Builder Component": {"validate": "public_site_router.site_editors.validate_component"},
	"Block Template": {"validate": "public_site_router.site_editors.validate_pattern"},
	# A website lead (a site's Web Form → CRM Lead) keeps the session's UTM tags (site_forms), and is handed to the
	# browser for GA4's generate_lead (site_conversions).
	"CRM Lead": {
		"before_insert": "public_site_router.site_forms.lead_before_insert",
		"after_insert": "public_site_router.site_conversions.lead_after_insert",
	},
	# A timesheet waiting for its client's approval, or rejected, isn't billed (site_timesheets).
	"Sales Invoice": {"validate": "public_site_router.site_timesheets.refuse_unapproved"},
	# A post of a site's Blog Category is routed under that site's prefix (site_blog).
	"Blog Post": {"validate": "public_site_router.site_blog.prefix_post_route"},
}

# Answers the frappe-webshop fork's multi-store hook: which Webshop Store serves this request.
webshop_store_resolver = "public_site_router.router.get_request_store"
# And at which path a store page routed under the site's prefix is linked on its host.
webshop_route_resolver = "public_site_router.router.get_request_public_route"
# And from which price list it sells in the request's language (site_languages; the fork's #12).
webshop_price_list_resolver = "public_site_router.router.get_request_price_list"

# App Readmes: an app page's body is its repository's README, re-fetched hourly (a 304 when unchanged) and read by
# the page through a Jinja method (app_readmes).
scheduler_events: dict[str, list[str]] = {"hourly": ["public_site_router.app_readmes.refresh_all"]}
# Available animals and litters (frappe-farm, soft): the listing's and detail page's Jinja methods (site_animals).
jinja: dict[str, list[str]] = {
	"methods": [
		"public_site_router.app_readmes.app_readme",
		"public_site_router.site_animals.available_animals",
		"public_site_router.site_animals.available_litters",
		"public_site_router.site_animals.available_animal",
		# The client's timesheet approval page (site_timesheets).
		"public_site_router.site_timesheets.timesheet_for_approval",
		# The tenant portal page (site_tenancies; only with frappe-rentals).
		"public_site_router.site_tenancies.site_tenancies",
	]
}
