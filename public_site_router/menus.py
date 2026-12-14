# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-site menus (pure logic; ``site_chrome`` applies it, issue #3): a Public Site's own top-bar and footer items in
place of Website Settings', which every site shares. The rows have the fields and nesting of Frappe's Top Bar Item
(``label``, ``parent_label``, ``url``, ``right``, ``open_in_new_tab``): an item naming a ``parent_label`` is a child of
the top-level item with that label, which has no URL of its own."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
	label: str
	parent_label: str = ""
	url: str = ""


def validate(items: Sequence[Item]) -> None:
	"""ValueError, naming the row (from 1), unless every child names exactly one top-level item without a URL."""
	for row, item in enumerate(items, start=1):
		if not item.parent_label:
			continue
		parents = [other for other in items if other.label == item.parent_label and other is not item]
		if not parents:
			raise ValueError(f"row {row}: no item is labelled {item.parent_label!r}")
		if len(parents) > 1:
			raise ValueError(f"row {row}: more than one item is labelled {item.parent_label!r}")
		parent = parents[0]
		if parent.parent_label:
			raise ValueError(f"row {row}: {item.parent_label!r} is itself a child item; menus nest one level")
		if parent.url:
			raise ValueError(f"row {row}: {item.parent_label!r} has a URL, so it can't have child items")
