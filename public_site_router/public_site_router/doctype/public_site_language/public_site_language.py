# SPDX-License-Identifier: AGPL-3.0-or-later
"""A language a Public Site is served in (issue #4; ``site_languages``)."""

from frappe.model.document import Document


class PublicSiteLanguage(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		domain: DF.Data | None
		is_default: DF.Check
		language: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		price_list: DF.Data | None
		url_prefix: DF.Data | None
	# end: auto-generated types
