# SPDX-License-Identifier: AGPL-3.0-or-later
from frappe.model.document import Document


class SiteFormAnswer(Document):
	"""One answer a visitor gave on a Public Site form: a row of the record the form created (a CRM Lead)."""

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		answer: DF.SmallText | None
		form: DF.Data | None
		page: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		question: DF.Data | None
	# end: auto-generated types
