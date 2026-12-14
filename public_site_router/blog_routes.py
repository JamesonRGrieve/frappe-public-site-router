# SPDX-License-Identifier: AGPL-3.0-or-later
"""The route a Blog Post of a Public Site carries: ``<prefix>/<slug>`` (issue #1).

The blog app links a post as ``/<route>`` in its listing, RSS and sitemap, so a post routed under its site's prefix
is linked at an address the site's hosts serve, and two sites' posts can share a slug."""

from collections.abc import Iterable


def post_slug(route: str, prefixes: Iterable[str]) -> str:
	"""``route`` without a leading site prefix (any site's), so a post moved between sites keeps its slug."""
	route = (route or "").strip("/")
	first, _, rest = route.partition("/")
	return rest if rest and first in set(prefixes) else route


def site_post_route(route: str, prefix: str | None, prefixes: Iterable[str]) -> str:
	"""The route a post routed ``route`` should carry on the site with ``prefix``: ``<prefix>/<slug>``. Idempotent
	(an already prefixed route is unchanged) and re-prefixed when the post moves to another site. A post of no site
	(``prefix`` empty) keeps its route as it is."""
	if not prefix or not route:
		return route
	return f"{prefix}/{post_slug(route, [*prefixes, prefix])}"
