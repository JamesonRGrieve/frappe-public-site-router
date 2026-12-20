# SPDX-License-Identifier: AGPL-3.0-or-later
"""languages.py (issue #4): which of a site's languages a request is in, by host or URL prefix, and the checks on a
site's language rows. Pure: no site needed."""

import unittest

from public_site_router import languages

EN: dict[str, object] = {"language": "en", "is_default": 1, "url_prefix": None, "domain": None}
FR: dict[str, object] = {"language": "fr", "is_default": 0, "url_prefix": "fr", "domain": None}
DE: dict[str, object] = {"language": "de", "is_default": 0, "url_prefix": None, "domain": "de.example.com"}
ROWS = [EN, FR, DE]


class TestPick(unittest.TestCase):
	def test_the_default(self) -> None:
		self.assertIs(languages.default_row(ROWS), EN)
		self.assertIsNone(languages.default_row([FR]))

	def test_by_host(self) -> None:
		self.assertIs(languages.host_row(ROWS, "de.example.com"), DE)
		self.assertIsNone(languages.host_row(ROWS, "example.com"))
		self.assertIsNone(languages.host_row(ROWS, ""))

	def test_by_prefix(self) -> None:
		self.assertEqual(languages.prefix_row(ROWS, "fr/about/team"), (FR, "about/team"))
		self.assertEqual(languages.prefix_row(ROWS, "fr"), (FR, ""))
		self.assertEqual(languages.prefix_row(ROWS, "/fr/"), (FR, ""))
		self.assertEqual(languages.prefix_row(ROWS, "french/about"), (None, "french/about"))
		self.assertEqual(languages.prefix_row(ROWS, ""), (None, ""))


class TestProblems(unittest.TestCase):
	def check(self, rows: list[dict[str, object]], expected: str) -> None:
		found = languages.problems(rows, ["example.com", "de.example.com"], ["example-com"])
		self.assertTrue(any(expected in problem for problem in found), found)

	def test_good_rows(self) -> None:
		self.assertEqual(languages.problems(ROWS, ["example.com", "de.example.com"], ["example-com"]), [])
		self.assertEqual(languages.problems([], [], []), [])

	def test_one_default(self) -> None:
		self.check([FR], "Exactly one")
		self.check([EN, {**EN, "language": "es"}], "Exactly one")

	def test_no_repeats(self) -> None:
		self.check([EN, FR, {**FR, "url_prefix": "fr2"}], "listed twice")
		self.check([EN, FR, {**FR, "language": "es"}], "used twice")
		self.check([EN, DE, {**DE, "language": "es"}], "two languages")

	def test_prefixes_and_domains(self) -> None:
		self.check([EN, {**FR, "url_prefix": "Fr"}], "one segment")
		self.check([EN, {**FR, "url_prefix": "example-com"}], "route prefix")
		self.check([EN, {**DE, "domain": "other.example"}], "not one of")
		self.check([{**EN, "url_prefix": "en"}], "default language has no")
		self.check([EN, {**FR, "url_prefix": None}], "needs a URL prefix")
