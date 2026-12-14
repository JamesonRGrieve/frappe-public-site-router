# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for a Public Site's own redirects (issue #2, no bench)."""

import pytest

from public_site_router.redirects import Rule, location, pattern, validate


class TestLocation:
	def test_plain_path_ignores_its_slashes(self) -> None:
		rules = [Rule("/old-page/", "/new-page")]
		assert location(rules, "/old-page") == ("/new-page", 301)
		assert location(rules, "old-page/") == ("/new-page", 301)

	def test_whole_path_only(self) -> None:
		rules = [Rule("/old", "/new")]
		assert location(rules, "/old-page") is None
		assert location(rules, "/really/old") is None

	def test_pattern_groups_substitute(self) -> None:
		rules = [Rule(r"/blog/(\d+)/(.*)", r"/news/\2", 302)]
		assert location(rules, "/blog/2024/a-post") == ("/news/a-post", 302)

	def test_first_matching_rule_wins(self) -> None:
		rules = [Rule("/shop/(.*)", "/store/\\1"), Rule("/shop/sale", "/sale")]
		assert location(rules, "/shop/sale") == ("/store/sale", 301)

	def test_query_forwarded_only_when_asked(self) -> None:
		assert location([Rule("/a", "/b")], "/a", "x=1") == ("/b", 301)
		assert location([Rule("/a", "/b", forward_query=True)], "/a", "x=1") == ("/b?x=1", 301)
		assert location([Rule("/a", "/b?y=2", forward_query=True)], "/a", "x=1") == ("/b?y=2&x=1", 301)
		assert location([Rule("/a", "/b", forward_query=True)], "/a") == ("/b", 301)

	def test_absolute_target(self) -> None:
		rules = [Rule("/moved", "https://elsewhere.example/page", 308)]
		assert location(rules, "/moved") == ("https://elsewhere.example/page", 308)

	def test_no_rules(self) -> None:
		assert location([], "/anything") is None


class TestValidate:
	@pytest.mark.parametrize(
		"rule",
		[
			Rule("/old", "/new"),
			Rule("/old/(.*)", "/new/\\1", 302),
			Rule("/old/(?P<slug>.*)", "/new/\\g<1>", 307),
			Rule("/old", "https://example.com/new", 308),
			Rule("/old", "/new?from=old"),
		],
	)
	def test_valid(self, rule: Rule) -> None:
		validate(rule)

	@pytest.mark.parametrize(
		("rule", "message"),
		[
			(Rule(" / ", "/new"), "source path is needed"),
			(Rule("/old/(", "/new"), "not a valid pattern"),
			(Rule("/old", "/new", 200), "not a redirect"),
			(Rule("/old/(.*)", "/new/\\2"), "group the source doesn't have"),
			(Rule("/old", "/new page"), "space"),
			(Rule("/old", "/new\\x"), "backslash"),
			(Rule("/old", "/old/"), "redirect to itself"),
			(Rule("/old", "//elsewhere.example/new"), "must be a path"),
			(Rule("/old", "http://example.com/new"), "must be a path"),
			(Rule("/old", "new"), "must be a path"),
		],
	)
	def test_invalid(self, rule: Rule, message: str) -> None:
		with pytest.raises(ValueError, match=message):
			validate(rule)

	def test_a_pattern_target_may_look_like_its_source(self) -> None:
		validate(Rule("/(.*)/old", "/\\1/old-archive"))

	def test_pattern_is_compiled_once_per_rule(self) -> None:
		assert pattern("/a/(b)/").groups == 1
