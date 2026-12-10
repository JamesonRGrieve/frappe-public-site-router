# SPDX-License-Identifier: AGPL-3.0-or-later
from frappe.model.document import Document


class SiteFormAnswer(Document):
	"""One answer a visitor gave on a Public Site form: a row of the record the form created (a CRM Lead)."""
