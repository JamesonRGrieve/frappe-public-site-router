# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spam protection for Public Site forms: Cloudflare Turnstile.

Pure functions with no Frappe import. A Public Site with a Turnstile site key gets a small loader on every page that
puts one widget placeholder inside each Web Form and loads Cloudflare's script only when a visitor first focuses,
taps or clicks inside one (about 1.8 MB a page saved for everyone who never uses a form; audit 2026-11-28); a site with the matching secret key has every Web Form submission from its hosts verified with Cloudflare
before Frappe accepts it (site_forms.accept). Values are validated before they reach a snippet and embedded with
analytics.js_string, so no field can close the script."""

import re
from collections.abc import Mapping
from typing import cast

from .analytics import WEB_FORM_ACCEPT_PATH, js_string

SCRIPT_URL = "https://challenges.cloudflare.com/turnstile/v0/api.js"
VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
# The hidden input Turnstile adds inside its widget, and the form field the page sends the token in.
RESPONSE_FIELD = "cf-turnstile-response"
# Frappe's Web Form submission endpoint (site_forms.accept overrides it on protected sites).
ACCEPT_PATH = WEB_FORM_ACCEPT_PATH
# Cloudflare site keys: "0x" then the key body (test keys are e.g. 1x00000000000000000000AA).
SITE_KEY = re.compile(r"^[0-9]x[A-Za-z0-9_-]{10,64}$")
# A token is at most 2048 characters (Cloudflare's documented limit).
TOKEN_MAX = 2048


def valid_site_key(value: str) -> bool:
	return bool(SITE_KEY.match(value or ""))


def head_html(site_key: str) -> str:
	"""A loader that puts one Turnstile widget placeholder in each Web Form (form[data-web-form]) that has none yet and
	loads Cloudflare's script on the first focus, pointer or touch inside one (its implicit rendering then renders the
	placeholders), for a site with a valid ``site_key``; "" otherwise."""
	if not valid_site_key(site_key):
		return ""
	# The loader also attaches the widget's token to the page's own Web Form submission (a fetch to ACCEPT_PATH
	# with a URLSearchParams body), so a site's form script needs no change, and resets the widget after the call
	# so a second submission gets a fresh token. A submission sent before the token exists (autofill, a fast
	# submitter, or a form script that never focused a field) loads Turnstile and waits up to 15 s for this form's
	# token instead of going out without one and being refused (403; 2026-11-29, a471996).
	loader = (
		"(function(){var K=" + js_string(site_key) + ",A=" + js_string(ACCEPT_PATH) + ","
		"R=" + js_string(RESPONSE_FIELD) + ";"
		"function add(){document.querySelectorAll('form[data-web-form]').forEach(function(f){"
		"if(f.querySelector('.cf-turnstile'))return;var d=document.createElement('div');"
		"d.className='cf-turnstile';d.setAttribute('data-sitekey',K);d.setAttribute('data-appearance','interaction-only');"
		"var s=f.querySelector('[type=submit],button:not([type])');if(s&&s.parentNode===f)f.insertBefore(d,s);"
		"else f.appendChild(d);if(window.turnstile)window.turnstile.render(d);});}"
		"if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',add);else add();"
		"var L=0;function load(){if(L||window.turnstile)return;L=1;add();var s=document.createElement('script');"
		"s.src=" + js_string(SCRIPT_URL) + ";s.async=true;document.head.appendChild(s);}"
		"function on(e){var t=e.target;if(t&&t.closest&&t.closest('form[data-web-form]'))load();}"
		"['focusin','pointerdown','touchstart'].forEach(function(n){document.addEventListener(n,on,{capture:true,passive:true});});"
		"var F=window.fetch;if(!F)return;"
		"function tok(f){try{if(!window.turnstile)return '';var w=f?f.querySelector('.cf-turnstile'):null;"
		"return (w?window.turnstile.getResponse(w):window.turnstile.getResponse())||'';}catch(e){return '';}}"
		"function reset(){try{document.querySelectorAll('.cf-turnstile').forEach(function(w){window.turnstile&&window.turnstile.reset(w);});}catch(e){}}"
		"window.fetch=function(u,o){var hit=String(u).indexOf(A)!==-1,self=this,args=arguments;"
		"if(!(hit&&o&&o.body instanceof URLSearchParams&&!o.body.has(R))){var q=F.apply(self,args);"
		"if(hit)q.then(reset,function(){});return q;}"
		"var a=document.activeElement,f=a&&a.closest?a.closest('form'):null;load();"
		"return new Promise(function(res){var t0=Date.now();(function wait(){var t=tok(f);"
		"if(t||Date.now()-t0>15000){if(t)o.body.append(R,t);var q=F.apply(self,args);q.then(reset,function(){});res(q);}"
		"else setTimeout(wait,250);})();});};})();"
	)
	return f"<script>{loader}</script>"


def token_from(form: Mapping[str, object]) -> str:
	"""The Turnstile token a submission carries, or "" when it carries none (or an oversized one)."""
	token = form.get(RESPONSE_FIELD) or ""
	return token if isinstance(token, str) and 0 < len(token) <= TOKEN_MAX else ""


def verify_payload(secret: str, token: str, remote_ip: str | None) -> dict[str, str]:
	"""The form body Cloudflare's siteverify endpoint takes."""
	body = {"secret": secret, "response": token}
	if remote_ip:
		body["remoteip"] = remote_ip
	return body


def verified(result: object, expected_hosts: set[str]) -> bool:
	"""Cloudflare's siteverify answer passes: success, and the challenge was solved on one of the site's hosts."""
	if not isinstance(result, dict) or cast("dict[str, object]", result).get("success") is not True:
		return False
	hostname = (cast("str | None", cast("dict[str, object]", result).get("hostname")) or "").lower()
	return not expected_hosts or hostname in expected_hosts
