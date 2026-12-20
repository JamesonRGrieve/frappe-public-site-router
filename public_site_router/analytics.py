# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-site analytics providers for Public Sites: Frappe view tracking, Google Analytics 4, Matomo.

Pure functions with no Frappe import. Each provider is configured per Public Site and adds its snippet
to every page of that site; values are validated before they reach a snippet, and strings are embedded
with json.dumps, so a snippet never carries markup from a field.

Frappe's own view logging only accepts views whose Referer is on the ERP's host (``is_site_link``), so it
drops every view on a public site's domain and records no host. The router's tracker posts to its own
endpoint instead, which stamps each view with its site."""

import json
import re
from collections.abc import Mapping
from urllib.parse import parse_qs, urlsplit

from public_site_router import conversions

GA4_ID = re.compile(r"^G-[A-Z0-9]{4,20}$")
MATOMO_SITE_ID = re.compile(r"^[0-9]{1,9}$")
# Paths that are never page views: the API, the desk and files.
UNTRACKED_PATHS = frozenset({"app", "api"})
UNTRACKED_PREFIXES = ("api/", "app/", "assets/", "files/", "private/")
# Web Page View stores the referrer in a Data field.
REFERRER_MAX = 140
UTM_FIELDS = ("source", "medium", "campaign", "content")
# A lead keeps the session's campaign, source and medium (crm_multi_company's cmc_utm_* fields, Data: 140 characters).
LEAD_UTM_FIELDS = ("campaign", "source", "medium")
UTM_MAX = 140
# The view tracker keeps the session's first UTM-tagged landing in sessionStorage under this key, and adds those tags
# as utm_<tag> to the page's Web Form submission (a fetch to WEB_FORM_ACCEPT_PATH with a URLSearchParams body).
UTM_STORAGE_KEY = "psr_utm"
WEB_FORM_ACCEPT_PATH = "/api/method/frappe.website.doctype.web_form.web_form.accept"
# A site with visitor IDs keeps one anonymous ID per browser in localStorage under this key: a random
# UUID without dashes. Other apps (a lead form) read it from the same key.
VISITOR_STORAGE_KEY = "psr_vid"
VISITOR_ID = re.compile(r"^[0-9a-f]{32}$")
# A visitor's analytics cookie choice ("granted" / "denied") in localStorage under this key. It covers Google Analytics'
# consent signals (on top of the region defaults) and Matomo's cookies (Matomo itself counts without cookies until then).
CONSENT_STORAGE_KEY = "psr_consent"
# Fired on document when the visitor answers the banner (detail: "granted" / "denied"), so Matomo can start using
# cookies on the same page.
CONSENT_EVENT = "psr-consent"
CONSENT_TEXT = "Analytics cookies, to see which pages help? No ads."
# The banner of a site that runs ads (Public Site "runs_ads"): it must not promise "No ads" (operator, 2026-12-05:
# "Depends on the site").
CONSENT_TEXT_ADS = "Analytics cookies, to see which pages help?"
# Consent Mode v2 defaults, the same as OMG's wp-conversion-tracking plugin (operator, 2026-11-24): every signal
# denied in the EEA, the UK, Switzerland and Quebec, granted elsewhere. The three ad signals are granted elsewhere only
# on a site that runs ads (Public Site "runs_ads"); on every other site they are denied everywhere, so its banner's
# "No ads" holds (operator, 2026-12-05: "Depends on the site"). Google resolves the visitor's region, so the
# defaults are safe in cached HTML.
CONSENT_REGIONS = (
	"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT",
	"LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "IS", "LI", "NO", "GB", "CH", "CA-QC",
)  # fmt: skip
CONSENT_WAIT_MS = 500
# The banner never covers a site's first screen: a compact card in the bottom-right corner on wider screens, and on
# phones one slim full-width bar along the bottom (one or two short lines and two small buttons, ~64 px). A larger
# card covered about a fifth of a phone's first screen, hiding heroes and calls to action (audit design notes,
# 2026-11-01). Sites restyle .psr-consent if they want. It looks the same on Web Pages and Builder Pages: Builder's
# base CSS gives text elements Inter's variation settings and lets buttons inherit letter-spacing, so the banner
# states both itself (zephyrex.ca's Builder port, 2026-11-13).
CONSENT_CSS = (
	".psr-consent{position:fixed;right:1rem;bottom:1rem;z-index:2147483000;box-sizing:border-box;"
	"width:min(23rem,calc(100% - 2rem));display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem;"
	"padding:.7rem .85rem;background:#fff;color:#1a1a1a;border:1px solid rgba(0,0,0,.15);border-radius:.6rem;"
	"box-shadow:0 6px 24px rgba(0,0,0,.16);font:400 14px/1.4 system-ui,sans-serif}"
	".psr-consent,.psr-consent *{font-variation-settings:normal}"
	".psr-consent p{flex:1 1 12rem;margin:0}.psr-consent a{color:inherit;text-decoration:underline}"
	".psr-consent__actions{display:flex;gap:.4rem;flex:0 0 auto}.psr-consent button{min-height:36px;"
	"padding:.35rem .8rem;font:600 14px/1 system-ui,sans-serif;border-radius:.45rem;cursor:pointer;"
	"border:1px solid #1a1a1a;background:#fff;color:#1a1a1a;letter-spacing:normal}"
	".psr-consent button[data-choice=granted]{background:#1a1a1a;color:#fff}"
	".psr-consent button:focus-visible,.psr-consent a:focus-visible{outline:3px solid #1a5fd0;outline-offset:2px}"
	"@media (max-width:640px){.psr-consent{right:0;bottom:0;width:100%;flex-wrap:nowrap;gap:.5rem;"
	"padding:.45rem .6rem calc(.45rem + env(safe-area-inset-bottom));border-width:1px 0 0;border-radius:0;"
	"box-shadow:0 -2px 12px rgba(0,0,0,.12);font-size:13px;line-height:1.3}"
	".psr-consent p{flex:1 1 auto}.psr-consent button{min-height:34px;padding:.3rem .6rem;font-size:13px}}"
)


# The Google tag's script (``ga4_snippet`` fills the @…@ values). Consent defaults come first, then the visitor's stored
# answer, then the tag: Google applies the most specific default (the region one) to each visitor. Conversions: a lead
# the server confirmed arrives in a short-lived cookie (base64url JSON list of {e: event, p: params}, the plugin's
# wct_pending format); it is read and cleared on load, on pageshow/visibility and after every fetch/XHR response
# (the Web Form's own submission sets it), so each lead is reported once. Phone and email link clicks are reported as
# they happen; an email address is never sent.
GA4_JS = "".join(
	(
		"window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}",
		"gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',",
		"analytics_storage:'denied',wait_for_update:@WAIT@,region:@REGIONS@});",
		"gtag('consent','default',{ad_storage:@AD@,ad_user_data:@AD@,ad_personalization:@AD@,",
		"analytics_storage:'granted'});",
		"(function(){var K=@KEY@,ID=@ID@,P=@PRIVACY@,T=@TEXT@,C=@COOKIE@,E=@EVENTS@,D=@DEBUG@;",
		"function store(v){try{localStorage.setItem(K,v)}catch(e){}}",
		"function answer(v){gtag('consent','update',v==='granted'?{analytics_storage:'granted'}:",
		"{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',analytics_storage:'denied'});}",
		"var c=null;try{c=localStorage.getItem(K)}catch(e){}",
		"var off=!!(navigator.globalPrivacyControl||navigator.doNotTrack==='1');",
		"if(c==='granted')answer('granted');else if(c==='denied'||off)answer('denied');",
		"var s=document.createElement('script');s.async=true;s.src='https://www.googletagmanager.com/gtag/js?id='+ID;",
		"document.head.appendChild(s);gtag('js',new Date());gtag('config',ID);",
		"function report(n,p){if(E.indexOf(n)<0)return;var q={};for(var k in p)",
		"if(Object.prototype.hasOwnProperty.call(p,k))q[k]=p[k];if(D)q.debug_mode=true;gtag('event',n,q);}",
		"function cookie(){var a=document.cookie?document.cookie.split('; '):[];for(var i=0;i<a.length;i++){",
		"var j=a[i].indexOf('=');if(a[i].slice(0,j)===C)return a[i].slice(j+1);}return null;}",
		"function decode(v){try{var b=v.replace(/-/g,'+').replace(/_/g,'/');while(b.length%4)b+='=';",
		"var r=atob(b),u=new Uint8Array(r.length);for(var i=0;i<r.length;i++)u[i]=r.charCodeAt(i);",
		"var l=JSON.parse(new TextDecoder('utf-8').decode(u));return Array.isArray(l)?l:[];}catch(e){return[];}}",
		"function drain(){var v=cookie();if(!v)return;",
		"document.cookie=C+'=; Max-Age=0; Path=/; SameSite=Lax'+(location.protocol==='https:'?'; Secure':'');",
		"decode(v).forEach(function(x){if(x&&typeof x.e==='string')report(x.e,x.p&&typeof x.p==='object'?x.p:{});});}",
		"if(window.fetch){var f=window.fetch;window.fetch=function(){return f.apply(this,arguments).then(",
		"function(r){setTimeout(drain,0);return r;});};}",
		"if(window.XMLHttpRequest){var xs=XMLHttpRequest.prototype.send;XMLHttpRequest.prototype.send=function(){",
		"this.addEventListener('loadend',function(){setTimeout(drain,0);});return xs.apply(this,arguments);};}",
		"window.addEventListener('pageshow',drain);",
		"document.addEventListener('visibilitychange',function(){if(document.visibilityState==='visible')drain();});",
		"document.addEventListener('click',function(e){var t=e.target;",
		"var r=t.closest&&t.closest('[data-psr-consent-reset]');",
		"if(r){e.preventDefault();try{localStorage.removeItem(K)}catch(x){}location.reload();return;}",
		"var a=t.closest&&t.closest('a[href]');if(!a)return;var h=(a.getAttribute('href')||'').trim().toLowerCase();",
		"if(h.indexOf('tel:')===0)report('click_to_call',{link_url:h});",
		"else if(h.indexOf('mailto:')===0)report('click_email',{});},true);",
		"drain();",
		"if(c==='granted'||c==='denied'||off)return;",
		"function banner(){var st=document.createElement('style');st.textContent=@CSS@;",
		"document.head.appendChild(st);var b=document.createElement('div');b.className='psr-consent';",
		"b.setAttribute('role','region');b.setAttribute('aria-label','Cookie consent');",
		"var p=document.createElement('p');p.textContent=T+' ';",
		"if(P){var a=document.createElement('a');a.href=P;a.textContent='Privacy';p.appendChild(a);}",
		"var w=document.createElement('div');w.className='psr-consent__actions';",
		"function btn(t,v){var x=document.createElement('button');x.type='button';x.textContent=t;",
		"x.dataset.choice=v;x.addEventListener('click',function(){store(v);b.remove();answer(v);",
		"document.dispatchEvent(new CustomEvent(@EVENT@,{detail:v}));});w.appendChild(x);}",
		"btn('Decline','denied');btn('Accept','granted');b.appendChild(p);b.appendChild(w);document.body.appendChild(b);}",
		"if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',banner);else banner();",
		"})();",
	)
)


def js_string(value: str) -> str:
	"""``value`` as a JavaScript string literal that is also safe inside a <script> element (no ``</script>``)."""
	return json.dumps(value).replace("<", "\\u003c")


def valid_ga4_id(value: str) -> bool:
	return bool(GA4_ID.match(value or ""))


def matomo_base(url: str) -> str | None:
	"""``url`` as a Matomo base URL ending in ``/``, or None if it is not a plain https URL."""
	parts = urlsplit((url or "").strip())
	if (
		parts.scheme != "https"
		or not parts.netloc
		or parts.query
		or parts.fragment
		or '"' in url
		or "'" in url
	):
		return None
	path = parts.path if parts.path.endswith("/") else f"{parts.path}/"
	return f"https://{parts.netloc}{path}"


def valid_matomo_site_id(value: str) -> bool:
	return bool(MATOMO_SITE_ID.match(value or ""))


def ga4_snippet(
	measurement_id: str, privacy_url: str = "", debug: bool = False, runs_ads: bool = False
) -> str:
	"""The Google tag with Consent Mode v2 region defaults (the same as OMG's wp-conversion-tracking plugin):
	every signal denied in ``CONSENT_REGIONS`` (waiting ``CONSENT_WAIT_MS`` for an answer), granted elsewhere.
	``gtag.js`` loads on every page, so a visitor whose consent is denied still sends Google's cookieless pings.

	A stored banner answer (``localStorage[CONSENT_STORAGE_KEY]``) is applied before the tag configures; Do Not
	Track / Global Privacy Control count as a refusal (every signal denied, no banner). Visitors without an answer
	see the banner: Accept grants analytics storage, Decline denies every signal. Any element with
	``data-psr-consent-reset`` (e.g. on the privacy page) clears the answer.

	It also reports conversions with the plugin's event names: ``generate_lead`` for each lead the server confirmed
	(handed over in the ``conversions.PENDING_COOKIE`` cookie and reported once), ``click_to_call`` and
	``click_email`` for phone and email links. ``debug`` marks every event for GA4's DebugView.

	Only a site that ``runs_ads`` grants the ad signals outside ``CONSENT_REGIONS`` (and its banner drops "No ads");
	any other site denies them everywhere."""
	if not valid_ga4_id(measurement_id):
		raise ValueError(f"not a GA4 measurement ID: {measurement_id!r}")
	values = {
		"@KEY@": json.dumps(CONSENT_STORAGE_KEY),
		"@ID@": json.dumps(measurement_id),
		"@PRIVACY@": js_string(privacy_url),
		"@TEXT@": js_string(CONSENT_TEXT_ADS if runs_ads else CONSENT_TEXT),
		"@AD@": "'granted'" if runs_ads else "'denied'",
		"@CSS@": js_string(CONSENT_CSS),
		"@EVENT@": json.dumps(CONSENT_EVENT),
		"@REGIONS@": json.dumps(list(CONSENT_REGIONS)),
		"@WAIT@": str(CONSENT_WAIT_MS),
		"@COOKIE@": json.dumps(conversions.PENDING_COOKIE),
		"@EVENTS@": json.dumps(list(conversions.EVENTS)),
		"@DEBUG@": "true" if debug else "false",
	}
	return (
		"<script>"
		+ re.sub("|".join(map(re.escape, values)), lambda m: values[m.group(0)], GA4_JS)
		+ "</script>"
	)


def matomo_snippet(url: str, site_id: str) -> str:
	"""The Matomo tracker, cookieless until the visitor accepts the consent banner: ``requireCookieConsent`` counts
	visits without cookies (and clears any it set before), and the stored or just-given ``granted`` choice turns them
	on. Do Not Track / Global Privacy Control visitors are not tracked at all, as with the Frappe view tracker."""
	base = matomo_base(url)
	if base is None or not valid_matomo_site_id(site_id):
		raise ValueError(f"not a Matomo base URL and site ID: {url!r}, {site_id!r}")
	key, event = json.dumps(CONSENT_STORAGE_KEY), json.dumps(CONSENT_EVENT)
	return (
		"<script>(function(){if(navigator.doNotTrack==='1'||navigator.globalPrivacyControl)return;"
		"var _paq=window._paq=window._paq||[];_paq.push(['requireCookieConsent']);"
		f"var c=null;try{{c=localStorage.getItem({key})}}catch(e){{}}if(c==='granted')_paq.push(['setCookieConsentGiven']);"
		f"document.addEventListener({event},function(e){{if(e.detail==='granted')_paq.push(['setCookieConsentGiven']);}});"
		"_paq.push(['trackPageView']);_paq.push(['enableLinkTracking']);"
		f"var u={json.dumps(base)};_paq.push(['setTrackerUrl',u+'matomo.php']);"
		f"_paq.push(['setSiteId',{json.dumps(site_id)}]);var d=document,g=d.createElement('script'),"
		"s=d.getElementsByTagName('script')[0];g.async=true;g.src=u+'matomo.js';s.parentNode.insertBefore(g,s);})();"
		"</script>"
	)


def clean_visitor_id(value: str | None) -> str | None:
	"""``value`` if it is a visitor ID the tracker generates, else None."""
	value = (value or "").strip().lower()
	return value if VISITOR_ID.match(value) else None


def visitor_id_script() -> str:
	"""Tracker fragment: the browser's anonymous visitor ID (created on first use) on beacon ``b``. It runs
	after the Do Not Track / Global Privacy Control check, so those visitors never get one."""
	key = json.dumps(VISITOR_STORAGE_KEY)
	return (
		f"try{{var i=localStorage.getItem({key});if(!/^[0-9a-f]{{32}}$/.test(i||'')){{"
		f"i=crypto.randomUUID().replace(/-/g,'');localStorage.setItem({key},i)}}b.set('visitor_id',i)}}catch(e){{}}"
	)


def session_utm_script() -> str:
	"""Tracker fragment: keep the session's first UTM-tagged landing (query ``q``) in sessionStorage, and add those
	tags as utm_<tag> to the page's Web Form submission, so the lead it creates carries them (site_forms.accept)
	whichever page of the session the form is on. A tag the page already sends is left alone. It runs after the
	Do Not Track / Global Privacy Control check; sessionStorage is gone when the tab closes, and no cookie is set."""
	key, path = json.dumps(UTM_STORAGE_KEY), json.dumps(WEB_FORM_ACCEPT_PATH)
	return (
		f"try{{var t={{}};{json.dumps(list(LEAD_UTM_FIELDS))}.forEach(function(k){{var v=q.get('utm_'+k);if(v)t[k]=v}});"
		f"if(Object.keys(t).length&&!sessionStorage.getItem({key}))sessionStorage.setItem({key},JSON.stringify(t))}}catch(e){{}}"
		"var F=window.fetch;if(F)window.fetch=function(u,o){try{"
		f"if(String(u).indexOf({path})!==-1&&o&&o.body instanceof URLSearchParams){{"
		f"var s=JSON.parse(sessionStorage.getItem({key})||'{{}}');Object.keys(s).forEach(function(k){{"
		"if(!o.body.has('utm_'+k))o.body.append('utm_'+k,String(s[k]))})}}catch(e){}return F.apply(this,arguments)};"
	)


def lead_utm(form: Mapping[str, object], referer: str | None) -> dict[str, str]:
	"""The campaign, source and medium a Web Form submission's lead keeps: the utm_* tags the page posted (the
	session's first tagged landing, from the view tracker), else those in the submitting page's own URL (its
	Referer). Values are trimmed and capped; medium is lower-cased, as Web Page View stores it."""
	posted: Mapping[str, object] = {k: form.get(f"utm_{k}") for k in LEAD_UTM_FIELDS}
	posted = {k: v for k, v in posted.items() if isinstance(v, str) and v.strip()}
	if not posted:
		query = parse_qs(urlsplit(referer or "").query)
		posted = {k: query[f"utm_{k}"][0] for k in LEAD_UTM_FIELDS if query.get(f"utm_{k}")}
	tags = {k: v.strip()[:UTM_MAX] for k, v in posted.items()}
	if tags.get("medium"):
		tags["medium"] = tags["medium"].lower()
	return {k: v for k, v in tags.items() if v}


def view_tracker_snippet(endpoint: str, visitor_ids: bool = False) -> str:
	"""Page-view beacon to ``endpoint``: referrer, time zone and UTM tags, and with ``visitor_ids`` the
	browser's anonymous visitor ID. No cookies either way. It honours Do Not Track and Global Privacy
	Control. It also keeps the session's UTM tags for the page's lead form (session_utm_script)."""
	return (
		"<script>(function(){try{if(navigator.doNotTrack==='1'||navigator.globalPrivacyControl)return;"
		"var q=new URLSearchParams(location.search),b=new URLSearchParams();b.set('referrer',document.referrer||'');"
		"try{b.set('user_tz',Intl.DateTimeFormat().resolvedOptions().timeZone)}catch(e){}"
		f"{json.dumps(list(UTM_FIELDS))}.forEach(function(k){{var v=q.get('utm_'+k);if(v)b.set(k,v)}});"
		f"{session_utm_script()}"
		f"{visitor_id_script() if visitor_ids else ''}"
		f"var u={json.dumps(endpoint)};if(navigator.sendBeacon)navigator.sendBeacon(u,b);"
		"else fetch(u,{method:'POST',body:b,keepalive:true});}catch(e){}})();</script>"
	)


def head_snippets(
	*,
	view_tracking: bool,
	ga4_measurement_id: str,
	matomo_url: str,
	matomo_site_id: str,
	log_endpoint: str,
	visitor_ids: bool = False,
	privacy_url: str = "",
	ga4_debug: bool = False,
	runs_ads: bool = False,
) -> str:
	"""Every configured provider's snippet for one site. A half-configured or invalid provider adds
	nothing (Public Site validation rejects those values on save)."""
	snippets: list[str] = []
	if view_tracking:
		snippets.append(view_tracker_snippet(log_endpoint, visitor_ids))
	if valid_ga4_id(ga4_measurement_id):
		snippets.append(ga4_snippet(ga4_measurement_id, privacy_url, ga4_debug, runs_ads))
	if matomo_base(matomo_url) and valid_matomo_site_id(matomo_site_id):
		snippets.append(matomo_snippet(matomo_url, matomo_site_id))
	return "".join(snippets)


def view_path(referer: str | None, site_hosts: set[str]) -> str | None:
	"""The page a view beacon came from, as Web Page View stores it ("/" for the home page, else the path
	without its leading slash), when its Referer is on one of the site's hosts and is a page."""
	parts = urlsplit(referer or "")
	host = parts.netloc.split(":", 1)[0].lower()
	if parts.scheme not in ("http", "https") or host not in site_hosts:
		return None
	path = parts.path.strip("/")
	if not path:
		return "/"
	if path in UNTRACKED_PATHS or path.startswith(UNTRACKED_PREFIXES):
		return None
	return path


def clean_referrer(referrer: str | None) -> str | None:
	"""The visitor's previous page without its query string (which can carry personal data)."""
	return referrer.split("?", 1)[0][:REFERRER_MAX] if referrer else None
