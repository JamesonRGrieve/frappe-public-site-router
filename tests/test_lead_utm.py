# SPDX-License-Identifier: AGPL-3.0-or-later
"""A lead a Public Site form creates keeps the session's UTM tags (Frappe CRM Expansion's request, FDM-ruled,
2026-12-10): the view tracker keeps the session's first tagged landing and adds it to the form's submission,
``analytics.lead_utm`` picks what the lead keeps, and ``site_forms.lead_before_insert`` sets crm_multi_company's
cmc_utm_* fields where they exist. The tracker's fetch hook runs in Node; the rest needs no bench."""

import importlib
import json
import shutil
import subprocess
import sys
import types
from collections.abc import Callable
from typing import Protocol, TypedDict, cast

import pytest

from public_site_router import analytics

NODE = shutil.which("node")
ACCEPT = analytics.WEB_FORM_ACCEPT_PATH


class TestLeadUtm:
	def test_posted_tags_win_over_the_referer(self) -> None:
		form = {"utm_campaign": " spring ", "utm_source": "news", "utm_medium": "EMAIL", "utm_content": "x"}
		referer = "https://www.zephyrex.test/contact?utm_campaign=other"
		assert analytics.lead_utm(form, referer) == {
			"campaign": "spring",
			"source": "news",
			"medium": "email",
		}

	def test_the_referers_tags_when_nothing_was_posted(self) -> None:
		referer = "https://www.zephyrex.test/contact?utm_source=Google&utm_medium=CPC&utm_term=x"
		assert analytics.lead_utm({}, referer) == {"source": "Google", "medium": "cpc"}

	def test_blank_non_string_and_missing_values_are_dropped(self) -> None:
		assert analytics.lead_utm({"utm_campaign": "  ", "utm_source": ["x"]}, None) == {}
		assert analytics.lead_utm({}, "https://www.zephyrex.test/contact") == {}
		assert analytics.lead_utm({}, "https://www.zephyrex.test/?utm_campaign=%20%20") == {}

	def test_values_are_capped(self) -> None:
		assert analytics.lead_utm({"utm_campaign": "c" * 500}, None) == {"campaign": "c" * analytics.UTM_MAX}


class TestSnippet:
	def test_the_tracker_keeps_the_sessions_tags_after_the_privacy_check(self) -> None:
		snippet = analytics.view_tracker_snippet("/api/method/x")
		assert 'sessionStorage.setItem("psr_utm"' in snippet
		assert json.dumps(ACCEPT) in snippet
		assert "cookie" not in snippet and "localStorage" not in snippet
		assert snippet.index("globalPrivacyControl") < snippet.index("sessionStorage")


# The tracker in a browser stub: location's query, sessionStorage, and a fetch that records the body it was sent.
HARNESS = r"""
var store = {}, sent = [];
global.window = global;
Object.defineProperty(global, 'navigator', { value: { doNotTrack: CONFIG.dnt ? '1' : null, sendBeacon: function () { return true; } }, configurable: true });
global.location = { search: CONFIG.search };
global.document = { referrer: '' };
global.sessionStorage = { getItem: function (k) { return k in store ? store[k] : null; },
  setItem: function (k, v) { store[k] = String(v); } };
if (CONFIG.stored) store.psr_utm = CONFIG.stored;
global.fetch = function (u, o) { sent.push([String(u), o && o.body ? o.body.toString() : null]); return Promise.resolve('ok'); };
"""


class TrackerResult(TypedDict):
	store: dict[str, str]
	sent: list[list[str | None]]


def run(
	search: str = "", *, stored: str | None = None, dnt: bool = False, body: str = "email=a%40b.test"
) -> TrackerResult:
	snippet = analytics.view_tracker_snippet("/api/method/log")
	script = snippet.removeprefix("<script>").removesuffix("</script>")
	config = {"search": search, "stored": stored, "dnt": dnt}
	source = (
		f"var CONFIG = {json.dumps(config)};\n{HARNESS}\n{script}\n"
		f"fetch({json.dumps(ACCEPT)}, {{method: 'POST', body: new URLSearchParams({json.dumps(body)})}});\n"
		"fetch('/api/method/other', {method: 'POST', body: new URLSearchParams('a=1')});\n"
		"console.log(JSON.stringify({store: store, sent: sent}));"
	)
	out = subprocess.run(
		[cast("str", NODE), "-e", source], capture_output=True, text=True, timeout=30, check=True
	)
	return cast("TrackerResult", json.loads(out.stdout))


@pytest.mark.skipif(NODE is None, reason="node not installed")
class TestTrackerInNode:
	def test_a_tagged_landing_is_kept_and_posted_with_the_form(self) -> None:
		result = run("?utm_campaign=spring&utm_source=news&utm_medium=email&utm_content=hero")
		assert json.loads(result["store"]["psr_utm"]) == {
			"campaign": "spring",
			"source": "news",
			"medium": "email",
		}
		form, other = result["sent"]
		assert form == [ACCEPT, "email=a%40b.test&utm_campaign=spring&utm_source=news&utm_medium=email"]
		assert other == ["/api/method/other", "a=1"]

	def test_the_first_tagged_landing_stays_for_the_session(self) -> None:
		result = run("?utm_campaign=later", stored=json.dumps({"campaign": "first"}))
		assert json.loads(result["store"]["psr_utm"]) == {"campaign": "first"}
		assert result["sent"][0][1] == "email=a%40b.test&utm_campaign=first"

	def test_a_tag_the_page_sends_is_left_alone(self) -> None:
		result = run(stored=json.dumps({"campaign": "first"}), body="utm_campaign=page")
		assert result["sent"][0][1] == "utm_campaign=page"

	def test_an_untagged_session_adds_nothing(self) -> None:
		result = run()
		assert result["store"] == {}
		assert result["sent"][0][1] == "email=a%40b.test"

	def test_do_not_track_keeps_and_adds_nothing(self) -> None:
		result = run("?utm_campaign=spring", dnt=True)
		assert result["store"] == {}
		assert result["sent"][0][1] == "email=a%40b.test"


class Lead(dict[str, object]):
	doctype = "CRM Lead"

	def set(self, field: str, value: object) -> None:
		self[field] = value


class FakeFrappe(types.ModuleType):
	whitelist: Callable[..., Callable[[Callable[..., object]], Callable[..., object]]]
	_: Callable[[str], str]
	form_dict: dict[str, str]
	flags: types.SimpleNamespace
	request: types.SimpleNamespace
	get_meta: Callable[[str], types.SimpleNamespace]


class FakeWebForm(types.ModuleType):
	accept: Callable[[str, str], str]


class FakeRouter(types.ModuleType):
	get_request_site: Callable[[], dict[str, str]]
	page_site_or_not_found: Callable[[object], None]


class FakeChrome(types.ModuleType):
	add_head_html: Callable[..., None]


class SiteFormsModule(Protocol):
	def accept(self, web_form: str, data: str) -> str: ...

	def lead_before_insert(self, doc: Lead) -> None: ...


SiteFormsEnv = tuple[SiteFormsModule, FakeFrappe, set[str]]


@pytest.fixture
def site_forms(monkeypatch: pytest.MonkeyPatch) -> SiteFormsEnv:
	"""site_forms with a stub frappe: a request on a Public Site's host with a Referer, and CRM Lead's meta."""
	frappe = cast("FakeFrappe", types.ModuleType("frappe"))

	def whitelist(**_kw: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
		return lambda fn: fn

	def flag(k: str, d: object = None) -> object:
		return getattr(frappe.flags, k, d)

	def get_meta(_doctype: str) -> types.SimpleNamespace:
		return types.SimpleNamespace(has_field=has_field)

	def has_field(f: str) -> bool:
		return f in fields

	fields: set[str] = set()
	frappe.whitelist = whitelist
	frappe._ = lambda s: s
	frappe.form_dict = {}
	frappe.flags = types.SimpleNamespace(get=flag)
	frappe.request = types.SimpleNamespace(headers={})
	frappe.get_meta = get_meta
	web_form = cast("FakeWebForm", types.ModuleType("frappe.website.doctype.web_form.web_form"))
	web_form.accept = lambda web_form, data: "accepted"
	modules = {
		"frappe": frappe,
		"frappe.website": types.ModuleType("frappe.website"),
		"frappe.website.doctype": types.ModuleType("frappe.website.doctype"),
		"frappe.website.doctype.web_form": types.ModuleType("frappe.website.doctype.web_form"),
		"frappe.website.doctype.web_form.web_form": web_form,
	}
	router = cast("FakeRouter", types.ModuleType("public_site_router.router"))
	router.get_request_site = lambda: {"name": "zephyrex"}
	router.page_site_or_not_found = lambda _context: None
	chrome = cast("FakeChrome", types.ModuleType("public_site_router.chrome"))
	chrome.add_head_html = lambda *_a: None
	modules["public_site_router.router"] = router
	modules["public_site_router.chrome"] = chrome
	for name, mod in modules.items():
		monkeypatch.setitem(sys.modules, name, mod)
	monkeypatch.delitem(sys.modules, "public_site_router.site_forms", raising=False)
	module = cast("SiteFormsModule", importlib.import_module("public_site_router.site_forms"))

	def check_submission(_site: object, _form: object) -> None:
		return None

	monkeypatch.setattr(module, "check_submission", check_submission)
	return module, frappe, fields


def test_accept_keeps_the_posted_tags_for_the_lead(site_forms: SiteFormsEnv) -> None:
	module, frappe, _fields = site_forms
	frappe.form_dict = {"utm_campaign": "spring", "utm_medium": "Email"}
	frappe.request.headers["Referer"] = "https://www.zephyrex.test/contact?utm_campaign=other"
	assert module.accept("lead-form", "{}") == "accepted"
	assert frappe.flags.psr_lead_utm == {"campaign": "spring", "medium": "email"}


def test_before_insert_sets_only_the_fields_that_exist(site_forms: SiteFormsEnv) -> None:
	module, frappe, fields = site_forms
	fields.update({"cmc_utm_campaign", "cmc_utm_source"})
	frappe.flags.psr_lead_utm = {"campaign": "spring", "source": "news", "medium": "email"}
	lead = Lead(cmc_utm_campaign="from a page view")
	module.lead_before_insert(lead)
	assert lead == {"cmc_utm_campaign": "spring", "cmc_utm_source": "news"}


def test_before_insert_does_nothing_without_tags(site_forms: SiteFormsEnv) -> None:
	module, _frappe, fields = site_forms
	fields.add("cmc_utm_campaign")
	lead = Lead()
	module.lead_before_insert(lead)
	assert lead == {}
