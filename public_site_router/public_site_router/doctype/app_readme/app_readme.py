# SPDX-License-Identifier: AGPL-3.0-or-later
import frappe
from frappe import _
from frappe.model.document import Document

from public_site_router import app_readmes, readme


class AppReadme(Document):
	def before_naming(self):
		self.app = (self.app or "").strip().lower()

	def validate(self):
		self.app = (self.app or "").strip().lower()
		if not readme.valid_app(self.app):
			frappe.throw(_("App must be one URL segment of lowercase letters, digits, - and _."))
		self.title = (self.title or "").strip()
		self.tagline = (self.tagline or "").strip()
		try:
			self.repo_url = readme.repo_base(self.repo_url)
		except ValueError:
			frappe.throw(
				_("Repository must be a repository on {0}, e.g. {0}Zephyrex/frappe-licensing.").format(
					readme.FORGE
				)
			)

	def on_update(self):
		# A new repository (or a first save) is fetched right away instead of at the next hourly run.
		if self.enabled and (not self.html or self.has_value_changed("repo_url")):
			app_readmes.queue_refresh(self.name)
