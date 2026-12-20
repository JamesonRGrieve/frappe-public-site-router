# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turnstile on a protected Public Site's Web Form submissions, and standalone pages' chrome, against a real test
site. Cloudflare's siteverify endpoint is replaced by a stub; nothing leaves the test."""

from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import requests

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import forms, site_chrome, site_forms
from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site, on_host
from public_site_router.router import clear_site_map

if TYPE_CHECKING:
	from public_site_router.public_site_router.doctype.public_site.public_site import PublicSite

ZX = "_Test Zephyrex Site"
SITE_KEY = "0x4AAAAAAAAAAAAAAAAAAAAA"
TOKEN = "turnstile-token"


class Answer:
	"""What requests.post returns: Cloudflare's JSON answer, or a body that isn't JSON."""

	def __init__(self, result: object) -> None:
		self.result = result

	def json(self) -> object:
		if isinstance(self.result, Exception):
			raise self.result
		return self.result


class TestTurnstile(FrappeTestCase):
	"""Cloudflare Turnstile checks on a protected site's form submissions."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.site: PublicSite = make_site(ZX, "zx", ["zephyrex.test"])
		frappe.local.request_ip = "203.0.113.5"
		clear_site_map()

	def tearDown(self) -> None:
		on_host(None)
		frappe.local.request_ip = None
		frappe.db.rollback()
		clear_site_map()

	def protect(self) -> PublicSite:
		self.site.turnstile_site_key = SITE_KEY
		self.site.turnstile_secret_key = "test-secret"
		self.site.save()
		return cast("PublicSite", frappe.get_doc("Public Site", ZX))

	def check(self, answer: Answer, form: dict[str, str] | None = None) -> MagicMock:
		form = {forms.RESPONSE_FIELD: TOKEN} if form is None else form
		with patch.object(site_forms.requests, "post", return_value=answer) as post:
			site_forms.check_submission(self.protect(), form)
		return post

	def test_a_site_without_a_site_key_has_no_secret(self) -> None:
		self.assertEqual(site_forms._secret(self.site), "")

	def test_an_unprotected_site_accepts_without_a_token(self) -> None:
		with patch.object(site_forms.requests, "post") as post:
			site_forms.check_submission(self.site, {})
		post.assert_not_called()

	def test_a_submission_without_a_token_is_refused(self) -> None:
		with self.assertRaises(frappe.PermissionError):
			self.check(Answer({"success": True}), form={})

	def test_a_verified_token_for_the_sites_host_is_accepted(self) -> None:
		post = self.check(Answer({"success": True, "hostname": "zephyrex.test"}))
		sent = post.call_args.kwargs["data"]
		self.assertEqual(sent, {"secret": "test-secret", "response": TOKEN, "remoteip": "203.0.113.5"})
		self.assertEqual(post.call_args.args, (forms.VERIFY_URL,))

	def test_a_token_solved_on_another_host_is_refused(self) -> None:
		with self.assertRaises(frappe.PermissionError):
			self.check(Answer({"success": True, "hostname": "elsewhere.test"}))

	def test_cloudflare_unreachable_is_refused(self) -> None:
		site = self.protect()
		with patch.object(site_forms.requests, "post", side_effect=requests.ConnectionError("down")):
			with self.assertRaises(frappe.ValidationError):
				site_forms.check_submission(site, {forms.RESPONSE_FIELD: TOKEN})

	def test_an_answer_that_is_not_json_is_refused(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			self.check(Answer(ValueError("not json")))

	def test_accept_checks_submissions_on_a_site_host(self) -> None:
		on_host("zephyrex.test")
		with (
			patch.object(site_forms, "check_submission") as check,
			patch.object(site_forms, "frappe_accept", return_value="saved") as accept,
		):
			self.assertEqual(site_forms.accept("contact", "{}", cmd="accept"), "saved")
		self.assertEqual(check.call_args.args[0].name, ZX)
		accept.assert_called_once_with("contact", "{}")

	def test_accept_off_a_site_host_is_frappes_own(self) -> None:
		on_host("erp.example.test")
		with (
			patch.object(site_forms, "check_submission") as check,
			patch.object(site_forms, "frappe_accept", return_value="saved"),
		):
			self.assertEqual(site_forms.accept("contact", "{}"), "saved")
		check.assert_not_called()


class StandaloneContext(frappe._dict[str, object]):
	"""The page context fields the standalone-page hook reads and sets."""

	standalone_page: bool
	template: str
	head_html: str
	page_builder_html: str
	web_include_css: list[str]
	web_include_js: list[str]
	web_include_icons: list[str]


class TestStandalonePages(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site = make_site(ZX, "zx", ["zephyrex.test"])
		site.standalone_pages = 1
		site.save()
		clear_site_map()
		on_host("zephyrex.test")

	def tearDown(self) -> None:
		on_host(None)
		frappe.db.rollback()
		clear_site_map()

	def context(self, **values: object) -> StandaloneContext:
		base: dict[str, object] = {
			"base_template_path": site_chrome.FRAPPE_BASE,
			"doctype": "Web Page",
			"head_html": "",
		}
		context = cast("StandaloneContext", frappe._dict(base | values))
		site_chrome.update_website_context(context)
		return context

	def test_a_web_page_drops_frappes_assets(self) -> None:
		context = self.context(web_include_css=["website.bundle.css"], web_include_js=["website.bundle.js"])
		self.assertTrue(context.standalone_page)
		self.assertEqual(context.template, site_chrome.STANDALONE_WEB_PAGE)
		self.assertEqual(context.web_include_css, [])
		self.assertEqual(context.web_include_js, [])
		self.assertEqual(context.web_include_icons, [])

	def test_page_builder_content_gets_its_main_and_hero_preload(self) -> None:
		html = '<div data-main-content><img src="/files/hero.webp" fetchpriority="high"></div>'
		context = self.context(page_builder_html=html)
		self.assertEqual(context.page_builder_html, f'<main id="main">{html}</main>')
		self.assertTrue(
			context.head_html.startswith('<link rel="preload" as="image" href="/files/hero.webp"')
		)
