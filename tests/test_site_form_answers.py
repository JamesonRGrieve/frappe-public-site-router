# SPDX-License-Identifier: AGPL-3.0-or-later
"""split_message: an older lead's flat "Label: value" message as answer rows (pure; the backfill patch uses it)."""

from public_site_router.site_form_answers import split_message


def test_labelled_lines_become_rows_and_unlabelled_lines_continue_the_answer() -> None:
	message = (
		"Form: Tech donation\nPage: /send-gear\nZIP code: 49534\nDescription & condition: Dell laptops\n"
		"Two need RAM.\nApprox. quantity: 10"
	)
	assert split_message(message) == [
		("Form", "Tech donation"),
		("Page", "/send-gear"),
		("ZIP code", "49534"),
		("Description & condition", "Dell laptops\nTwo need RAM."),
		("Approx. quantity", "10"),
	]


def test_empty_answers_and_text_before_any_label_are_dropped() -> None:
	assert split_message("stray line\nEmpty: \nName: Ann") == [("Name", "Ann")]


def test_nothing_in_nothing_out() -> None:
	assert split_message("") == []
	assert split_message(None) == []


def test_an_indented_or_overlong_label_is_a_continuation() -> None:
	long = "x" * 121
	assert split_message(f"Note: a\n  b: c\n{long}: d") == [("Note", f"a\n  b: c\n{long}: d")]
