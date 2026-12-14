# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for a Public Site's own menus (issue #3, no bench)."""

import pytest

from public_site_router.menus import Item, validate


def test_flat_and_one_level_menus_are_valid() -> None:
	validate([])
	validate([Item("About", url="/about"), Item("Shop"), Item("Chairs", "Shop", "/chairs")])


@pytest.mark.parametrize(
	("items", "message"),
	[
		([Item("Chairs", "Shop", "/chairs")], "row 1: no item is labelled 'Shop'"),
		([Item("Shop", "Shop")], "row 1: no item is labelled 'Shop'"),
		([Item("Shop"), Item("Shop"), Item("Chairs", "Shop")], "row 3: more than one item"),
		([Item("Shop"), Item("Chairs", "Shop"), Item("Oak", "Chairs")], "row 3: 'Chairs' is itself a child"),
		([Item("Shop", url="/shop"), Item("Chairs", "Shop")], "row 2: 'Shop' has a URL"),
	],
)
def test_invalid_menus(items: list[Item], message: str) -> None:
	with pytest.raises(ValueError, match=message):
		validate(items)
