# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which Company User Permissions a Site Editor's sites call for (pure; the Frappe side is ``site_editor_companies``).

FDM ruling, 2026-12-14: CRM scoping belongs to frappe-crm-multi-company, which scopes leads and deals by the user's
Company User Permissions. This app's part is only to grant a Site Editor a Company User Permission for each of their
sites' companies, and to remove it once they edit no site of that company. Neither app depends on the other.

A permission this app granted is marked. Only a marked one is ever removed, and a pair that already has an unmarked
permission (granted by hand) gets no second one."""

from __future__ import annotations

from collections.abc import Iterable

type Pair = tuple[str, str]
"""(user, company)."""


def changes(
	wanted: Iterable[Pair], granted: Iterable[Pair], by_hand: Iterable[Pair]
) -> tuple[set[Pair], set[Pair]]:
	"""``(grant, revoke)``: the wanted pairs with no permission yet, and the marked pairs no longer wanted."""
	wanted, granted, by_hand = set(wanted), set(granted), set(by_hand)
	return wanted - granted - by_hand, granted - wanted
