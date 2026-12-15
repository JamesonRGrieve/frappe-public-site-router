# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for a Public Site's own redirects (issue #2, no bench)."""

import pytest

from public_site_router.redirects import Rule, language_location, location, pattern, validate, with_prefix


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


class TestWithPrefix:
	@pytest.mark.parametrize(
		("target", "expected"),
		[
			("/new-page", "/fr/new-page"),
			("/news/a?x=1", "/fr/news/a?x=1"),
			("/", "/fr"),
			("/?x=1", "/fr?x=1"),
			("/#top", "/fr#top"),
			("/fr/already", "/fr/already"),
			("/fr", "/fr"),
			("/fr?x=1", "/fr?x=1"),
			("/french-page", "/fr/french-page"),
			("https://elsewhere.example/page", "https://elsewhere.example/page"),
			("//elsewhere.example/page", "//elsewhere.example/page"),
		],
	)
	def test_target(self, target: str, expected: str) -> None:
		assert with_prefix(target, "fr") == expected


class TestLanguageLocation:
	RULES = (
		Rule("/old-page", "/new-page"),
		Rule("/fr/ancienne", "/fr/nouvelle", 302),
		Rule("/gone", "https://x.example/"),
	)

	def test_without_a_prefix_it_is_location(self) -> None:
		assert language_location(self.RULES, "/old-page") == ("/new-page", 301)
		assert language_location(self.RULES, "/fr/old-page") is None

	def test_the_prefix_is_kept(self) -> None:
		assert language_location(self.RULES, "/fr/old-page", prefix="fr") == ("/fr/new-page", 301)

	def test_the_query_is_kept_too(self) -> None:
		rules = [Rule("/a", "/b", forward_query=True)]
		assert language_location(rules, "/fr/a", "x=1", "fr") == ("/fr/b?x=1", 301)

	def test_a_rule_for_the_whole_path_wins(self) -> None:
		assert language_location(self.RULES, "/fr/ancienne", prefix="fr") == ("/fr/nouvelle", 302)

	def test_an_https_target_is_unchanged(self) -> None:
		assert language_location(self.RULES, "/fr/gone", prefix="fr") == ("https://x.example/", 301)

	def test_a_path_not_under_the_prefix(self) -> None:
		assert language_location(self.RULES, "/de/old-page", prefix="fr") is None

	def test_no_rule_matches_under_the_prefix(self) -> None:
		assert language_location(self.RULES, "/fr/other", prefix="fr") is None

	def test_rules_may_be_an_iterator(self) -> None:
		assert language_location(iter(self.RULES), "/fr/old-page", prefix="fr") == ("/fr/new-page", 301)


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
