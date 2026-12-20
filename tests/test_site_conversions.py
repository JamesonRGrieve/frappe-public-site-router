# SPDX-License-Identifier: AGPL-3.0-or-later
"""The CRM Lead ``after_insert`` hook sets the pending-lead cookie only for a website lead on its own site's host,
on a site with GA4 (no bench: Frappe stubbed)."""

import importlib
import sys
import types
from collections.abc import Callable
from typing import Protocol, TypedDict, cast

import pytest

from public_site_router import conversions


class LeadEventParams(TypedDict):
	form_id: str
	form_name: str


class LeadEvent(TypedDict):
	e: str
	p: LeadEventParams


class Site(dict[str, object]):
	name = "zephyrex.ca"


class Lead(dict[str, object]):
	pass


class Cookies:
	def __init__(self) -> None:
		self.set: list[tuple[str, str, dict[str, object]]] = []

	def set_cookie(self, key: str, value: str, **opts: object) -> None:
		self.set.append((key, value, opts))


class FakeFrappe(types.ModuleType):
	local: types.SimpleNamespace
	form_dict: dict[str, str]
	db: types.SimpleNamespace
	log_error: Callable[..., object]


class FakeRouter(types.ModuleType):
	get_request_site: Callable[[], Site | None]


class ConversionsModule(Protocol):
	LOG_TITLE: str

	def lead_after_insert(self, doc: Lead) -> None: ...


class Env(Protocol):
	site: Site | None
	cookies: Cookies
	logged: list[dict[str, object]]
	module: ConversionsModule
	frappe: FakeFrappe
	request: types.SimpleNamespace


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Env:
	state = types.SimpleNamespace(site=Site(ga4_measurement_id="G-B30D03ZZWZ"), cookies=Cookies())
	request = types.SimpleNamespace(scheme="http", headers={"X-Forwarded-Proto": "https"}, cookies={})
	frappe = cast("FakeFrappe", types.ModuleType("frappe"))
	frappe.local = types.SimpleNamespace(request=request, cookie_manager=state.cookies)
	frappe.form_dict = {"web_form": "contact-zephyrex-ca"}

	def get_value(*_args: object) -> str:
		return "Contact"

	def log_error(**kw: object) -> None:
		state.logged.append(kw)

	frappe.db = types.SimpleNamespace(get_value=get_value)
	state.logged = []
	frappe.log_error = log_error
	router = cast("FakeRouter", types.ModuleType("public_site_router.router"))
	router.get_request_site = lambda: state.site
	monkeypatch.setitem(sys.modules, "frappe", frappe)
	monkeypatch.setitem(sys.modules, "public_site_router.router", router)
	monkeypatch.delitem(sys.modules, "public_site_router.site_conversions", raising=False)
	state.module = cast("ConversionsModule", importlib.import_module("public_site_router.site_conversions"))
	state.frappe, state.request = frappe, request
	return cast("Env", state)


def lead(**change: object) -> Lead:
	return Lead({"public_site": "zephyrex.ca", "source": "Website", "email": "a@b.ca"} | change)


def test_a_website_lead_sets_the_cookie(env: Env) -> None:
	env.module.lead_after_insert(lead())
	[(key, value, opts)] = env.cookies.set
	assert key == conversions.PENDING_COOKIE
	assert conversions.decode(value) == [conversions.lead_event("contact-zephyrex-ca", "Contact")]
	assert opts["httponly"] is False and opts["secure"] is True and opts["samesite"] == "Lax"


def test_leads_still_waiting_are_kept(env: Env) -> None:
	env.request.cookies[conversions.PENDING_COOKIE] = conversions.append(
		None, conversions.lead_event("first")
	)
	env.module.lead_after_insert(lead())
	forms = [cast("LeadEvent", e)["p"]["form_id"] for e in conversions.decode(env.cookies.set[0][1])]
	assert forms == ["first", "contact-zephyrex-ca"]


@pytest.mark.parametrize(
	"case",
	["no_request", "waitlist", "test_email", "other_source", "other_site", "no_site", "no_ga4"],
)
def test_nothing_otherwise(env: Env, case: str) -> None:
	doc = lead()
	if case == "no_request":
		env.frappe.local.request = None
	elif case == "waitlist":
		env.frappe.form_dict["web_form"] = "waitlist-chronos"
	elif case == "test_email":
		doc = lead(email="zephyrex-site-test+r1-contact@example.com")
	elif case == "other_source":
		doc = lead(source="Email")
	elif case == "other_site":
		doc = lead(public_site="3shub.ca")
	elif case == "no_site":
		env.site = None
		cast("FakeRouter", sys.modules["public_site_router.router"]).get_request_site = lambda: None
	elif case == "no_ga4":
		cast("Site", env.site)["ga4_measurement_id"] = ""
	env.module.lead_after_insert(doc)
	assert env.cookies.set == []


@pytest.mark.parametrize("where", ["set_cookie", "site", "title"])
def test_a_failure_never_fails_the_lead(env: Env, monkeypatch: pytest.MonkeyPatch, where: str) -> None:
	def boom(*_a: object, **_k: object) -> None:
		raise TypeError("unexpected keyword argument")

	if where == "set_cookie":
		env.cookies.set_cookie = boom
	elif where == "site":
		monkeypatch.setattr(env.module, "get_request_site", boom)
	else:
		env.frappe.db.get_value = boom
	assert env.module.lead_after_insert(lead()) is None
	assert env.logged == [{"title": env.module.LOG_TITLE}]
