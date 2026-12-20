# SPDX-License-Identifier: AGPL-3.0-or-later
"""App Readmes: an app's page shows its repository's README, kept current without anyone editing the page.

Each **App Readme** (named by the page's URL segment) holds the app's title and tagline, its repository on the forge,
and the last good render of the repository's README.md from main: rendered with Frappe's markdown, sanitised, its
relative links made absolute (``readme``). An hourly job re-fetches every enabled one with the stored ETag, so an
unchanged README costs a 304; a Forgejo push webhook to main queues an early refetch of that one app. A failed fetch
(timeout, 404 for a private or moved repository, too large) keeps the last good render and records the error.

The page is one Builder Page with a dynamic route (e.g. ``…/frappe-apps/:app``). Its body is an HTML block that calls
the Jinja method ``app_readme()``, which reads the route's ``app``; an unknown or disabled app, or one never fetched,
is a 404, so a missing README never shows an error page and an unknown name never triggers a fetch."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Protocol, cast

import requests

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime
from frappe.utils.html_utils import sanitize_html
from public_site_router import readme

if TYPE_CHECKING:
	from frappe.database.database import FieldValue

DOCTYPE = "App Readme"
TIMEOUT_S = 10
MAX_BYTES = 512 * 1024
WEBHOOK_PER_MINUTE = 30
SECONDS_PER_MINUTE = 60
# site_config key holding the webhook's shared secret (delivered from OpenBao like the site's other secrets).
SECRET_KEY = "app_readme_webhook_secret"
FIELDS = ["name", "title", "tagline", "repo_url", "html", "fetched_at"]


class _FetchRow(Protocol):
	"""What ``refresh`` reads of an App Readme."""

	repo_url: str
	etag: str | None
	html: str | None


class _RepoRow(Protocol):
	"""What ``forgejo_push`` reads of an App Readme."""

	name: str
	repo_url: str


def render(markdown: str, base: str) -> str:
	"""The README as the page shows it: Frappe's markdown, sanitised, without its leading title, links absolute."""
	html = sanitize_html(frappe.utils.md_to_html(markdown) or "", always_sanitize=True)
	return readme.absolute_links(readme.drop_title(html), base)


def _read_capped(response: requests.Response) -> bytes | None:
	"""The response body, or None when it is larger than MAX_BYTES."""
	body = b""
	for chunk in response.iter_content(chunk_size=64 * 1024):
		body += chunk
		if len(body) > MAX_BYTES:
			return None
	return body


def refresh(name: str) -> str:
	"""Fetch one App Readme's README and store the render; returns "updated", "unchanged" or "failed". Only a good
	fetch replaces the stored render."""
	row = cast(
		"_FetchRow | None", frappe.db.get_value(DOCTYPE, name, ["repo_url", "etag", "html"], as_dict=True)
	)
	if not row:
		return "failed"
	values: dict[str, FieldValue] = {"last_attempt": now_datetime()}
	outcome = "failed"
	try:
		base = readme.repo_base(row.repo_url)
		headers = {"Accept": "text/plain"}
		if row.etag and row.html:
			headers["If-None-Match"] = row.etag
		with requests.get(
			readme.raw_url(base), headers=headers, timeout=TIMEOUT_S, stream=True, allow_redirects=False
		) as response:
			if response.status_code == 304:
				values.update(fetched_at=now_datetime(), last_error="")
				outcome = "unchanged"
			elif response.status_code == 200:
				body = _read_capped(response)
				if body is None:
					values["last_error"] = _("README is larger than {0} bytes").format(MAX_BYTES)
				else:
					values.update(
						html=render(body.decode("utf-8", errors="replace"), base),
						etag=response.headers.get("ETag") or "",
						fetched_at=now_datetime(),
						last_error="",
					)
					outcome = "updated"
			else:
				values["last_error"] = _("HTTP {0} from {1}").format(
					response.status_code, readme.raw_url(base)
				)
	except (ValueError, requests.RequestException) as error:
		values["last_error"] = str(error)[:500]
	frappe.db.set_value(DOCTYPE, name, values, update_modified=False)
	return outcome


def refresh_all() -> None:
	"""Hourly: refresh every enabled App Readme (an unchanged README is a 304)."""
	for name in frappe.get_all(DOCTYPE, filters={"enabled": 1}, pluck="name"):
		try:
			refresh(name)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"App Readme refresh failed: {name}")


def queue_refresh(name: str) -> None:
	"""Refetch one App Readme in the background (at most one queued job per app)."""
	frappe.enqueue(
		"public_site_router.app_readmes.refresh",
		queue="short",
		job_id=f"app_readme_refresh::{name}",
		deduplicate=True,
		enqueue_after_commit=True,
		name=name,
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=WEBHOOK_PER_MINUTE, seconds=SECONDS_PER_MINUTE)
def forgejo_push() -> dict[str, list[str]]:
	"""Forgejo's push webhook: a signed push to main of a repository with an enabled App Readme queues its refetch.
	Writes nothing itself; anything unsigned is refused, anything else is ignored."""
	body = frappe.request.get_data() or b""
	signature = frappe.request.headers.get("X-Forgejo-Signature") or frappe.request.headers.get(
		"X-Gitea-Signature"
	)
	if not readme.signature_valid(frappe.conf.get(SECRET_KEY) or "", body, signature):
		raise frappe.PermissionError(_("Invalid signature"))
	try:
		payload = json.loads(body)
	except ValueError:
		return {"queued": []}
	base = readme.pushed_repo(payload)
	if not base:
		return {"queued": []}
	rows = cast(
		"list[_RepoRow]", frappe.get_all(DOCTYPE, filters={"enabled": 1}, fields=["name", "repo_url"])
	)
	names = [row.name for row in rows if _same_repo(row.repo_url, base)]
	for name in names:
		queue_refresh(name)
	return {"queued": names}


def _same_repo(url: str, base: str) -> bool:
	try:
		return readme.repo_base(url).lower() == base.lower()
	except ValueError:
		return False


def app_readme() -> frappe._dict[str, FieldValue | None]:
	"""Jinja method for the app page's body: the App Readme named by the route's ``app`` (title, tagline, repo_url,
	html). Raises PageDoesNotExistError (a 404) for an unknown, disabled or never-fetched app."""
	name = (frappe.form_dict.get("app") or "").strip()
	if not readme.valid_app(name):
		raise frappe.PageDoesNotExistError
	row = frappe.db.get_value(DOCTYPE, {"name": name, "enabled": 1}, FIELDS, as_dict=True)
	if not row or not row.html:
		raise frappe.PageDoesNotExistError
	frappe.local.app_readme = row
	return row


def update_website_context(context: frappe._dict[str, object]) -> None:
	"""The app page's title and description are the app's own (Builder's page title is the same for every app)."""
	row = getattr(frappe.local, "app_readme", None)
	if not row:
		return
	description = row.tagline or row.title
	context.title = row.title
	metatags = cast("dict[str, object]", context.get("metatags") or {})
	metatags.update(title=row.title, description=description)
	context.metatags = metatags
	context.meta_description = description
