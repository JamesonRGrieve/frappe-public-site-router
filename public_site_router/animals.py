# SPDX-License-Identifier: AGPL-3.0-or-later
"""Available animals and litters, the pure part (no Frappe): which captures are photos, an animal's page address,
the litters the available animals make up, and the clearances a breeder shows.

The Frappe part (the site's animals from frappe-farm, the photo endpoint, the inquiry, the Jinja methods) is
``site_animals``."""

from typing import TypedDict
from urllib.parse import quote

# A capture shown on a public page is a photo: a video goes to the object store and is never served here.
PHOTO_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "gif"})
# A Serial No's name, as a URL segment of the animal's page.
MAX_NAME = 140
CLEARANCE = "Clearance"
GENOTYPE = "Genotype"


class Animal(TypedDict):
	"""An available animal as the listing and its page show it."""

	name: str
	species: str
	breed: str
	sex: str
	birth_date: str
	dam: str
	sire: str
	litter: str
	url: str
	photo: str


class Litter(TypedDict):
	"""The available animals of one litter (a Batch), with what they share."""

	litter: str
	breed: str
	birth_date: str
	dam: str
	sire: str
	animals: list[Animal]


class GenotypeRow(TypedDict):
	"""An Animal Genotype row (frappe-farm): a test outcome of the animal."""

	kind: str
	locus: str
	status: str
	clearance: str
	grade: str
	expires_on: str


class Clearance(TypedDict):
	"""A health clearance or genetic test result as the animal's page lists it."""

	test: str
	result: str
	expires_on: str


def is_photo(file_name: str | None) -> bool:
	"""Whether a capture's file is a photo, by its extension."""
	_stem, dot, extension = (file_name or "").rpartition(".")
	return bool(dot) and extension.lower() in PHOTO_EXTENSIONS


def valid_name(name: str) -> bool:
	"""Whether ``name`` can name an animal in its page's address: one URL segment."""
	return 0 < len(name) <= MAX_NAME and "/" not in name and name.strip() == name


def detail_url(base: str, name: str) -> str:
	"""The animal's page: ``base`` (the listing's path, e.g. ``/animals``) and its name as one segment."""
	return f"/{base.strip('/')}/{quote(name, safe='')}" if base.strip("/") else f"/{quote(name, safe='')}"


def litters(animals: list[Animal]) -> list[Litter]:
	"""The litters among ``animals``, in the order their first animal comes; an animal of no litter is in none. A
	litter's breed, birth date and parents are its first animal's (siblings share them)."""
	found: dict[str, Litter] = {}
	for animal in animals:
		if not animal["litter"]:
			continue
		litter = found.get(animal["litter"])
		if litter is None:
			litter = Litter(
				litter=animal["litter"],
				breed=animal["breed"],
				birth_date=animal["birth_date"],
				dam=animal["dam"],
				sire=animal["sire"],
				animals=[],
			)
			found[animal["litter"]] = litter
		litter["animals"].append(animal)
	return list(found.values())


def clearances(rows: list[GenotypeRow]) -> list[Clearance]:
	"""The health clearances (their grade, else their status) and the genetic tests with a status (Clear, Carrier,
	Affected), in the rows' order. Breeding values and parentage tests aren't shown."""
	shown: list[Clearance] = []
	for row in rows:
		if row["kind"] == CLEARANCE and row["clearance"]:
			result = row["grade"] or row["status"]
			shown.append(Clearance(test=row["clearance"], result=result, expires_on=row["expires_on"]))
		elif row["kind"] == GENOTYPE and row["locus"] and row["status"]:
			shown.append(Clearance(test=row["locus"], result=row["status"], expires_on=""))
	return shown
