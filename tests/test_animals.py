# SPDX-License-Identifier: AGPL-3.0-or-later
"""Available animals and litters, the pure rules: photos, page addresses, litters and clearances."""

import pytest

from public_site_router import animals


def animal(
	name: str,
	litter: str = "",
	breed: str = "Border Collie",
	birth_date: str = "2026-10-01",
	dam: str = "DAM-1",
	sire: str = "SIRE-1",
) -> animals.Animal:
	return animals.Animal(
		name=name,
		species="Dog",
		breed=breed,
		sex="Female",
		birth_date=birth_date,
		dam=dam,
		sire=sire,
		litter=litter,
		url=f"/animals/{name}",
		photo="",
	)


def genotype(
	kind: str, locus: str = "", status: str = "", clearance: str = "", grade: str = "", expires_on: str = ""
) -> animals.GenotypeRow:
	return animals.GenotypeRow(
		kind=kind, locus=locus, status=status, clearance=clearance, grade=grade, expires_on=expires_on
	)


@pytest.mark.parametrize(
	("file_name", "expected"),
	[
		("pup.jpg", True),
		("PUP.JPEG", True),
		("a.b.webp", True),
		("pup.png", True),
		("walk.mp4", False),
		("noextension", False),
		("", False),
		(None, False),
	],
)
def test_only_photos_are_shown(file_name: str | None, expected: bool) -> None:
	assert animals.is_photo(file_name) is expected


@pytest.mark.parametrize(
	("name", "expected"),
	[("SN-0001", True), ("", False), ("a/b", False), (" SN", False), ("x" * 141, False), ("x" * 140, True)],
)
def test_an_animals_name_is_one_url_segment(name: str, expected: bool) -> None:
	assert animals.valid_name(name) is expected


def test_the_detail_page_is_under_the_listing() -> None:
	assert animals.detail_url("/animals", "SN 1") == "/animals/SN%201"
	assert animals.detail_url("animals/", "A/B") == "/animals/A%2FB"
	assert animals.detail_url("", "SN-1") == "/SN-1"


def test_litters_group_siblings_in_order_and_skip_animals_of_none() -> None:
	first, second, alone, third = (
		animal("A", litter="L1"),
		animal("B", litter="L2", breed="Kelpie", birth_date="2026-09-01", dam="D2", sire="S2"),
		animal("C"),
		animal("D", litter="L1"),
	)
	found = animals.litters([first, second, alone, third])
	assert [litter["litter"] for litter in found] == ["L1", "L2"]
	assert found[0]["animals"] == [first, third]
	assert (found[1]["breed"], found[1]["birth_date"], found[1]["dam"], found[1]["sire"]) == (
		"Kelpie",
		"2026-09-01",
		"D2",
		"S2",
	)
	assert animals.litters([]) == []


def test_clearances_show_health_clearances_and_genetic_results_only() -> None:
	rows = [
		genotype("Clearance", clearance="OFA Hips", grade="Good", status="Clear", expires_on="2028-01-01"),
		genotype("Clearance", clearance="CERF Eyes", status="Clear"),
		genotype("Clearance", grade="Excellent"),
		genotype("Genotype", locus="MDR1", status="Carrier"),
		genotype("Genotype", locus="CEA"),
		genotype("Breeding Value", status="Clear"),
		genotype("Parentage", status="Clear"),
	]
	assert animals.clearances(rows) == [
		{"test": "OFA Hips", "result": "Good", "expires_on": "2028-01-01"},
		{"test": "CERF Eyes", "result": "Clear", "expires_on": ""},
		{"test": "MDR1", "result": "Carrier", "expires_on": ""},
	]
