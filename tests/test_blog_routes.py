# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for a site's Blog Post routes (issue #1, no bench)."""

import pytest

from public_site_router.blog_routes import post_slug, site_post_route

PREFIXES = ["zx", "3sh"]


@pytest.mark.parametrize(
	("route", "slug"),
	[
		("guide", "guide"),
		("3sh/guide", "guide"),
		("/zx/guide/", "guide"),
		("blog/hub/guide", "blog/hub/guide"),
		("zx", "zx"),
		("", ""),
	],
)
def test_slug_drops_only_a_site_prefix(route: str, slug: str) -> None:
	assert post_slug(route, PREFIXES) == slug


def test_prefix_is_applied() -> None:
	assert site_post_route("guide", "3sh", PREFIXES) == "3sh/guide"


def test_applying_twice_is_a_no_op() -> None:
	once = site_post_route("guide", "3sh", PREFIXES)
	assert site_post_route(once, "3sh", PREFIXES) == once


def test_change_of_site_re_prefixes() -> None:
	assert site_post_route("zx/guide", "3sh", PREFIXES) == "3sh/guide"


def test_a_new_sites_own_prefix_counts_even_before_it_is_listed() -> None:
	assert site_post_route("new/guide", "new", PREFIXES) == "new/guide"


@pytest.mark.parametrize("prefix", [None, ""])
def test_post_of_no_site_is_untouched(prefix: str | None) -> None:
	assert site_post_route("zx/guide", prefix, PREFIXES) == "zx/guide"


def test_empty_route_is_left_for_the_blog_app() -> None:
	assert site_post_route("", "3sh", PREFIXES) == ""
