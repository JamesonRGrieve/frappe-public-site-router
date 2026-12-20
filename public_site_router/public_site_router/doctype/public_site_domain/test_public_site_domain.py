# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public Site Domain's shape and schema check. Its behaviour (normalising hosts, one site per host) is tested in
public_site/test_public_site_validation.py."""

from typing import TYPE_CHECKING, cast

import frappe
from frappe.tests import IntegrationTestCase
from public_site_router.tests import schema

if TYPE_CHECKING:
	from frappe.core.doctype.docfield.docfield import DocField


class TestPublicSiteDomainSchema(schema.SchemaCase):
	DOCTYPE = "Public Site Domain"


class TestPublicSiteDomain(IntegrationTestCase):
	def test_child_row_of_public_site_holding_one_required_host(self) -> None:
		meta = frappe.get_meta("Public Site Domain")
		self.assertTrue(meta.istable)
		(field,) = (field for field in meta.fields if field.fieldname == "domain")
		self.assertEqual((field.fieldtype, field.reqd), ("Data", 1))
		parent: DocField = cast("DocField", frappe.get_meta("Public Site").get_field("domains"))
		self.assertEqual((parent.fieldtype, parent.options, parent.reqd), ("Table", "Public Site Domain", 1))
