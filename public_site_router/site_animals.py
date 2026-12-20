# SPDX-License-Identifier: AGPL-3.0-or-later
"""Available animals and litters on a breeder's public site (pure rules in ``animals``).

The animals are frappe-farm's: a Serial No with ``fm_available`` set, of the site's company, still Active. A litter is
the Batch its animals were born into. Their photos are frappe-work-evidence captures on the Serial No marked for the
client (``we_client_visible``), photos only. This app requires neither: without farm, or on a site with no company,
the Jinja methods are a 404 and the inquiry is refused; without work-evidence an animal has no photos.

The pages are Builder Pages (or Web Pages) whose HTML calls the Jinja methods: ``available_animals(base)`` and
``available_litters(base)`` for the listing (``base`` is the detail page's path without its last segment, e.g.
``/animals``), and ``available_animal()`` on a dynamic route (e.g. ``<prefix>/animals/:animal``) for one animal.
``photo`` serves a listed photo to anyone; ``inquire`` turns the detail page's form into a CRM Lead naming the
animal."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr, validate_email_address
from public_site_router import animals, site_form_answers, site_forms
from public_site_router.router import get_request_site

if TYPE_CHECKING:
	from werkzeug.wrappers import Response

	from frappe.database.database import Row
	from frappe.model.document import Document
	from public_site_router.router import PublicSite

SERIAL_NO = "Serial No"
GENOTYPE = "Animal Genotype"
LEAD = "CRM Lead"
FORM = "Animal inquiry"
ANIMAL_FIELD = "psr_animal"
PHOTOS_PER_MINUTE = 600
INQUIRIES_PER_HOUR = 10
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
MAX_TEXT = 2000
ANIMAL_FIELDS = [
	"name",
	"fm_species",
	"fm_breed",
	"fm_sex",
	"fm_birth_date",
	"fm_dam",
	"fm_sire",
	"batch_no",
]
LEAD_FIELDS: dict[str | tuple[str, ...], list[dict[str, object]]] = {
	LEAD: [
		{
			"fieldname": ANIMAL_FIELD,
			"fieldtype": "Link",
			"options": SERIAL_NO,
			"label": "Animal",
			"read_only": 1,
			"insert_after": "psr_form_answers",
			"description": "The available animal a public site's inquiry asked about.",
			"module": "Public Site Router",
		}
	]
}


def farm_installed() -> bool:
	return "farm" in frappe.get_installed_apps()


def ensure_custom_fields() -> bool:
	"""after_migrate hook: CRM Lead's Animal link, only where both Frappe CRM and frappe-farm are (idempotent)."""
	if not (site_form_answers.crm_installed() and farm_installed()):
		return False
	create_custom_fields(LEAD_FIELDS, update=True)
	return True


def _site() -> PublicSite:
	"""The request's Public Site; a 404 off a site host, on a site without a company, or without frappe-farm."""
	site = get_request_site()
	if not site or not site.get("company") or not farm_installed():
		raise frappe.PageDoesNotExistError
	return site


def _filters(site: Document) -> dict[str, object]:
	"""An animal the site shows: available, still Active, of the site's company."""
	return {"fm_available": 1, "status": "Active", "company": cstr(site.get("company"))}


def _photos(name: str) -> list[str]:
	"""The animal's client-visible photos (File names), oldest first; none without frappe-work-evidence."""
	if not frappe.get_meta("File").has_field("we_client_visible"):
		return []
	rows = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": SERIAL_NO,
			"attached_to_name": name,
			"is_folder": 0,
			"we_client_visible": 1,
		},
		fields=["name", "file_name"],
		order_by="creation asc",
	)
	return [cstr(row["name"]) for row in rows if animals.is_photo(cstr(row["file_name"]))]


def photo_url(animal: str, file: str) -> str:
	query = urlencode({"animal": animal, "file": file})
	return f"/api/method/public_site_router.site_animals.photo?{query}"


def _animal(row: Row, base: str) -> animals.Animal:
	name = cstr(row["name"])
	photos = _photos(name)
	return animals.Animal(
		name=name,
		species=cstr(row["fm_species"]),
		breed=cstr(row["fm_breed"]),
		sex=cstr(row["fm_sex"]),
		birth_date=cstr(row["fm_birth_date"]),
		dam=cstr(row["fm_dam"]),
		sire=cstr(row["fm_sire"]),
		litter=cstr(row["batch_no"]),
		url=animals.detail_url(base, name),
		photo=photo_url(name, photos[0]) if photos else "",
	)


def available_animals(base: str = "/animals") -> list[animals.Animal]:
	"""Jinja method: the site's available animals, youngest first, each with its page's address under ``base``."""
	rows = frappe.get_all(
		SERIAL_NO, filters=_filters(_site()), fields=ANIMAL_FIELDS, order_by="fm_birth_date desc, name asc"
	)
	return [_animal(row, base) for row in rows]


def available_litters(base: str = "/animals") -> list[animals.Litter]:
	"""Jinja method: the litters among the site's available animals."""
	return animals.litters(available_animals(base))


def _available(name: str) -> Row:
	"""The available animal ``name`` of the site's company; a 404 for any other."""
	if not animals.valid_name(name):
		raise frappe.PageDoesNotExistError
	row = frappe.db.get_value(SERIAL_NO, {"name": name, **_filters(_site())}, ANIMAL_FIELDS, as_dict=True)
	if not row:
		raise frappe.PageDoesNotExistError
	return row


def _clearances(name: str) -> list[animals.Clearance]:
	rows = frappe.get_all(
		GENOTYPE,
		filters={"animal": name, "kind": ["in", [animals.CLEARANCE, animals.GENOTYPE]]},
		fields=["kind", "locus", "status", "clearance", "grade", "expires_on"],
		order_by="tested_on asc, creation asc",
	)
	return animals.clearances(
		[
			animals.GenotypeRow(
				kind=cstr(row["kind"]),
				locus=cstr(row["locus"]),
				status=cstr(row["status"]),
				clearance=cstr(row["clearance"]),
				grade=cstr(row["grade"]),
				expires_on=cstr(row["expires_on"]),
			)
			for row in rows
		]
	)


def available_animal() -> dict[str, object]:
	"""Jinja method for the detail page: the route's ``animal`` with its photos and clearances. A 404 for an animal
	that isn't available on this site."""
	row = _available(cstr(frappe.form_dict.get("animal")).strip())
	animal = _animal(row, "")
	photos = [photo_url(animal["name"], file) for file in _photos(animal["name"])]
	return {**animal, "photos": photos, "clearances": _clearances(animal["name"])}


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=PHOTOS_PER_MINUTE, seconds=SECONDS_PER_MINUTE)
def photo(animal: str, file: str) -> Response:
	"""A listed photo's bytes, for anyone on the site: the animal must be available there and the file one of its
	client-visible photos."""
	from werkzeug.utils import redirect

	from frappe.utils.response import send_private_file

	row = _available(animal)
	if file not in _photos(cstr(row["name"])):
		raise frappe.PageDoesNotExistError
	found = frappe.db.get_value("File", file, ["file_name", "file_url", "is_private"], as_dict=True)
	if not found:
		raise frappe.PageDoesNotExistError
	url = cstr(found["file_url"])
	if not found["is_private"]:
		return redirect(url)
	return send_private_file(url.split("/private", 1)[1], filename=cstr(found["file_name"]))


def _text(value: object, label: str, required: bool = True) -> str:
	text = cstr(value).strip()
	if required and not text:
		frappe.throw(_("{0} is required").format(_(label)), frappe.ValidationError)
	return text[:MAX_TEXT]


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=INQUIRIES_PER_HOUR, seconds=SECONDS_PER_HOUR)
def inquire(
	animal: str, full_name: str, email: str, message: str = "", phone: str = "", page: str = ""
) -> str:
	"""The detail page's inquiry: a CRM Lead naming the animal, its answers as Site Form Answer rows. Checked like
	the site's Web Forms (Turnstile where the site has a secret). Returns the lead's name."""
	if not site_form_answers.crm_installed():
		raise frappe.PageDoesNotExistError
	site = _site()
	row = _available(cstr(animal).strip())
	site_forms.check_submission(site, frappe.form_dict)
	full_name = _text(full_name, "Name")
	email = _text(email, "Email")
	if not validate_email_address(email):
		frappe.throw(_("Please enter a valid email address."), frappe.ValidationError)
	first, _sep, last = full_name.partition(" ")
	answers = [
		("Animal", cstr(row["name"])),
		("Breed", cstr(row["fm_breed"])),
		("Message", _text(message, "Message", required=False)),
	]
	lead = frappe.new_doc(LEAD)
	lead.update(
		{
			"first_name": first,
			"last_name": last.strip(),
			"email": email,
			"mobile_no": _text(phone, "Phone", required=False),
			"source": "Website",
		}
	)
	source = _text(page, "Page", required=False)
	meta = frappe.get_meta(LEAD)
	if meta.has_field(ANIMAL_FIELD):
		lead.set(ANIMAL_FIELD, row["name"])
	if meta.has_field("public_site"):
		lead.set("public_site", site.name)
	if meta.has_field(site_form_answers.TABLE_FIELD):
		for question, answer in answers:
			if answer:
				lead.append(
					site_form_answers.TABLE_FIELD,
					{"question": question, "answer": answer, "form": FORM, "page": source},
				)
	_insert(lead)
	return cstr(lead.name)


def _insert(lead: Document) -> None:
	lead.flags.ignore_permissions = True
	lead.flags.ignore_links = True
	lead.insert()
