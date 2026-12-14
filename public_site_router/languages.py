# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of a Public Site's languages a request is in (issue #4). Pure: rows are plain mappings with ``language``,
``is_default``, ``url_prefix`` and ``domain`` (the Public Site Language rows), the host is normalised.

A row's domain serves only that language; otherwise a path starting with a row's URL prefix is in that language
(the prefix taken off); otherwise the default row's. ``site_languages`` applies it."""

import re
from collections.abc import Mapping, Sequence

PREFIX_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")

type Row = Mapping[str, object]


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


def problems(rows: Sequence[Row], domains: Sequence[str], route_prefixes: Sequence[str]) -> list[str]:
	"""What makes a site's language rows unservable (empty when they are fine)."""
	if not rows:
		return []
	found = []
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
	default_has_address = "The default language has no URL prefix or domain: its pages are at their own paths."
	for row in rows:
		if row.get("is_default") and (row.get("url_prefix") or row.get("domain")):
			found.append(default_has_address)
		if not row.get("is_default") and not (row.get("url_prefix") or row.get("domain")):
			found.append(f"Language {row.get('language')} needs a URL prefix or a domain.")
	return found
