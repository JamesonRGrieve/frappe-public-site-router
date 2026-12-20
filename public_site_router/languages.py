# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of a Public Site's languages a request is in (issue #4). Pure: a row is anything read with ``get`` (a mapping,
or a Public Site Language row: documents aren't subscriptable) with ``language``, ``is_default``, ``url_prefix`` and
``domain``; the host is normalised.

A row's domain serves only that language; otherwise a path starting with a row's URL prefix is in that language
(the prefix taken off); otherwise the default row's. ``address`` is a page's address in a language and
``alternates`` its hreflang links (x-default included). ``site_languages`` and ``site_seo`` apply them."""

import re
from collections.abc import Callable, Sequence
from typing import Protocol

PREFIX_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class Row(Protocol):
	"""A language row: a mapping or a Public Site Language document, read only with ``get``."""

	def get(self, key: str, /) -> object: ...


def default_row(rows: Sequence[Row]) -> Row | None:
	return next((row for row in rows if row.get("is_default")), None)


def host_row(rows: Sequence[Row], host: str) -> Row | None:
	"""The row whose domain is ``host``, or None."""
	return next((row for row in rows if host and row.get("domain") == host), None)


def prefix_row(rows: Sequence[Row], path: str) -> tuple[Row | None, str]:
	"""The row whose URL prefix is ``path``'s first segment, with the rest of the path; else (None, ``path``)."""
	first, _, rest = path.strip("/").partition("/")
	row = next((row for row in rows if row.get("url_prefix") and row.get("url_prefix") == first), None)
	return (row, rest) if row else (None, path)


def address(row: Row, site_host: str, path: str) -> tuple[str, str]:
	"""``(host, path)`` a page at clean ``path`` has in ``row``'s language: on the row's domain, else on the site's
	host under the row's prefix (none for the default)."""
	prefix = str(row.get("url_prefix") or "")
	path = path.strip("/")
	if row.get("domain"):
		return str(row.get("domain")), path
	return site_host, "/".join(part for part in (prefix, path) if part)


def alternates(
	versions: Sequence[Row], site_host: str, path: str, url: Callable[[str, str], str]
) -> list[tuple[str, str]]:
	"""``(hreflang, URL)`` for each language version of the page at clean ``path`` (``versions``: the rows that have
	one, the default among them), then ``x-default`` = the default's; none when the page has only one version. ``url``
	makes a URL of ``(host, path)`` (``seo.page_url``)."""
	if len(versions) <= 1:
		return []
	links = [(str(row.get("language")), url(*address(row, site_host, path))) for row in versions]
	default = default_row(versions)
	if default:
		links.append(("x-default", url(*address(default, site_host, path))))
	return links


def problems(rows: Sequence[Row], domains: Sequence[str], route_prefixes: Sequence[str]) -> list[str]:
	"""What makes a site's language rows unservable (empty when they are fine)."""
	if not rows:
		return []
	found: list[str] = []
	if sum(1 for row in rows if row.get("is_default")) != 1:
		found.append("Exactly one language must be the default.")
	languages = [row.get("language") for row in rows]
	if len(languages) != len(set(languages)):
		found.append("A language is listed twice.")
	prefixes = [str(row.get("url_prefix")) for row in rows if row.get("url_prefix")]
	if len(prefixes) != len(set(prefixes)):
		found.append("A URL prefix is used twice.")
	for prefix in prefixes:
		if not PREFIX_PATTERN.match(prefix):
			found.append(f"URL prefix {prefix} must be one segment of lowercase letters, digits and dashes.")
		if prefix in route_prefixes:
			found.append(f"URL prefix {prefix} is a site's route prefix.")
	hosts = [str(row.get("domain")) for row in rows if row.get("domain")]
	if len(hosts) != len(set(hosts)):
		found.append("A domain serves two languages.")
	found += [f"Domain {host} is not one of the site's domains." for host in hosts if host not in domains]
	default_has_address = (
		"The default language has no URL prefix or domain: its pages are at their own paths."
	)
	for row in rows:
		if row.get("is_default") and (row.get("url_prefix") or row.get("domain")):
			found.append(default_has_address)
		if not row.get("is_default") and not (row.get("url_prefix") or row.get("domain")):
			found.append(f"Language {row.get('language')} needs a URL prefix or a domain.")
	return found
