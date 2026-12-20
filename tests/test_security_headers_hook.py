# SPDX-License-Identifier: AGPL-3.0-or-later
"""The security_headers after_request hook on a site host (no bench: Frappe is stubbed).

The hook adds the security headers and the site's CSP, and keeps Frappe's script-readable session-info cookies off
a site host: dropped for a guest, HttpOnly for a signed-in user on a Standalone Pages site."""

import importlib
import sys
import types
from collections.abc import Callable, Mapping
from typing import Protocol, cast

import pytest


class Headers(dict[str, str]):
	def keys(self) -> list[str]:
		return list(super().keys())

	def update(self, other: Mapping[str, str]) -> None:
		for k, v in other.items():
			self[k] = v

	def setdefault(self, k: str, v: str) -> None:
		if k not in self:
			self[k] = v


class Response:
	def __init__(self) -> None:
		self.headers = Headers()


class Site(dict[str, object]):
	def get(self, key: str, default: object = None) -> object:
		return super().get(key, default)


class RouterModule(Protocol):
	def security_headers(self, response: Response, request: None) -> None: ...


class FakePathResolver(types.ModuleType):
	resolve_path: Callable[[str], str]


class FakeCustomField(types.ModuleType):
	create_custom_fields: Callable[..., None]


class FakeFrappe(types.ModuleType):
	local: types.SimpleNamespace
	session: types.SimpleNamespace
	whitelist: Callable[..., Callable[[Callable[..., object]], Callable[..., object]]]
	_: Callable[[str], str]


class Loader(Protocol):
	def __call__(self, site: Site | None, user: str = "Guest") -> tuple[RouterModule, FakeFrappe]: ...


def info_cookies() -> dict[str, dict[str, object]]:
	cookies: dict[str, dict[str, object]] = {
		name: {"value": "x", "httponly": False}
		for name in ("system_user", "full_name", "user_id", "user_lang")
	}
	cookies["sid"] = {"value": "s", "httponly": True}
	return cookies


@pytest.fixture
def load(monkeypatch: pytest.MonkeyPatch) -> Loader:
	def _load(site: Site | None, user: str = "Guest") -> tuple[RouterModule, FakeFrappe]:
		frappe = cast("FakeFrappe", types.ModuleType("frappe"))
		frappe.local = types.SimpleNamespace(cookie_manager=types.SimpleNamespace(cookies=info_cookies()))
		frappe.session = types.SimpleNamespace(user=user)

		def whitelist(**_kw: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
			return lambda fn: fn

		def resolve_path(path: str) -> str:
			return path

		def create_custom_fields(*_args: object, **_kw: object) -> None:
			return None

		frappe.whitelist = whitelist
		frappe._ = lambda text: text
		path_resolver = cast("FakePathResolver", types.ModuleType("frappe.website.path_resolver"))
		path_resolver.resolve_path = resolve_path
		# The router imports site_languages, which makes its custom fields with Frappe's create_custom_fields.
		custom_field = cast(
			"FakeCustomField", types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
		)
		custom_field.create_custom_fields = create_custom_fields
		for name, mod in {
			"frappe": frappe,
			"frappe.website": types.ModuleType("frappe.website"),
			"frappe.website.path_resolver": path_resolver,
			"frappe.custom": types.ModuleType("frappe.custom"),
			"frappe.custom.doctype": types.ModuleType("frappe.custom.doctype"),
			"frappe.custom.doctype.custom_field": types.ModuleType("frappe.custom.doctype.custom_field"),
			"frappe.custom.doctype.custom_field.custom_field": custom_field,
		}.items():
			monkeypatch.setitem(sys.modules, name, mod)
		for module in ("public_site_router.router", "public_site_router.site_languages"):
			monkeypatch.delitem(sys.modules, module, raising=False)
		router = cast("RouterModule", importlib.import_module("public_site_router.router"))
		monkeypatch.setattr(router, "get_request_site", lambda: site)
		return router, frappe

	return _load


def test_off_site_host_untouched(load: Loader) -> None:
	router, frappe = load(None)
	response = Response()
	router.security_headers(response, None)
	assert response.headers == {}
	assert "full_name" in frappe.local.cookie_manager.cookies


def test_guest_info_cookies_dropped_sid_kept(load: Loader) -> None:
	router, frappe = load(Site(security_headers=1))
	router.security_headers(Response(), None)
	assert set(frappe.local.cookie_manager.cookies) == {"sid"}


def test_signed_in_on_standalone_site_made_httponly(load: Loader) -> None:
	router, frappe = load(Site(security_headers=1, standalone_pages=1), user="editor@example.com")
	router.security_headers(Response(), None)
	cookies = frappe.local.cookie_manager.cookies
	assert all(cookies[n]["httponly"] for n in ("system_user", "full_name", "user_id", "user_lang"))


def test_report_only_csp_and_headers(load: Loader) -> None:
	router, _ = load(
		Site(security_headers=1, csp_mode="Report only", turnstile_site_key="0x4AAAAAAAB1cDeFgHiJkLmN")
	)
	response = Response()
	router.security_headers(response, None)
	assert "X-Frame-Options" in response.headers
	value = response.headers["Content-Security-Policy-Report-Only"]
	assert "challenges.cloudflare.com" in value
	assert "Content-Security-Policy" not in response.headers


def test_enforce(load: Loader) -> None:
	router, _ = load(Site(security_headers=1, csp_mode="Enforce"))
	response = Response()
	router.security_headers(response, None)
	assert "object-src 'none'" in response.headers["Content-Security-Policy"]


def test_enforced_frame_ancestors_replaces_x_frame_options(load: Loader) -> None:
	router, _ = load(
		Site(security_headers=1, csp_mode="Enforce", csp_sources="frame-ancestors https://kiosk.example.test")
	)
	response = Response()
	router.security_headers(response, None)
	assert "X-Frame-Options" not in response.headers
	policy = response.headers["Content-Security-Policy"]
	(ancestors,) = [d for d in policy.split("; ") if d.startswith("frame-ancestors ")]
	assert "https://kiosk.example.test" in ancestors.split()


def test_signed_in_on_a_site_with_frappes_scripts_keeps_its_cookies_readable(load: Loader) -> None:
	router, frappe = load(Site(security_headers=1), user="editor@example.com")
	router.security_headers(Response(), None)
	cookies = frappe.local.cookie_manager.cookies
	assert not any(cookies[n]["httponly"] for n in ("system_user", "full_name", "user_id", "user_lang"))


def test_a_response_without_a_cookie_manager_still_gets_its_headers(load: Loader) -> None:
	router, frappe = load(Site(security_headers=1))
	frappe.local.cookie_manager = None
	response = Response()
	router.security_headers(response, None)
	assert "X-Frame-Options" in response.headers


def test_security_headers_off_does_nothing(load: Loader) -> None:
	router, frappe = load(Site(security_headers=0, csp_mode="Enforce"))
	response = Response()
	router.security_headers(response, None)
	assert response.headers == {}
	assert "full_name" in frappe.local.cookie_manager.cookies
