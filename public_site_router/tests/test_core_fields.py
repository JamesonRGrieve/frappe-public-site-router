# SPDX-License-Identifier: AGPL-3.0-or-later
"""core_fields.py against the custom fields the app's after_migrate hooks create, both ways: every declared field is
in a hook's field list on that doctype with a matching fieldtype (and, for a Select or Table, the same options), and
every data field the hooks add to a core doctype is declared. Pure: it parses the modules, so it needs no site.

From frappe-credit 24b137d2's canonical test (FDM ruling 2026-12-14), with this app's differences: the fields come from the
hooks' dicts (WEB_PAGE_VIEW_FIELDS, CRM_LEAD_FIELDS), not a custom_field fixture; Web Page View's `public_site` has
no prefix (it predates rule 6), so every hook field counts, not only prefixed ones; CRM Lead is a soft dependency
(SOFT_DOCTYPES) and so is not declared; and words() splits acronyms (CRMLead), as FDM ruled for CRM doctypes."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
CLASS_PREFIX = "Psr"
HOOK_FIELDS = {
	"site_analytics.py": "WEB_PAGE_VIEW_FIELDS",
	"site_form_answers.py": "CRM_LEAD_FIELDS",
	"site_languages.py": "TRANSLATION_FIELDS",
	"site_editor_companies.py": "USER_PERMISSION_FIELDS",
	"site_animals.py": "LEAD_FIELDS",
	"site_timesheets.py": "TIMESHEET_FIELDS",
}
# Doctypes of apps this app doesn't require: their classes can't be imported where the app is absent.
SOFT_DOCTYPES = {"CRM Lead", "Blog Post", "Timesheet"}
# Layout-only fieldtypes hold no value, so frappe's own generated types leave them out too.
NO_VALUE = {"Section Break", "Column Break", "Tab Break", "HTML", "Heading", "Button", "Fold", "Image"}

type Declared = dict[tuple[str, str], tuple[str, str | None]]
"""(doctype, fieldname) → (fieldtype, options it implies: a Select's choices or a Table's doctype)."""


def words(camel: str) -> str:
	"""A class name as a doctype name: WebPageView → Web Page View, CRMLead → CRM Lead."""
	return " ".join(re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+", camel))


def declared_type(annotation: ast.expr) -> tuple[str, str | None]:
	"""`DF.Link | None` → ("Link", None); `DF.Literal["", "A"]` → ("Select", "\\nA"); `DF.Table[X]` → ("Table", "X")."""
	if isinstance(annotation, ast.BinOp):
		annotation = annotation.left
	options = None
	if isinstance(annotation, ast.Subscript):
		inner = annotation.slice
		if isinstance(inner, ast.Tuple):
			options = "\n".join(str(ast.literal_eval(item)) for item in inner.elts)
		elif isinstance(inner, ast.Name):
			options = words(inner.id)
		else:
			options = str(ast.literal_eval(inner))
		annotation = annotation.value
	assert isinstance(annotation, ast.Attribute), ast.dump(annotation)
	name = annotation.attr
	return ("Select" if name == "Literal" else words(name)), options


def declared() -> Declared:
	tree = ast.parse((APP / "core_fields.py").read_text())
	found: Declared = {}
	for node in ast.walk(tree):
		if isinstance(node, ast.ClassDef):
			(base,) = node.bases
			assert isinstance(base, ast.Name)
			for item in node.body:
				assert isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
				found[(words(base.id), item.target.id)] = declared_type(item.annotation)
	return found


def assignments(tree: ast.Module) -> dict[str, ast.expr]:
	"""Each module-level name and the value assigned to it, annotated or not."""
	found: dict[str, ast.expr] = {}
	for node in tree.body:
		if isinstance(node, ast.Assign):
			found.update({target.id: node.value for target in node.targets if isinstance(target, ast.Name)})
		elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
			found[node.target.id] = node.value
	return found


def hook_fields() -> dict[str, list[dict[str, object]]]:
	"""Doctype → field dicts, from each hook module's literal assignment (read, not imported: they import frappe)."""
	fields: dict[str, list[dict[str, object]]] = {}
	for module, name in HOOK_FIELDS.items():
		assigned = assignments(ast.parse((APP / module).read_text()))
		# Names inside the literal (TABLE_FIELD, ANSWER_DOCTYPE) are resolved from the module's own constants.
		constants = {
			constant: ast.literal_eval(value)
			for constant, value in assigned.items()
			if isinstance(value, ast.Constant)
		}
		source = ast.unparse(assigned[name])
		for constant, text in constants.items():
			source = re.sub(rf"\b{constant}\b", repr(text), source)
		# Two modules may add to one doctype (CRM Lead: form answers and the animal), so their lists are joined.
		parsed: dict[str, list[dict[str, object]]] = ast.literal_eval(source)
		for doctype, rows in parsed.items():
			fields.setdefault(doctype, []).extend(rows)
	return fields


def hooks() -> Declared:
	return {
		(doctype, str(row["fieldname"])): (
			str(row["fieldtype"]),
			str(row.get("options")) if row["fieldtype"] in ("Select", "Table") else None,
		)
		for doctype, rows in hook_fields().items()
		if doctype not in SOFT_DOCTYPES
		for row in rows
		if row["fieldtype"] not in NO_VALUE
	}


class TestCoreFields(unittest.TestCase):
	def test_declared_fields_match_the_hooks(self) -> None:
		self.assertEqual(declared(), hooks())

	def test_every_hook_field_carries_the_apps_module(self) -> None:
		# Uninstall removes only the fields tagged with the app's module (the gate's FIELDS_WITHOUT_MODULE).
		untagged = [
			(doctype, row["fieldname"])
			for doctype, rows in hook_fields().items()
			for row in rows
			if row.get("module") != "Public Site Router"
		]
		self.assertEqual(untagged, [])

	def test_soft_doctypes_are_still_created_by_a_hook(self) -> None:
		self.assertLessEqual(SOFT_DOCTYPES, set(hook_fields()))

	def test_the_classes_exist_only_for_the_type_checker(self) -> None:
		from public_site_router import core_fields

		self.assertFalse([name for name in vars(core_fields) if name.startswith(CLASS_PREFIX)])

	def test_annotation_forms(self) -> None:
		self.assertEqual(words("PurchaseInvoiceItem"), "Purchase Invoice Item")
		self.assertEqual(words("CRMLead"), "CRM Lead")
		self.assertEqual(declared_type(ast.parse("DF.Link | None", mode="eval").body), ("Link", None))
		self.assertEqual(
			declared_type(ast.parse('DF.Literal["", "A", "B"]', mode="eval").body), ("Select", "\nA\nB")
		)
		self.assertEqual(declared_type(ast.parse('DF.Literal["A"]', mode="eval").body), ("Select", "A"))
		self.assertEqual(
			declared_type(ast.parse("DF.Table[SiteFormAnswer]", mode="eval").body),
			("Table", "Site Form Answer"),
		)
		self.assertEqual(
			declared_type(ast.parse("DF.SmallText | None", mode="eval").body), ("Small Text", None)
		)
