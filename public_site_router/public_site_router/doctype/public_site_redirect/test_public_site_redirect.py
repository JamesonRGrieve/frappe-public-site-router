# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Public Site's own redirects (issue #2) against a real test site: answered on that site's hosts only, before
Frappe's routing; refused on save when they can't be served."""

import frappe
from frappe.tests.utils import FrappeTestCase
from werkzeug.exceptions import HTTPException
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from public_site_router import site_redirects
from public_site_router.public_site_router.doctype.public_site.test_public_site import make_site
from public_site_router.router import clear_site_map
from public_site_router.tests import schema

ZX = "_Test Redirect Site"
OTHER = "_Test Redirect Other Site"


class TestPublicSiteRedirectSchema(schema.SchemaCase):
	DOCTYPE = "Public Site Redirect"


def request_on(host: str | None, path: str = "/", method: str = "GET", query: str = "") -> None:
	"""Make the current request a real Werkzeug request for ``host`` and ``path`` (none without a host)."""
	environ = EnvironBuilder(base_url=f"http://{host}/", path=path, method=method, query_string=query)
	frappe.local.request = Request(environ.get_environ()) if host else None


def answer() -> tuple[str, int] | None:
	"""Where before_request sends the current request, and with which status; None when it lets it through."""
	try:
		site_redirects.before_request()
	except HTTPException as raised:
		assert raised.response is not None
		return raised.response.headers["Location"], raised.response.status_code
	return None


class TestPublicSiteRedirect(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		site = make_site(ZX, "zxr", ["redirect.test"])
		site.append("redirects", {"source": "/old-page", "target": "/new-page"})
		site.append(
			"redirects",
			{
				"source": "/shop/(.*)\\.html",
				"target": "/store/\\1",
				"redirect_http_status": "302",
				"forward_query_parameters": 1,
			},
		)
		site.save()
		make_site(OTHER, "zxo", ["other.test"])
		clear_site_map()

	def tearDown(self) -> None:
		request_on(None)
		frappe.db.rollback()
		clear_site_map()

	def test_redirects_on_the_sites_hosts(self) -> None:
		request_on("redirect.test", "/old-page")
		self.assertEqual(answer(), ("/new-page", 301))
		request_on("redirect.test", "/shop/a-chair.html", query="colour=red")
		self.assertEqual(answer(), ("/store/a-chair?colour=red", 302))

	def test_not_on_another_sites_host(self) -> None:
		request_on("other.test", "/old-page")
		self.assertIsNone(answer())

	def test_not_off_a_site_host(self) -> None:
		request_on("erp.redirect-elsewhere.test", "/old-page")
		self.assertIsNone(answer())

	def test_unmatched_path_passes(self) -> None:
		request_on("redirect.test", "/new-page")
		self.assertIsNone(answer())

	def test_only_page_navigations(self) -> None:
		request_on("redirect.test", "/old-page", method="POST")
		self.assertIsNone(answer())
		request_on("redirect.test", "/old-page", method="HEAD")
		self.assertEqual(answer(), ("/new-page", 301))

	def test_a_rule_that_cant_be_served_is_refused(self) -> None:
		site = frappe.get_doc("Public Site", ZX)
		site.append("redirects", {"source": "/loop", "target": "/loop/"})
		with self.assertRaises(frappe.ValidationError) as raised:
			site.save()
		self.assertIn("row 3", str(raised.exception))
		self.assertIn("redirect to itself", str(raised.exception))
