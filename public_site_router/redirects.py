# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-site redirects (pure logic; ``site_redirects`` applies it, issue #2): a Public Site's old URLs answered with a
redirect on that site's own hosts only. Frappe's Website Route Redirects match every host, before any app sees the
request, so an imported store's old URLs couldn't be given to one site.

A rule's ``source`` is matched, as Frappe matches its own, against the whole request path without its leading and
trailing slashes: a plain path (``old-page``, ``shop/old-item.html``) or a regular expression (``blog/(.*)``). Its
``target`` is a path on the same host (``/new-page``, ``/news/\\1``, groups of the source substituted) or an https
URL. The first matching rule wins; ``forward_query`` keeps the request's query string. Under a language's URL prefix
(issue #4) ``language_location`` matches the path without the prefix and keeps the prefix on a same-host target."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_STATUS = 301
STATUSES = frozenset({301, 302, 307, 308})
# Methods a page navigation uses: a form's POST to an old URL is not redirected.
NAVIGATION_METHODS = frozenset({"GET", "HEAD"})
GROUP_REFERENCE = re.compile(r"\\(\d+)|\\g<(\d+)>")
UNSAFE = re.compile(r"[\s\x00-\x1f\x7f\\]")


@dataclass(frozen=True)
class Rule:
	source: str
	target: str
	status: int = DEFAULT_STATUS
	forward_query: bool = False


def pattern(source: str) -> re.Pattern[str]:
	"""A rule's source as a pattern over the slash-stripped path; ValueError if it is empty or not a valid one."""
	text = source.strip().strip("/")
	if not text:
		raise ValueError("a source path is needed")
	try:
		return re.compile(text)
	except re.error as error:
		raise ValueError(f"source {source!r} is not a valid pattern: {error}") from error


def validate(rule: Rule) -> None:
	"""ValueError unless ``rule`` can be served: a valid source, a status a redirect uses, a target that is a path on
	this host or an https URL naming only groups the source has, and no rule that sends a path to itself."""
	compiled = pattern(rule.source)
	if rule.status not in STATUSES:
		raise ValueError(f"status {rule.status} is not a redirect: use 301, 302, 307 or 308")
	target = rule.target.strip()
	references = [int(a or b) for a, b in GROUP_REFERENCE.findall(target)]
	if any(number > compiled.groups for number in references):
		raise ValueError(f"target {target!r} names a group the source doesn't have")
	if UNSAFE.search(GROUP_REFERENCE.sub("", target)):
		raise ValueError(f"target {target!r} has a space, a backslash or a control character")
	if target.startswith("/") and not target.startswith("//"):
		path = urlsplit(target).path.strip("/")
		if not references and compiled.fullmatch(path):
			raise ValueError(f"target {target!r} would redirect to itself")
		return
	parts = urlsplit(target)
	if parts.scheme != "https" or not parts.netloc:
		raise ValueError(f"target {target!r} must be a path (/new-page) or an https URL")


def location(rules: Iterable[Rule], path: str, query: str = "") -> tuple[str, int] | None:
	"""Where the first rule matching ``path`` sends it, and with which status; None when no rule matches."""
	stripped = path.strip("/")
	for rule in rules:
		match = pattern(rule.source).fullmatch(stripped)
		if match:
			target = match.expand(rule.target.strip())
			if rule.forward_query and query:
				target += ("&" if "?" in target else "?") + query
			return target, rule.status
	return None


def with_prefix(target: str, prefix: str) -> str:
	"""``target`` under the language ``prefix`` when it is a path on this host not already under it; an https URL, or
	a path already under the prefix, is unchanged."""
	if not target.startswith("/") or target.startswith("//"):
		return target
	if urlsplit(target).path.strip("/").partition("/")[0] == prefix:
		return target
	rest = target[1:]
	if not rest or rest[0] in "?#":
		return f"/{prefix}{rest}"
	return f"/{prefix}/{rest}"


def language_location(
	rules: Iterable[Rule], path: str, query: str = "", prefix: str = ""
) -> tuple[str, int] | None:
	"""``location``, keeping the request's language ``prefix`` (the URL prefix of the language row the path starts
	with; empty for none). A rule matching the whole path wins, so a rule written for a prefixed path keeps its own
	target. Otherwise the path without its prefix is matched, and a same-host target is sent under the prefix: the
	site's old URLs redirect once for every language, and the visitor stays in theirs."""
	rules = list(rules)
	found = location(rules, path, query)
	if found or not prefix:
		return found
	first, _, rest = path.strip("/").partition("/")
	if first != prefix:
		return None
	found = location(rules, rest, query)
	if not found:
		return None
	target, status = found
	return with_prefix(target, prefix), status
