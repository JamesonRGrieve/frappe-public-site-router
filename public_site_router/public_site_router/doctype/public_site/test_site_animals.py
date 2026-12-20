# SPDX-License-Identifier: AGPL-3.0-or-later
"""Available animals and litters on a breeder's site (site_animals). The gate's bench has neither frappe-farm nor
Frappe CRM nor frappe-work-evidence, so their records are stood in for at frappe's read and insert calls: what is
tested is which animals, photos and clearances a site shows, and the lead an inquiry makes."""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from public_site_router import site_animals

COMPANY = "_Test Breeder"
SITE: frappe._dict[str, object] = frappe._dict(name="_Test Breeder Site", company=COMPANY, domains=[])
EVERY_APP = ["frappe", "erpnext", "farm", "crm"]
EVERY_FIELD = {"we_client_visible", site_animals.ANIMAL_FIELD, "public_site", "psr_form_answers"}


def animal(name: str, litter: str = "", birth_date: str = "2026-10-01") -> frappe._dict[str, object]:
	return frappe._dict(
		name=name,
		fm_species="Dog",
		fm_breed="Border Collie",
		fm_sex="Female",
		fm_birth_date=birth_date,
		fm_dam="DAM-1",
		fm_sire="SIRE-1",
		batch_no=litter,
	)


def genotype(
	kind: str, locus: str = "", status: str = "", clearance: str = "", grade: str = "", expires_on: str = ""
) -> frappe._dict[str, object]:
	return frappe._dict(
		kind=kind, locus=locus, status=status, clearance=clearance, grade=grade, expires_on=expires_on
	)


class Meta:
	def __init__(self, fields: set[str]) -> None:
		self.fields = fields

	def has_field(self, fieldname: str) -> bool:
		return fieldname in self.fields


class Farm:
	"""The records frappe-farm, work-evidence and the site's files would hold."""

	def __init__(self) -> None:
		self.animals: list[frappe._dict[str, object]] = [
			animal("PUP-1", litter="LIT-1"),
			animal("PUP-2", birth_date="2026-09-01"),
		]
		self.files: dict[str, list[frappe._dict[str, object]]] = {
			"PUP-1": [
				frappe._dict(name="F-1", file_name="pup.jpg"),
				frappe._dict(name="F-2", file_name="walk.mp4"),
				frappe._dict(name="F-3", file_name="pup.png"),
			]
		}
		self.file: frappe._dict[str, object] | None = frappe._dict(
			file_name="pup.jpg", file_url="/private/files/pup.jpg", is_private=1
		)
		self.genotypes: list[frappe._dict[str, object]] = [
			genotype("Clearance", clearance="OFA Hips", grade="Good", expires_on="2028-01-01"),
			genotype("Genotype", locus="MDR1", status="Clear"),
		]
		self.queries: list[tuple[str, object]] = []

	def get_all(
		self, doctype: str, filters: dict[str, object] | None = None, **_kwargs: object
	) -> list[frappe._dict[str, object]]:
		self.queries.append((doctype, filters))
		filters = filters or {}
		if doctype == site_animals.SERIAL_NO:
			return self.animals
		if doctype == "File":
			return self.files.get(str(filters.get("attached_to_name")), [])
		return self.genotypes

	def get_value(
		self, doctype: str, filters: dict[str, object] | str, _fields: object = None, as_dict: bool = False
	) -> frappe._dict[str, object] | None:
		self.queries.append((doctype, filters))
		if isinstance(filters, str):
			return self.file
		wanted = filters.get("name")
		return next((row for row in self.animals if row["name"] == wanted), None)


class TestSiteAnimals(FrappeTestCase):
	"""The animals, genotypes and files a site publishes, against an in-memory Farm."""

	def setUp(self) -> None:
		self.farm: Farm = Farm()
		self.form_dict: frappe._dict[str, object] = frappe.local.form_dict
		frappe.local.form_dict = frappe._dict()
		frappe.local.request = None

	def tearDown(self) -> None:
		frappe.local.form_dict = self.form_dict

	def on_site(
		self,
		site: frappe._dict[str, object] | None = SITE,
		apps: list[str] | None = None,
		fields: set[str] | None = None,
	) -> ExitStack:
		stack = ExitStack()
		stack.enter_context(patch.object(site_animals, "get_request_site", return_value=site))
		installed = EVERY_APP if apps is None else apps
		stack.enter_context(patch.object(frappe, "get_installed_apps", return_value=installed))
		stack.enter_context(patch.object(frappe, "get_all", side_effect=self.farm.get_all))
		stack.enter_context(patch.object(frappe.db, "get_value", side_effect=self.farm.get_value))
		meta = Meta(EVERY_FIELD if fields is None else fields)
		stack.enter_context(patch.object(frappe, "get_meta", return_value=meta))
		return stack

	def test_the_lead_field_is_added_only_with_crm_and_farm(self) -> None:
		with self.on_site(), patch.object(site_animals, "create_custom_fields") as create:
			self.assertTrue(site_animals.ensure_custom_fields())
		create.assert_called_once_with(site_animals.LEAD_FIELDS, update=True)
		for apps in (["frappe", "crm"], ["frappe", "farm"]):
			with self.on_site(apps=apps), patch.object(site_animals, "create_custom_fields") as create:
				self.assertFalse(site_animals.ensure_custom_fields())
			create.assert_not_called()

	def test_the_pages_are_a_404_without_farm_a_site_or_its_company(self) -> None:
		no_company: frappe._dict[str, object] = frappe._dict(name="x", company="")
		for site, apps in ((SITE, ["frappe", "crm"]), (None, None), (no_company, None)):
			with self.on_site(site=site, apps=apps), self.assertRaises(frappe.PageDoesNotExistError):
				site_animals.available_animals()

	def test_the_listing_shows_the_companys_available_animals_with_their_first_photo(self) -> None:
		with self.on_site():
			found = site_animals.available_animals("/animals")
		wanted = {"fm_available": 1, "status": "Active", "company": COMPANY}
		self.assertEqual(self.farm.queries[0], ("Serial No", wanted))
		first, second = found
		self.assertEqual(first["url"], "/animals/PUP-1")
		self.assertEqual(first["photo"], site_animals.photo_url("PUP-1", "F-1"))
		self.assertEqual(
			(first["breed"], first["sex"], first["litter"]), ("Border Collie", "Female", "LIT-1")
		)
		self.assertEqual(second["photo"], "")

	def test_photos_are_the_client_visible_photos_only(self) -> None:
		with self.on_site():
			site_animals.available_animals()
		files = [filters for doctype, filters in self.farm.queries if doctype == "File"]
		wanted = {"attached_to_doctype": "Serial No", "attached_to_name": "PUP-1", "is_folder": 0}
		self.assertEqual(files[0], {**wanted, "we_client_visible": 1})

	def test_without_work_evidence_an_animal_has_no_photos(self) -> None:
		with self.on_site(fields=set()):
			found = site_animals.available_animals()
		self.assertEqual([row["photo"] for row in found], ["", ""])

	def test_litters_group_the_available_animals(self) -> None:
		with self.on_site():
			litters = site_animals.available_litters("/animals")
		self.assertEqual([(row["litter"], len(row["animals"])) for row in litters], [("LIT-1", 1)])

	def test_the_detail_page_shows_photos_and_clearances(self) -> None:
		frappe.local.form_dict = frappe._dict(animal="PUP-1")
		with self.on_site():
			shown = site_animals.available_animal()
		self.assertEqual(shown["name"], "PUP-1")
		self.assertEqual(
			shown["photos"], [site_animals.photo_url("PUP-1", "F-1"), site_animals.photo_url("PUP-1", "F-3")]
		)
		self.assertEqual(
			shown["clearances"],
			[
				{"test": "OFA Hips", "result": "Good", "expires_on": "2028-01-01"},
				{"test": "MDR1", "result": "Clear", "expires_on": ""},
			],
		)

	def test_an_animal_not_available_on_the_site_is_a_404(self) -> None:
		for name in ("", "a/b", "PUP-9"):
			frappe.local.form_dict = frappe._dict(animal=name)
			with self.on_site(), self.assertRaises(frappe.PageDoesNotExistError):
				site_animals.available_animal()

	def test_a_private_photo_is_sent_and_a_public_one_redirected(self) -> None:
		with self.on_site(), patch("frappe.utils.response.send_private_file", return_value="sent") as send:
			self.assertEqual(site_animals.photo("PUP-1", "F-1"), "sent")
		send.assert_called_once_with("/files/pup.jpg", filename="pup.jpg")
		self.farm.file = frappe._dict(file_name="pup.jpg", file_url="/files/pup.jpg", is_private=0)
		with self.on_site():
			response = site_animals.photo("PUP-1", "F-1")
		self.assertEqual((response.status_code, response.headers["Location"]), (302, "/files/pup.jpg"))

	def test_only_a_listed_photo_is_served(self) -> None:
		for file in ("F-2", "F-9"):
			with self.on_site(), self.assertRaises(frappe.PageDoesNotExistError):
				site_animals.photo("PUP-1", file)
		self.farm.file = None
		with self.on_site(), self.assertRaises(frappe.PageDoesNotExistError):
			site_animals.photo("PUP-1", "F-1")

	def inquire(self, fields: set[str] | None = None, **values: str) -> tuple[str, MagicMock]:
		lead = MagicMock()
		lead.name = "CRM-LEAD-1"
		form = {"animal": "PUP-1", "full_name": "Ann Lee Smith", "email": "ann@example.org", **values}
		with self.on_site(fields=fields), patch.object(frappe, "new_doc", return_value=lead) as new_doc:
			name = site_animals.inquire(**form)
		new_doc.assert_called_once_with("CRM Lead")
		return name, lead

	def test_an_inquiry_is_a_lead_naming_the_animal(self) -> None:
		name, lead = self.inquire(phone="555-0100", message="x" * 3000, page="/animals/PUP-1")
		self.assertEqual(name, "CRM-LEAD-1")
		lead.update.assert_called_once_with(
			{
				"first_name": "Ann",
				"last_name": "Lee Smith",
				"email": "ann@example.org",
				"mobile_no": "555-0100",
				"source": "Website",
			}
		)
		lead.set.assert_any_call(site_animals.ANIMAL_FIELD, "PUP-1")
		lead.set.assert_any_call("public_site", SITE["name"])
		answers = [call.args[1] for call in lead.append.call_args_list]
		self.assertEqual([row["question"] for row in answers], ["Animal", "Breed", "Message"])
		self.assertEqual(len(answers[2]["answer"]), site_animals.MAX_TEXT)
		sources = {(row["form"], row["page"]) for row in answers}
		self.assertEqual(sources, {("Animal inquiry", "/animals/PUP-1")})
		self.assertTrue(lead.flags.ignore_permissions)
		lead.insert.assert_called_once_with()

	def test_a_lead_without_the_optional_fields_is_still_made(self) -> None:
		_name, lead = self.inquire(fields=set())
		lead.set.assert_not_called()
		lead.append.assert_not_called()
		_name, lead = self.inquire(fields={"psr_form_answers"})
		questions = [call.args[1]["question"] for call in lead.append.call_args_list]
		self.assertEqual(questions, ["Animal", "Breed"])

	def test_an_inquiry_needs_a_name_and_a_valid_email(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			self.inquire(full_name=" ")
		with self.assertRaises(frappe.ValidationError):
			self.inquire(email="not-an-address")

	def test_an_inquiry_is_refused_without_crm(self) -> None:
		with self.on_site(apps=["frappe", "farm"]), self.assertRaises(frappe.PageDoesNotExistError):
			site_animals.inquire("PUP-1", "Ann", "ann@example.org")
