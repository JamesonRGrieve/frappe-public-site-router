# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for the pure form spam protection (no bench): site key validation, the Turnstile head snippet,
the submitted token, the siteverify body and how Cloudflare's answer is judged."""

from typing import cast

import pytest

from public_site_router import forms

KEY = "0x4AAAAAAAB1cDeFgHiJkLmN"


class TestSiteKey:
	@pytest.mark.parametrize("value", [KEY, "1x00000000000000000000AA", "3x00000000000000000000FF"])
	def test_valid(self, value: str) -> None:
		assert forms.valid_site_key(value)

	@pytest.mark.parametrize(
		"value", ["", None, "0x", "abc", "0x123", '0x4AAAAAAAB1"><script>', "0x4AAA AAAAB1cDeF"]
	)
	def test_invalid(self, value: str | None) -> None:
		assert not forms.valid_site_key(cast("str", value))


class TestHeadHtml:
	def test_no_key_no_snippet(self) -> None:
		assert forms.head_html("") == ""
		assert forms.head_html("not-a-key") == ""

	def test_script_loads_only_on_form_interaction(self) -> None:
		html = forms.head_html(KEY)
		# no Cloudflare script tag in the page: the loader adds it on the first focus/tap/click in a Web Form
		assert "<script src=" not in html
		assert f'"{forms.SCRIPT_URL}"' in html
		assert "focusin" in html and "pointerdown" in html and "touchstart" in html
		assert html.count("<script") == 1

	def test_loader_adds_a_widget_per_web_form(self) -> None:
		html = forms.head_html(KEY)
		assert "form[data-web-form]" in html
		assert "cf-turnstile" in html
		assert f'"{KEY}"' in html

	def test_submission_waits_for_a_token(self) -> None:
		html = forms.head_html(KEY)
		# a submission before the token exists loads Turnstile and waits (bounded) instead of sending without one
		assert "new Promise" in html and "15000" in html and "load();" in html

	def test_loader_attaches_the_token_to_web_form_submissions(self) -> None:
		html = forms.head_html(KEY)
		assert f'"{forms.ACCEPT_PATH}"' in html
		assert f'"{forms.RESPONSE_FIELD}"' in html
		assert "window.fetch" in html and "turnstile.reset" in html

	def test_key_cannot_close_the_script(self) -> None:
		html = forms.head_html(KEY)
		assert html.startswith("<script>") and html.endswith("</script>")
		assert html.count("</script>") == 1


class TestToken:
	def test_token_present(self) -> None:
		assert forms.token_from({forms.RESPONSE_FIELD: "abc.def"}) == "abc.def"

	@pytest.mark.parametrize("value", [None, "", 5, ["x"], "x" * (forms.TOKEN_MAX + 1)])
	def test_missing_or_invalid(self, value: object) -> None:
		assert forms.token_from({forms.RESPONSE_FIELD: value}) == ""
		assert forms.token_from({}) == ""


class TestVerify:
	def test_payload(self) -> None:
		assert forms.verify_payload("s", "t", "203.0.113.5") == {
			"secret": "s",
			"response": "t",
			"remoteip": "203.0.113.5",
		}
		assert forms.verify_payload("s", "t", None) == {"secret": "s", "response": "t"}

	def test_success_on_a_site_host(self) -> None:
		assert forms.verified(
			{"success": True, "hostname": "zephyrex.ca"}, {"zephyrex.ca", "www.zephyrex.ca"}
		)

	def test_hostname_is_case_insensitive(self) -> None:
		assert forms.verified({"success": True, "hostname": "Zephyrex.CA"}, {"zephyrex.ca"})

	def test_solved_on_another_host_fails(self) -> None:
		assert not forms.verified({"success": True, "hostname": "evil.example"}, {"zephyrex.ca"})

	@pytest.mark.parametrize("result", [{"success": False}, {}, None, {"success": "true"}, []])
	def test_failures(self, result: object) -> None:
		assert not forms.verified(result, {"zephyrex.ca"})
