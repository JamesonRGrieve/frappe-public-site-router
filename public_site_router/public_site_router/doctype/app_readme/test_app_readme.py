# SPDX-License-Identifier: AGPL-3.0-or-later
"""App Readmes against a real test site: validation, fetching (a good fetch stores the render, a 304 keeps it, any
failure keeps the last good render), the signed Forgejo push webhook (queues only, refuses unsigned), and the page's
Jinja method (a 404 for unknown, disabled or never-fetched apps) and title/description."""

import hashlib
import hmac
import json
from typing import TYPE_CHECKING, Self, cast
from unittest.mock import MagicMock, patch

import requests
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import app_readmes
from public_site_router.tests import schema

if TYPE_CHECKING:
	from collections.abc import Iterator

	from frappe.database.database import FieldValue
	from public_site_router.public_site_router.doctype.app_readme.app_readme import AppReadme


class TestAppReadmeSchema(schema.SchemaCase):
	DOCTYPE = "App Readme"


APP = "test-readme-app"
REPO = "https://git.zephyrex.dev/Zephyrex/frappe-test-readme"
SECRET = "test-webhook-secret"
README = (
	"# Test App\n\nIt does [things](docs/things.md).\n\n![shot](img/shot.png)\n\n<script>alert(1)</script>\n"
)


class FakeResponse:
	def __init__(self, status_code: int = 200, text: str = "", etag: str | None = None) -> None:
		self.status_code = status_code
		self._body = text.encode()
		self.headers: dict[str, str] = {"ETag": etag} if etag else {}

	def iter_content(self, chunk_size: int = 1) -> Iterator[bytes]:
		for start in range(0, len(self._body), chunk_size):
			yield self._body[start : start + chunk_size]

	def __enter__(self) -> Self:
		return self

	def __exit__(self, *args: object) -> bool:
		return False


def make_readme(enabled: int = 1, **fields: object) -> AppReadme:
	frappe.db.delete("App Readme", {"name": APP})
	with patch.object(app_readmes, "queue_refresh"):
		doc = frappe.get_doc(
			{
				"doctype": "App Readme",
				"app": APP,
				"title": "Test App",
				"tagline": "Does things.",
				"repo_url": REPO,
				"enabled": enabled,
				**fields,
			}
		).insert(ignore_permissions=True)
	return cast("AppReadme", doc)


def stored(field: str) -> FieldValue | None:
	return frappe.db.get_value("App Readme", APP, field)


def on_post(body: bytes, headers: dict[str, str]) -> None:
	environ = EnvironBuilder(
		base_url="https://erp.readme.test",
		path="/api/method/public_site_router.app_readmes.forgejo_push",
		method="POST",
		data=body,
		headers=[("Content-Type", "application/json"), *headers.items()],
	).get_environ()
	frappe.local.request = Request(environ)
	frappe.local.request_ip = "127.0.0.1"


def sign(body: bytes, secret: str = SECRET) -> str:
	return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class TestAppReadme(FrappeTestCase):
	def tearDown(self) -> None:
		frappe.local.app_readme = None
		frappe.local.form_dict = frappe._dict()
		if frappe.db.exists("App Readme", APP):
			frappe.delete_doc("App Readme", APP, force=True)
		frappe.conf.pop(app_readmes.SECRET_KEY, None)

	# Validation

	def test_repository_normalised(self) -> None:
		doc = make_readme(repo_url=REPO + ".git")
		self.assertEqual(doc.repo_url, REPO)

	def test_repository_off_the_forge_refused(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_readme(repo_url="https://github.com/JamesonRGrieve/frappe-licensing")

	def test_app_must_be_a_url_segment(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_readme(app="a/b")

	def test_new_readme_queues_a_fetch(self) -> None:
		frappe.db.delete("App Readme", {"name": APP})
		with patch.object(app_readmes, "queue_refresh") as queued:
			frappe.get_doc(
				{"doctype": "App Readme", "app": APP, "title": "Test App", "repo_url": REPO}
			).insert(ignore_permissions=True)
		queued.assert_called_once_with(APP)

	# Fetching

	def test_good_fetch_stores_sanitised_render(self) -> None:
		make_readme()
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')) as get:
			self.assertEqual(app_readmes.refresh(APP), "updated")
		self.assertEqual(get.call_args.args[0], REPO + "/raw/branch/main/README.md")
		self.assertNotIn("If-None-Match", get.call_args.kwargs["headers"])
		html = cast("str", stored("html"))
		self.assertNotIn("<script", html)
		self.assertNotIn("<h1", html)
		self.assertIn(f'href="{REPO}/src/branch/main/docs/things.md"', html)
		self.assertIn(f'src="{REPO}/raw/branch/main/img/shot.png"', html)
		self.assertEqual(stored("etag"), '"e1"')
		self.assertFalse(stored("last_error"))
		self.assertTrue(stored("fetched_at"))

	def test_unchanged_readme_is_a_conditional_request(self) -> None:
		make_readme()
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')):
			app_readmes.refresh(APP)
		before = stored("html")
		with patch.object(requests, "get", return_value=FakeResponse(304)) as get:
			self.assertEqual(app_readmes.refresh(APP), "unchanged")
		self.assertEqual(get.call_args.kwargs["headers"]["If-None-Match"], '"e1"')
		self.assertEqual(stored("html"), before)

	def test_failures_keep_the_last_good_render(self) -> None:
		make_readme()
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')):
			app_readmes.refresh(APP)
		good = stored("html")
		failures = [
			FakeResponse(404),
			FakeResponse(500),
			FakeResponse(302),
			FakeResponse(200, "x" * (app_readmes.MAX_BYTES + 1)),
			requests.Timeout("timed out"),
			requests.ConnectionError("refused"),
		]
		for failure in failures:
			side_effect = failure if isinstance(failure, Exception) else None
			with patch.object(requests, "get", side_effect=side_effect, return_value=failure):
				self.assertEqual(app_readmes.refresh(APP), "failed")
			self.assertEqual(stored("html"), good)
			self.assertTrue(stored("last_error"))

	def test_refresh_all_skips_disabled(self) -> None:
		make_readme(enabled=0)
		with patch.object(requests, "get") as get:
			app_readmes.refresh_all()
		get.assert_not_called()

	def test_refresh_of_an_unknown_readme_fails(self) -> None:
		self.assertEqual(app_readmes.refresh("no-such-readme-app"), "failed")

	def test_refresh_all_commits_each_readme(self) -> None:
		make_readme()
		with (
			patch.object(app_readmes, "refresh") as refresh,
			patch.object(frappe.db, "commit") as commit,
		):
			app_readmes.refresh_all()
		refresh.assert_called_once_with(APP)
		commit.assert_called_once_with()

	def test_refresh_all_rolls_back_and_logs_a_failure(self) -> None:
		make_readme()
		with (
			patch.object(app_readmes, "refresh", side_effect=RuntimeError("broken")),
			patch.object(frappe.db, "rollback") as rollback,
			patch.object(frappe, "log_error") as log_error,
		):
			app_readmes.refresh_all()
		rollback.assert_called_once_with()
		self.assertEqual(log_error.call_args.kwargs["title"], f"App Readme refresh failed: {APP}")

	def test_queue_refresh_enqueues_one_job_per_app(self) -> None:
		with patch.object(frappe, "enqueue") as enqueue:
			app_readmes.queue_refresh(APP)
		self.assertEqual(enqueue.call_args.args, ("public_site_router.app_readmes.refresh",))
		self.assertEqual(enqueue.call_args.kwargs["job_id"], f"app_readme_refresh::{APP}")
		self.assertEqual(enqueue.call_args.kwargs["name"], APP)
		self.assertTrue(enqueue.call_args.kwargs["deduplicate"])

	def test_a_repository_url_off_the_forge_is_not_the_pushed_one(self) -> None:
		self.assertFalse(app_readmes._same_repo("https://github.com/frappe/frappe", REPO))

	# Webhook

	def push(
		self,
		ref: str = "refs/heads/main",
		repo: str = REPO,
		secret: str = SECRET,
		signature: str | None = None,
	) -> tuple[dict[str, list[str]], MagicMock]:
		body = json.dumps({"ref": ref, "repository": {"html_url": repo}}).encode()
		on_post(body, {"X-Forgejo-Signature": signature if signature is not None else sign(body, secret)})
		with patch.object(app_readmes, "queue_refresh") as queued:
			result = app_readmes.forgejo_push()
		return result, queued

	def test_signed_push_to_main_queues_that_app(self) -> None:
		make_readme()
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		result, queued = self.push()
		self.assertEqual(result, {"queued": [APP]})
		queued.assert_called_once_with(APP)

	def test_push_to_another_branch_ignored(self) -> None:
		make_readme()
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		result, queued = self.push(ref="refs/heads/dev")
		self.assertEqual(result, {"queued": []})
		queued.assert_not_called()

	def test_push_for_an_unknown_repository_ignored(self) -> None:
		make_readme()
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		result, queued = self.push(repo="https://git.zephyrex.dev/Zephyrex/other")
		self.assertEqual(result, {"queued": []})
		queued.assert_not_called()

	def test_signed_body_that_is_not_json_ignored(self) -> None:
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		body = b"not json"
		on_post(body, {"X-Forgejo-Signature": sign(body)})
		self.assertEqual(app_readmes.forgejo_push(), {"queued": []})

	def test_bad_signature_refused(self) -> None:
		make_readme()
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		with self.assertRaises(frappe.PermissionError):
			self.push(secret="wrong")

	def test_no_secret_configured_refuses_everything(self) -> None:
		make_readme()
		with self.assertRaises(frappe.PermissionError):
			self.push(signature="")

	def test_webhook_writes_nothing(self) -> None:
		make_readme()
		frappe.conf[app_readmes.SECRET_KEY] = SECRET
		before = frappe.db.get_value("App Readme", APP, ["modified", "last_attempt", "html"], as_dict=True)
		self.push()
		after = frappe.db.get_value("App Readme", APP, ["modified", "last_attempt", "html"], as_dict=True)
		self.assertEqual(before, after)

	# The page

	def render_page(self, app: str) -> str:
		frappe.local.form_dict = frappe._dict(app=app)
		return frappe.render_template("{% set r = app_readme() %}<h1>{{ r.title | e }}</h1>{{ r.html }}", {})

	def test_page_renders_the_cached_readme(self) -> None:
		make_readme()
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')):
			app_readmes.refresh(APP)
		html = self.render_page(APP)
		self.assertIn("<h1>Test App</h1>", html)
		self.assertIn("docs/things.md", html)

	def test_title_and_description_are_the_apps(self) -> None:
		make_readme()
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')):
			app_readmes.refresh(APP)
		self.render_page(APP)
		context: frappe._dict[str, object] = frappe._dict(metatags={"title": "App", "description": "App"})
		app_readmes.update_website_context(context)
		self.assertEqual(context.title, "Test App")
		self.assertEqual(cast("dict[str, str]", context.metatags)["description"], "Does things.")

	def test_unknown_disabled_or_unfetched_app_is_a_404(self) -> None:
		make_readme()
		with self.assertRaises(frappe.PageDoesNotExistError):
			self.render_page(APP)  # never fetched
		with patch.object(requests, "get", return_value=FakeResponse(200, README, '"e1"')):
			app_readmes.refresh(APP)
		frappe.db.set_value("App Readme", APP, "enabled", 0)
		with self.assertRaises(frappe.PageDoesNotExistError):
			self.render_page(APP)
		for name in ("no-such-app", "../x", ""):
			with patch.object(requests, "get") as get:
				with self.assertRaises(frappe.PageDoesNotExistError):
					self.render_page(name)
			get.assert_not_called()

	def test_other_pages_untouched(self) -> None:
		frappe.local.app_readme = None
		context: frappe._dict[str, object] = frappe._dict(title="Home", metatags={"title": "Home"})
		app_readmes.update_website_context(context)
		self.assertEqual(context.title, "Home")
