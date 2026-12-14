# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Site Editor's Company User Permissions: granted for each of their sites' companies, removed once no site of that
company lists them, and a permission granted by hand never touched. Pure: no site needed."""

import unittest

from public_site_router import editor_companies


class TestChanges(unittest.TestCase):
	def test_a_new_editor_is_granted_their_sites_company(self) -> None:
		grant, revoke = editor_companies.changes([("ed@x", "Acme")], [], [])
		self.assertEqual((grant, revoke), ({("ed@x", "Acme")}, set()))

	def test_an_unassigned_editor_loses_only_the_marked_permission(self) -> None:
		grant, revoke = editor_companies.changes([], [("ed@x", "Acme")], [("ed@x", "Other")])
		self.assertEqual((grant, revoke), (set(), {("ed@x", "Acme")}))

	def test_a_permission_granted_by_hand_gets_no_second_one(self) -> None:
		self.assertEqual(editor_companies.changes([("ed@x", "Acme")], [], [("ed@x", "Acme")]), (set(), set()))

	def test_an_editor_of_two_sites_of_one_company_keeps_it(self) -> None:
		wanted = [("ed@x", "Acme"), ("ed@x", "Acme")]
		self.assertEqual(editor_companies.changes(wanted, [("ed@x", "Acme")], []), (set(), set()))
