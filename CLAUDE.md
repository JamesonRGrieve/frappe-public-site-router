# frappe-public-site-router — Agent Operating Guide

AGPL-3.0-or-later Frappe v16 app. One Frappe/ERPNext site serves several separate businesses'
public websites, each isolated to its own host names. No Frappe fork: it uses Frappe's
`website_path_resolver` hook.

## Model

- **Public Site**: `site_name`, `enabled`, `company`, `route_prefix` (one lowercase URL segment,
  unique; by convention the primary domain with its dots as hyphens, e.g. `zephyrex-ca`), analytics
  (`view_tracking`, `visitor_ids`, `ga4_measurement_id`, `matomo_url`, `matomo_site_id`), form protection
  (`turnstile_site_key`, `turnstile_secret_key`; see **Form protection**), `home_route` (under the prefix, default `home`), `webshop_store` (name of a
  frappe-webshop fork `Webshop Store`, optional), `blog_category` (name of a blog-app `Blog Category`,
  optional, one site per category), `standalone_pages` (see **Page chrome**), `not_found_route` and
  `privacy_route` (routes under the prefix; see **Routing** and **Analytics**), `timesheet_approval_route` (see **Client timesheet approval**), `security_headers`, `csp_mode` and `csp_sources` (see **Content Security Policy**), `content_signal`,
  `llms_txt` and `bing_site_auth` (see **SEO**), `domains` (child **Public Site Domain**, host
  names normalised to lowercase, no port; unique across sites).
- **App Host** (named by `host`): `host`, `app_route`, `login_host`, `enabled`, `label`; see **App Hosts**.

## Routing (`router.py`)

On a host that belongs to an enabled Public Site:
- `/` → `<prefix>/<home_route>`
- `/<path>` → `<prefix>/<path>` when a published Web Page / Web Form / Builder Page has that route
  (or when a published Web Page with `dynamic_route` set has a route pattern that matches it, e.g.
  `<prefix>/storyteller/paint/<code>`; Frappe passes the parameters to that page)
- `/<any site prefix>/...` (its own or another's) → `PageDoesNotExistError` (one URL per page; no
  cross-site access)
- `/sitemap.xml`, `/robots.txt`, `/llms.txt` and `/BingSiteAuth.xml` → the site's own
  (`public_site_sitemap.xml` / `_robots.txt` / `_llms.txt` / `_bing.xml` in `www/`, built by
  `site_seo`); see **SEO** below. The sitemap also lists the pages behind dynamic routes that apps report through the
  `public_site_sitemap_routes` hook (a function taking the site, returning `(endpoint, modified)` pairs under its
  prefix)
- a missing page (any `PageDoesNotExistError` above) on a site with `not_found_route` → that published
  Web Page (`<prefix>/<not_found_route>`, in the site's own design), still answered with status 404;
  its own address is a 404 too and it is left out of the sitemap. Without one, Frappe's Not Found page
- technical pages (`404`, `error`, `message`, `website_script.js`, and Builder's colour-token stylesheet
  `builder_assets/tokens.css`, which every Builder Page links) pass through on every site host; account/portal routes (`login`, `me`, `orders`, …), webshop pages (`cart`,
  `all-products`, …) and published Website Item / Item Group pages pass through only on a site
  with a `webshop_store`
- on a site with a `blog_category`: `/` → that category's listing (`blog/<category>`, instead of the
  home route), and `/<slug>` → a published Blog Post of that category routed `<prefix>/<slug>`. A site page with
  the same path wins. **Post routes carry the site prefix** (issue #1; `blog_routes.py` pure, `site_blog.py`
  Frappe): a Blog Post `validate` hook routes a post of a site's category (that site enabled or not) `<prefix>/<slug>`,
  stripping any site's prefix first, so a second save changes nothing and a post moved to another site's category is
  re-prefixed. A post of a category with no site is untouched. A changed `route_prefix` re-routes the site's posts
  through the same function (Public Site `on_update`, with the old prefix stripped): in the save for up to
  `REROUTE_INLINE_LIMIT` (200) posts, else in a background job queued after the save commits. The blog app links posts as `/<route>` in its listing,
  RSS and sitemap, so on the site's hosts `/<own prefix>/<slug>` of one of its posts is served too (the one exception to
  the prefix 404 above), with `/<slug>` as its canonical; no redirect layer. A post still routed at the root (not
  saved since) is still served at `/<route>`.
- anything else (ERPNext's generic about/contact pages, desk, the global sitemap, other global
  pages) → `PageDoesNotExistError`, so a site shows only what it published.

Hosts of a **disabled** Public Site serve nothing (every website route → `PageDoesNotExistError`), so
a domain can be live in DNS before its site launches without exposing the ERP's own website. Static
files and the API are not website routes and are never affected. Hosts with no Public Site at all
(e.g. the ERP's own host) are not rewritten.

`resolve_path` then hands the (possibly rewritten) path to the rest of the resolver chain: every
other app's `website_path_resolver` (Builder's resolves Builder Pages incl. dynamic routes), else
Frappe's own `resolve_path`. **Frappe keeps only the LAST handler's endpoint**, so this app must be
installed after any other app that registers `website_path_resolver`.

The host → site map is cached (`public_site_router_site_map`) and cleared on Public Site save/delete.

## Redirects (`redirects.py` pure, `site_redirects.py` Frappe; issue #2)

A Public Site's **Redirects** table (child **Public Site Redirect**: `source`, `target`, `redirect_http_status`
301/302/307/308, `forward_query_parameters`) answers a site's old URLs on that site's own hosts only. Frappe's Website
Route Redirects match every host. The `before_request` hook answers before Frappe's routing (and its global
redirects), for `GET`/`HEAD` on an enabled site's host. Matching is Frappe's: the source is a plain path or a regular
expression over the whole path without its leading and trailing slashes, and the target substitutes its groups
(`/news/\1`). The first matching row wins. On save each row must be servable: a valid pattern, a redirect status, a
target that is a same-host path or an https URL naming only the source's groups, and no row that sends a path to
itself. On a site in several languages a redirect keeps the visitor's language prefix (see **Languages**).

## Menus (`menus.py` pure, `site_chrome.py` Frappe; issue #3)

Website Settings' top-bar and footer menus are shared by every site. A Public Site's **Top Bar Items** and **Footer
Items** (child **Public Site Menu Item**: `label`, `parent_label`, `url`, `right`, `open_in_new_tab`, as Frappe's Top
Bar Item but with a plain-text parent label) replace them in every page's context on the site's hosts
(`top_bar_items`, `footer_items`, nested with Frappe's `modify_header_footer_items`, built on copies of the cached
site). A site without rows gets empty menus, never the shared ones. Frappe's standard footer renders `footer_items`;
the navbar stays out of site pages, so a site's own header renders `top_bar_items`. On save a child item must name
exactly one top-level item that has no URL (one level of nesting).

## Site Editors' companies (`editor_companies.py` pure, `site_editor_companies.py` Frappe)

FDM ruling, 2026-12-14: CRM scoping lives in frappe-crm-multi-company, which scopes CRM Leads and Deals by the user's
Company User Permissions. Neither app depends on the other. This app's half is to keep those permissions in step with
the Editors tables. Public Site `on_update` and `after_delete` re-sync every user who was or is on the site's Editors.
- A scoped Site Editor (`editor_scope.is_scoped`) gets a Company User Permission (all doctypes) for each company of a
  site that lists them. It is removed once no site of that company lists them.
- A System Manager or Website Manager never gets one: it would narrow their whole ERP.
- Rows granted here carry the `psr_site_editor` Check (a custom field, after_migrate). Only marked rows are removed.
  A pair that already has a permission granted by hand gets no second one, and that row is never touched.
- Limit: a later role change takes effect at the next save of one of the editor's sites.

## SEO (`seo.py` pure, `site_seo.py` Frappe)

- A site's **canonical host** is its first domain that is not a `www.` alias. Every URL the site
  publishes names it, so apex and `www` render identical HTML (Frappe caches pages per endpoint).
- `/sitemap.xml`: the site's published Web Pages, Builder Pages and Web Forms under its prefix (as
  clean URLs; the home page is `/`), its blog category's published posts (and the listing at `/`), and
  its store's published Website Items. Dynamic routes are left out. `lastmod` is the document's
  `modified` day.
- `/robots.txt`: disallows the desk, API and account pages and names the site's sitemap. With
  `content_signal` (validated `search|ai-input|ai-train = yes|no`, contentsignals.org) it adds a
  `Content-Signal:` line to the `User-agent: *` group, after a comment explaining the signals.
- **Security Headers** (`security_headers`, default off): an `after_request` hook gives every response on
  the site's hosts `Strict-Transport-Security: max-age=31536000` (no `includeSubDomains`, no `preload`),
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN` and `Referrer-Policy:
  strict-origin-when-cross-origin` (`seo.SECURITY_HEADERS`), unless the response already sets one. Set at
  the app, not the edge: HAProxy's header rewrites apply to every service behind the frontend.
  The same hook keeps Frappe's script-readable session-info cookies (`system_user`, `full_name`, `user_id`,
  `user_image`, `user_lang`; `router.INFO_COOKIES`) off the site's hosts: dropped for a guest, HttpOnly for a
  signed-in user on a Standalone Pages site. It runs before Frappe flushes its cookie manager.
  Static files (`/files`, `/assets`) are served by the ERP's web server, not Frappe, so their headers are set there.
- **Content Security Policy** (`csp_mode`: off, Report only, Enforce; `csp_sources`; needs Security Headers):
  `csp.policy()` builds the value from the site's own integrations. The base allows `'self'`, `'unsafe-inline'` CSS/JS
  (Builder blocks carry their own), Google Fonts and https images, with `object-src 'none'`, `frame-ancestors 'self'`,
  `base-uri 'self'` and `form-action 'self'`; GA4, Matomo and Turnstile each add only their origins. Extra CSP
  Sources (`<directive> <source> …` per line) are validated on save. Report only sends
  `Content-Security-Policy-Report-Only`; switch to Enforce once every page loads with no violation.
- `/llms.txt` (`llms_txt`, Markdown, llmstxt.org) and `/BingSiteAuth.xml` (`bing_site_auth`, Bing
  Webmaster Tools' ownership code) are served only when set; otherwise they are 404s.
- `update_website_context` hook: appends `<link rel="canonical">` to `head_html`, sets `og:url` and
  `og:site_name`, and moves absolute image URLs Frappe built on the ERP's own host (`get_url()`) onto
  the canonical host. Nothing on technical pages, 404s or hosts outside a Public Site. The page's URL comes from the
  endpoint the router resolved (`flags.public_site_endpoint`), not Frappe's path, which for `/` is the global home page.
- **Builder Pages' canonical**: Builder prints its own canonical link after the hooks run, from the page's
  `canonical_url` rendered as Jinja with the page context (else its prefixed route, a 404 on the site). So the hook puts
  the URL's host and path in the context (`public_site_canonical_host`, `public_site_canonical_path`) and adds no link
  of its own on a Builder Page. Every Builder Page under a site prefix with no `canonical_url` of its own carries
  `https://{{ public_site_canonical_host }}{{ public_site_canonical_path }}`: set on validate, and backfilled after
  migrate (which also replaces 8ac7fe9's `{{ public_site_canonical_url }}`). `canonical_url` is a URL field Frappe checks
  on every save, after the validate hooks, so the template must itself parse as a URL: the old one made every save of a
  site Builder Page fail. Off a site host the hook fills in the request's own host and path. A Builder Page served as a
  site's Not Found page reaches the hooks with that field raw and Builder never renders it there, so the hook blanks an
  unrendered template: a 404 prints no canonical.
- `favicon` (Public Site, square PNG): the same hook sets `context.favicon` (base.html's tab icon) and adds
  an `apple-touch-icon` link, both on the canonical host. Empty keeps the Website Settings favicon.
- All `www/public_site_*` pages are `no_cache` (one endpoint serves every site) and 404 off a site host.
- Per-page titles, descriptions, `meta_image` (Open Graph card) and JSON-LD belong to the page content
  (Web Page fields and its HTML), not this app.

## Page chrome (`site_chrome.py`)

**Builder Pages** render on Builder's own template, which prints its `_head_html` and not Frappe's `head_html`, and
Builder fills it before the `update_website_context` hooks run. So every head addition (canonical, favicon, analytics)
goes through `chrome.add_head_html`, which appends to `head_html` and, on a Builder Page, to `_head_html` too.

Every public site brings its own header, so on a Public Site host the `update_website_context` hook
renders pages (their Not Found page included) on `templates/public_site_base.html`: Frappe's
`base.html` with the `navbar` block emptied. Frappe's standard navbar would otherwise stay in the HTML
(hidden by the site's CSS) and hand crawlers the ERP's own links (`/all-products`, `/cart`, `/login`),
which are 404s on a site host. A page that set its own `base_template_path` keeps it; hosts outside a
Public Site keep Frappe's chrome.

**Standalone Pages** (`standalone_pages`, default off): for sites whose pages bring all their own CSS and
JS. Their Web Pages (`chrome.is_standalone`, pure) render on `templates/standalone_web_page.html`
(Frappe's Web Page template without its `<main>` wrapper and breadcrumbs: the site's content brings its own
landmarks, either its own `<main>` or top-level blocks marked `data-main-content`, whose run `chrome.wrap_main`
wraps in one `<main id="main">`. Page Builder renders each block separately, so a header / sections / footer page
can't have one block wrap the others; the header and footer stay outside), and the base template leaves out Frappe's website stylesheet, `web_include_css/js/icons`
(the ERPNext, webshop and blog bundles, icon sprites), `frappe-web.bundle.js` with `frappe.boot`, and the
standard footer. The head keeps `head_html` (canonical, favicon, analytics) and `frappe.csrf_token` still
lands on the `window.frappe` object base.html creates. Login, webshop, blog and Not Found pages keep
Frappe's assets: their styling comes from those bundles.

**Hero preload** (standalone Page Builder pages): the head starts with `<link rel="preload" as="image">` for the
page's first `<img fetchpriority="high">` that isn't lazy (`chrome.hero_preload`; its `srcset`/`sizes` become
`imagesrcset`/`imagesizes`, so the same candidate is fetched), ahead of the router's scripts
(`chrome.prepend_head_html`). A site's content links its stylesheets and font preloads in the body, before the hero;
without this a phone found the image behind them (3S Hub, Lighthouse mobile LCP 2.8 s, 2026-11-01).

## Analytics (`analytics.py` pure, `site_analytics.py` Frappe)

Per Public Site, any combination of providers, each added to every page of that site by the
`update_website_context` hook:
- **Frappe view tracking** (`view_tracking`, default on): a cookieless beacon (referrer, time zone, UTM
  tags; skipped under Do Not Track / Global Privacy Control) to `site_analytics.log_view`, which records a
  `Web Page View` stamped with `public_site` (a custom field created by the `after_migrate` hook). Frappe's
  own `make_view_log` cannot serve public sites: it accepts only Referers on the ERP's host and records no
  host. The global Website Settings `enable_view_tracking` is not needed.
  - **Visitor IDs** (`visitor_ids`, default off, needs `view_tracking`): the tracker keeps an anonymous
    32-hex ID per browser in `localStorage["psr_vid"]` (created after the DNT/GPC check, so those
    visitors never get one; no cookie) and sends it; `log_view` stores it in `Web Page View.visitor_id`
    only on such a site. A lead form reads the same key so a CRM app (e.g. frappe-crm-heat-tracking)
    can link the visitor's pages to the lead.
- **Google Analytics 4** (`ga4_measurement_id`, validated `G-…`): the Google tag on every page with **Consent Mode v2
  region defaults**, the same as OMG's wp-conversion-tracking WordPress plugin (operator, 2026-11-24): every signal
  denied in the EEA, the UK, Switzerland and Quebec (`CONSENT_REGIONS`, `wait_for_update` 500 ms), granted elsewhere.
  **Ad signals depend on the site** (operator, 2026-12-05: "Depends on the site"): only a site with `runs_ads` (Check,
  default off) grants `ad_storage`, `ad_user_data` and `ad_personalization` outside the regions, and its banner drops
  "No ads" (`CONSENT_TEXT_ADS`); every other site denies them everywhere, so its banner's "No ads" is true.
  `gtag.js` always loads, so a visitor whose consent is denied still sends Google's cookieless pings. A stored answer
  (`localStorage["psr_consent"]`) is applied before the tag configures; Do Not Track / Global Privacy Control count as
  a refusal (every signal denied, no banner). Visitors without an answer see the banner (bottom, `.psr-consent`,
  restylable, linking the site's `privacy_route` when set): Accept grants analytics storage, Decline denies every
  signal. Any element with `data-psr-consent-reset` (e.g. on the privacy page) clears the answer. Values are embedded
  with `analytics.js_string` (JSON with `<` escaped), so no field can close the script. **A site turning GA4 on needs
  a line about Google Analytics on its privacy page.**
- **Conversions** (`conversions.py` pure, `site_conversions.py` Frappe; with GA4 on): the plugin's event names, so one
  set of GA4 key events covers WordPress and Frappe sites.
  - `generate_lead`: counted on the server, never on a click. A CRM Lead `after_insert` (doc_events) with
    `public_site` set, `source` "Website", created by a site's Web Form (`form_dict.web_form`) on a host of that same
    site, sets the `psr_pending` cookie (the hook never raises: a failure is logged as "public_site_router: generate_lead cookie" and the lead is kept) (base64url JSON list of `{e, p}`, 10 min, not HttpOnly, newest 5). The tag's
    script reads and clears it on load, on pageshow/visibility and after every fetch/XHR response, and reports it once
    with `form_id` / `form_name`. Not counted: `waitlist-*` forms (sent server to server) and `@example.com` test leads.
  - `click_to_call` (with `link_url`) and `click_email` (no address) on `tel:` / `mailto:` link clicks.
  - `ga4_debug` (Check) marks every event `debug_mode` for GA4's DebugView; turn it off after testing.
- **Matomo** (`matomo_url` https + `matomo_site_id` numeric): the standard tracker, **cookieless until the
  visitor accepts the banner**. `requireCookieConsent` counts every visit without cookies (and clears `_pk_*` cookies
  set before); a stored `granted` choice, or the banner's Accept on the same page (the `psr-consent` event the banner
  fires), turns them on. Do Not Track / Global Privacy Control visitors aren't tracked at all, as with the Frappe
  view tracker. The banner's text covers both ("analytics cookies"); without GA4 there is no banner and Matomo stays
  cookieless.

Values are validated on save and re-validated before they reach a snippet; strings are embedded with
`json.dumps`. Saving a Public Site clears the website page cache so a change shows at once.

## Form protection (`forms.py` pure, `site_forms.py` Frappe)

- **Cloudflare Turnstile** per Public Site. With `turnstile_site_key` (validated `<digit>x…`), the
  `update_website_context` hook puts Cloudflare's `api.js` in every page's head, so the protection is in the served
  HTML. It also adds a loader that renders one `.cf-turnstile` widget (appearance `interaction-only`) inside each Web
  Form on the page (`form[data-web-form]`), before its submit button.
- **Verification**: `override_whitelisted_methods` replaces `frappe.website.doctype.web_form.web_form.accept`. On a
  host whose Public Site has `turnstile_secret_key` (a Password field), the submission must carry
  `cf-turnstile-response`, and Cloudflare's `siteverify` must answer `success` for one of the site's hosts. Otherwise
  it is refused with a message asking the visitor to retry. Every other host gets Frappe's own `accept` unchanged.
- **No change to a site's form script is needed:** the loader wraps `fetch`. A Web Form `accept` call whose
  `URLSearchParams` body has no `cf-turnstile-response` gets the token of the widget in the submitting form (else the
  page's last widget). After the call, the loader resets the widgets so a second submission gets a fresh token. A site
  with only the site key shows the widget but nothing is enforced. Set the secret too.

## Form answers (`site_form_answers.py`)

A site form keeps each answer as its own row, not one field per question and not one text blob (operator,
2026-12-10: "a dynamic Meta data Meta key setup so each form can store its own data"):

- **Site Form Answer** (child table): `question`, `answer`, `form` (the site form's name, e.g. Tech donation),
  `page` (the path it was sent from). A new form or question needs no new field.
- On a site with Frappe CRM, `after_migrate` adds the Table field **`psr_form_answers`** ("Form answers") to CRM Lead,
  after `wp_form_message`, tagged with this module so uninstall removes it. This app doesn't require crm, so the hook
  does nothing where crm is absent.
- The page's Web Form must list `psr_form_answers` in its fields (`accept` sets only listed fields); the page posts
  the rows as a list of `{question, answer, form, page}` dicts under that key. Rows from a form that doesn't list
  the table are dropped.
- `split_message` turns an older lead's flat "Label: value" message into rows (a line with no label continues the
  answer above it), for a backfill.
- Frappe CRM shows a Table field only where a CRM Fields Layout lists it (the lead's Data tab renders it as a grid;
  the side panel doesn't render tables).

## App Hosts (`app_routing.py` pure, `app_hosts.py` Frappe)

The site's apps on their own host names with one sign-in, e.g. OMG's ERP (desk and login on
`erp.obsessedmediagroup.ca`) serving `crm.` → `/crm`, `hr.` → `/hrms` (Frappe HR's own app; its desk workspace is
not an app route), `lms.`, `insights.`, `builder.`.

- **Model**: `host` (unique, a plain DNS name, normalised like Public Site domains), `app_route` (one lowercase segment,
  not one Frappe serves itself: `api`, `assets`, `files`, `desk`, `login`, … `app_routing.RESERVED_ROUTES`), `login_host`
  (the host holding the sign-in; differs from `host`, is not itself an App Host, and an App Host's host is no other's
  login host), `enabled`, `label`. One host per app route per login host. Neither host nor login host may be a Public
  Site domain (checked on both doctypes). The enabled-host map is cached (`public_site_router_app_host_map`), cleared on
  save/delete.
- **Routing** (`before_request` hook, raising a Werkzeug `HTTPException` carrying a 302, which `frappe.app.application`
  returns as the response): on an enabled App Host, `GET`/`HEAD /` → `/<app_route>` (query kept); a signed-out page
  request (`GET`/`HEAD`, `/<app_route>[/...]`, not XHR, Accept naming HTML) → the login host's `handoff`. Everything
  else (the app's API calls, `/assets`, `/files`, `socket.io`, the accept endpoint, desk links, other methods) passes.
- **Handoff**: the app host sets a host-only, HttpOnly anti-forgery state cookie (`psr_handoff_state`, reused while
  valid) and sends the visitor to `https://<login_host>/api/method/public_site_router.app_hosts.handoff?target=&next=&state=`.
  `handoff` (GET, guest-allowed) answers only on the login host of an enabled App Host named by `target` (else 403). A
  signed-out visitor goes to `/login?redirect-to=<this handoff, relative>`: Frappe keeps `redirect-to` through
  password login (login.js `sanitise_redirect`), the email link and social login (it is the OAuth `state`'s stored
  redirect). A signed-in one gets a token (`secrets.token_urlsafe(32)`, in Redis for 60 s with the sid, user, target,
  next and state) and goes to `https://<target>/api/method/public_site_router.app_hosts.accept?token=`.
- **Accept** (GET, guest-allowed, on the app host): takes the token with `GETDEL` (single use, even on failure), and
  answers 403 unless it exists, names this host, this host is an enabled App Host and the state cookie matches
  (constant-time). It then resumes the session through Frappe's own `LoginManager` with the sid in `form_dict` (as
  `frappe.www.login.login_via_token` does), so Frappe validates it (expiry, session end, IP restriction) and sets its
  own cookies on this host: `sid` (HttpOnly, `max_age` = session expiry) and `system_user`, `full_name`, `user_id`,
  `user_image`, `user_lang`, all host-only, `SameSite=Lax`, `Secure` on https. A session that is gone or another
  user's is a 403. `next` is followed only as a same-host relative path (one leading `/`, no scheme or host, no
  backslash, control character or space); otherwise `/<app_route>`.
- **Why not a parent-domain cookie**: `Domain=.obsessedmediagroup.ca` would send staff session cookies to every name in
  the zone, including the third-party `link.` CNAME (SMTP2GO click tracking) and the client WordPress dev subdomains.
  The session is server-side and valid on any host of the site, so only the cookie is copied, per host, on demand.
- **Logout** deletes the session server-side (`delete_session`), so every host's cookie for it stops working at once:
  the next request on an app host resumes as Guest (Frappe clears that host's cookies) and hands off again, to a login
  host that is signed out too. Nothing else is needed.
- **Desk links**: on a login host or an app host (never elsewhere), the `update_website_context` hook rewrites the
  boot data the desk and website pages render from (`boot.app_data[].app_route`: apps screen and app switcher;
  `boot.apps_data.apps[].route`: website pages' Apps link) to `https://<host>/<route>` for apps with an App Host of that
  login host, on copies. On an app host, every other relative route (the desk, apps without an App Host) becomes a URL
  on the login host: on the app host it would only show a second sign-in. `override_whitelisted_methods` replaces
  `frappe.apps.get_apps` (what Frappe apps' own app menus, e.g. CRM's, call) and `builder.api.get_apps` (Builder's
  menu, Redis-cached across hosts, so rewritten after the cache) with the same rewrite. `extend_bootinfo` /
  `boot_session` can't do it: `apps_data` is set after `extend_bootinfo` runs, and `boot_session` output is cached per
  user, not per host. The desk's apps screen opens absolute routes in a new tab (desktop.js).
- **Deploying**: each app host must reach this Frappe site (DNS, TLS, the proxy, and Frappe's site resolution by host:
  a bench domain or `X-Frappe-Site-Name`).

## App Readmes (`readme.py` pure, `app_readmes.py` Frappe)

An app's page on a public site shows its repository's README, so the page stays current without edits.
- **App Readme** (named by `app`, the page's URL segment): `title`, `tagline` (the page's title and meta description;
  the README's own leading `<h1>` is dropped), `repo_url` (only `https://git.zephyrex.dev/<owner>/<repo>`; the
  README.md on `main` must be readable without signing in), `enabled`, and the cache: `html`, `etag`, `fetched_at`,
  `last_attempt`, `last_error`.
- **Fetch** (`app_readmes.refresh`): https, 10 s timeout, 512 KB cap, no redirects, `If-None-Match` with the stored
  ETag. The render is Frappe's `md_to_html`, then `sanitize_html`, then relative links made absolute (images to
  `raw/branch/main/…`, links to `src/branch/main/…`; `/x` is from the repository root). **Only a good fetch replaces
  the render**: a 304, timeout, 404 (private or moved repository), 5xx or oversized README keeps the last good one
  and records `last_error`. Hourly job `refresh_all`; saving a row with a new repository (or none fetched yet)
  queues one fetch.
- **Webhook** `public_site_router.app_readmes.forgejo_push` (guest POST, 30/min): Forgejo's push event, signed with
  the site_config secret `app_readme_webhook_secret` (`X-Forgejo-Signature`, HMAC-SHA256 of the body). No secret
  configured, or a bad signature, is a 403. A push to `main` of an enabled row's repository queues that row's
  refetch (deduplicated per app); it writes nothing itself. Optional: the hourly job is the fallback.
- **Page**: one Builder Page with a dynamic route (e.g. `<prefix>/frappe-apps/:app`) whose body is an HTML block
  calling the Jinja method, e.g. `{% set r = app_readme() %}<h1>{{ r.title | e }}</h1>{{ r.html }}`. `app_readme()`
  raises `PageDoesNotExistError` (a 404) for an unknown, disabled or never-fetched app, so an unknown name never
  triggers a fetch and a missing README never shows an error page. The `update_website_context` hook then sets the
  page's title and description to the app's. (Production's Builder predates Builder's `builder_page_data` hook,
  hence the Jinja method.)

## Available animals (`animals.py` pure, `site_animals.py` Frappe; FDM 2026-12-15, App Map: livestock and breeders)

A breeder's site lists its animals that are for sale. frappe-farm is a soft dependency, and so are frappe-work-evidence
and Frappe CRM. None of them is imported.
- **Which animals:** a frappe-farm Serial No with `fm_available` set, `status` Active, and the site's `company`. A
  litter is the animal's `batch_no`, the Batch it was born into.
- **When it's a 404:** without farm, off a site host, or on a site with no company, every Jinja method is a 404 and the
  inquiry is refused.
- **Photos:** frappe-work-evidence captures on the Serial No that are marked `we_client_visible`, and only photos
  (`animals.PHOTO_EXTENSIONS`). Without work-evidence, an animal has no photos.
  - They are served by `site_animals.photo` (guest GET, 600 a minute). It serves a file only if it is one of a
    listed animal's photos: a private file is sent, a public one redirected.
- **Clearances** (frappe-farm Animal Genotype):
  - Clearance rows are shown with their grade (else their status) and expiry.
  - Genotype rows are shown with a status.
  - Breeding values and parentage tests are not shown.
- **Pages:** Builder Pages whose HTML block calls the Jinja methods.
  - `available_animals(base)` and `available_litters(base)` are for the listing. `base` is the path of the detail
    pages, e.g. `/animals`.
  - `available_animal()` is for the detail page on a dynamic route, e.g. `<prefix>/animals/:animal`. It returns the
    breed, sex, birth date, dam and sire, `photos` and `clearances`.
- **Inquiry:** `site_animals.inquire` (guest POST, 10 an hour) creates a CRM Lead.
  - Takes `animal`, `full_name`, `email`, `message`, `phone` and `page`.
  - It is checked like the site's Web Forms (Turnstile where the site has a secret).
  - The lead's source is Website, with `public_site` set and the `psr_animal` link. after_migrate adds that link,
    only where both crm and farm are installed.
  - The animal, breed and message become Site Form Answer rows.
  - The lead is inserted ignoring permissions, because the visitor is a guest.

## Client timesheet approval (`site_timesheets.py`; FDM 2026-12-15, App Map: Industry coverage, staffing)

A client approves the hours billed to them on the business's own site. The timesheet is ERPNext's own: submitted, and
naming the client's Customer. ERPNext is a soft dependency.
- **Sending:** `request_approval(timesheet, contact, site)` (desk, needs write on the Timesheet).
  - The contact must be one of the customer's, with an email.
  - The Public Site must be enabled, have `timesheet_approval_route`, and belong to the timesheet's company (or have
    no company).
  - It makes a native Document Share Key (14 days) and emails `https://<canonical host>/<route>?key=<key>`.
  - It marks the timesheet Pending in its `psr_client_*` fields. after_migrate adds those fields to Timesheet, only
    where ERPNext is installed (allow on submit, read-only).
- **Page:** a Builder Page at the route whose body calls the Jinja method `timesheet_for_approval()`. It returns the
  customer, the employee, the period, the total hours, the lines and the answer so far.
  - The page is a 404 for an unknown or expired key, for a timesheet never sent, and off its company's site.
- **Answer:** the page posts to `answer(key, decision, note)` (guest POST, 10 a minute).
  - It accepts Approved, or Rejected with a reason, once only.
  - It records the time and adds a comment on the timesheet.
- **Billing:** a Sales Invoice `validate` hook refuses a timesheet that is Pending or Rejected. A timesheet never sent
  bills as before.

## Tenant portal (`site_tenancies.py`; FDM 2026-12-15, App Map: Industry coverage, landlords)

A signed-in tenant sees their rentals and leases with the site's company on the landlord's own site. frappe-rentals
is a soft dependency, and nothing of it is imported.
- **Page:** a Builder Page whose HTML calls the Jinja method `site_tenancies()`. It returns `signed_in`, `login_url`
  (`/login?redirect-to=<this page>`) and `tenancies`.
  - Without rentals, off a site host, or on a site with no company, it is a 404.
  - A guest gets no agreements and the page shows the sign-in link.
- **Which agreements:** submitted Rental Agreements of the site's company whose customer is one the user's Contact
  links to, newest first. They are read with `get_all`, limited to those customers (App Map rule 12).
- **Fields:** only Rental Agreement's own (`AGREEMENT_FIELDS`). The lease's details (term, current rent, notices)
  belong to the renting app, which adds them through the `public_site_tenancy_details` hook: dotted paths, each
  `fn(agreement) -> dict` of keys to add. psr holds no tenancy fields (FDM 2026-12-15).

## Languages (`languages.py` pure, `site_languages.py` Frappe; issue #4, with frappe-webshop #12)

A Public Site's **Languages** (child **Public Site Language**: `language`, `is_default`, `url_prefix`, `domain`,
`price_list`). Empty: one language, exactly as before. Otherwise exactly one row is the default (no prefix or domain;
the site's pages at their own paths), and every other row has a URL prefix (one segment, not a site's route prefix)
or one of the site's domains. Checked on save (`languages.problems`).
- `router.site_path` (in `resolve_path`): a row's domain serves only that language; elsewhere `/<url_prefix>/<path>`
  is `<path>` in that language (the prefix is taken off before `site_endpoint`), and a site page at its own path is in
  the default language. The router sets `frappe.local.lang` (Frappe's page cache is per language) and Frappe's
  `preferred_language` cookie, so a shared route without a prefix (cart, login, a guest's API calls) keeps the
  visitor's language; such a route never changes it.
- **Translated pages**: a Web Page or Blog Post with `psr_translation_of` (the original) and `psr_language` (custom
  fields, after_migrate; Blog Post only where the blog app is) is served in the original's place in that language;
  its own route is a 404. A page with no translation is the original, with `_()` text (Translation records) in the
  language.
- **hreflang** (FDM 2026-12-14: missing hreflang splits ranking across the versions): a page's versions
  (`site_languages.versions`) are the default language and each language it exists in (`has_version`: a Web Page or
  Blog Post with a published translation; never a Builder Page; any other page, e.g. webshop, whose text is `_()`).
  `site_seo.language_urls`: the canonical is the page's address in the request's language when it has a version
  there, else the default's (an untranslated page under a prefix is never a duplicate); with two or more versions
  the head carries `<link rel="alternate" hreflang>` for each, plus `x-default` (the default's address), Builder Pages
  included. The sitemap lists every version with the same set as `xhtml:link` alternates, each on the host that
  serves it: a language's own domain serves a sitemap (and robots.txt naming it) of that language only. A
  translation's own route is never listed.
- `price_list` answers the webshop fork's `webshop_price_list_resolver` (`router.get_request_price_list`), so the
  store sells in that language's currency.
- **Redirects keep the language**: under a row's URL prefix, a rule matching the whole path (prefix included) wins;
  otherwise the path without the prefix is matched and a same-host target is sent under the prefix (`/fr/old-page` →
  `/fr/new-page`; a target already under it, or an https URL, unchanged). On a language's own domain the path has no
  prefix, so the rule's target stays on that domain (`redirects.language_location`, `site_redirects.language_prefix`).

## Webshop stores

Implements the frappe-webshop fork's `webshop_store_resolver` hook: the request's site's
`webshop_store`. One host list drives both page isolation and store selection.

## Caching

Frappe caches rendered pages by endpoint. Endpoints here are host-specific (`<prefix>/...`), so a
site's cached HTML is never served on another host. Shared routes whose content varies by host
(webshop product/listing pages) are made `no_cache` by the fork in multi-store mode.

## Deploying

A release that adds or changes a hook (`after_request`, `update_website_context`, …) only takes effect once
frappe's cached hook map (`app_hooks`) is rebuilt from the new code. The old workers re-cache it during build and
migrate, so clear the caches after the units restart (the tofu `frappe_app` provider does since 63f83277), then
check the hook's effect on a live response (e.g. the security headers), not just that the commit is installed.

## Testing

`bench --site <site> run-tests --app public_site_router` (real DB). The webshop test class runs
end-to-end through the fork when `webshop` is installed, and is skipped otherwise.

The pure logic (SEO, analytics, chrome, App Hosts) is unit-tested without a bench: `uv run --no-project --with pytest python -I -m pytest`
(`tests/`). Lint: `uvx ruff format --check . && uvx ruff check .`
