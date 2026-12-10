# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for App Readmes' pure logic (no bench)."""

import hashlib
import hmac

import pytest

from public_site_router import readme

BASE = "https://git.zephyrex.dev/Zephyrex/frappe-licensing"


class TestRepoBase:
	@pytest.mark.parametrize(
		"url",
		[BASE, BASE + "/", BASE + ".git", BASE + ".git.git", " " + BASE + " "],
	)
	def test_forge_repository(self, url):
		assert readme.repo_base(url) == BASE

	@pytest.mark.parametrize(
		"url",
		[
			"",
			"http://git.zephyrex.dev/Zephyrex/frappe-licensing",
			"https://github.com/JamesonRGrieve/frappe-licensing",
			"https://git.zephyrex.dev/Zephyrex",
			"https://git.zephyrex.dev/Zephyrex/frappe-licensing/src/branch/main",
			"https://git.zephyrex.dev.evil.example/Zephyrex/x",
			"https://git.zephyrex.dev/../x/y",
			"ssh://forgejo@192.168.6.193:2222/Zephyrex/frappe-licensing.git",
		],
	)
	def test_anything_else_refused(self, url):
		with pytest.raises(ValueError):
			readme.repo_base(url)

	def test_raw_url_is_main(self):
		assert readme.raw_url(BASE) == BASE + "/raw/branch/main/README.md"


class TestValidApp:
	@pytest.mark.parametrize("name", ["licensing", "crm-heat", "inventory_tracking", "a1"])
	def test_valid(self, name):
		assert readme.valid_app(name)

	@pytest.mark.parametrize("name", ["", "Licensing", "-x", "a/b", "a.b", "x" * 65, "a b"])
	def test_invalid(self, name):
		assert not readme.valid_app(name)


class TestAbsoluteLinks:
	def test_relative_image_goes_to_raw(self):
		html = '<p><img src="docs/shot.png" alt="x"></p>'
		assert (
			readme.absolute_links(html, BASE)
			== f'<p><img src="{BASE}/raw/branch/main/docs/shot.png" alt="x"></p>'
		)

	def test_relative_link_goes_to_src(self):
		html = '<a href="./LICENSE">licence</a>'
		assert readme.absolute_links(html, BASE) == f'<a href="{BASE}/src/branch/main/LICENSE">licence</a>'

	def test_root_relative_from_repo_root(self):
		html = '<a href="/docs/setup.md#install">setup</a>'
		assert (
			readme.absolute_links(html, BASE)
			== f'<a href="{BASE}/src/branch/main/docs/setup.md#install">setup</a>'
		)

	def test_parent_segments_never_leave_the_repo(self):
		html = '<a href="../../../etc/passwd">x</a>'
		assert readme.absolute_links(html, BASE) == f'<a href="{BASE}/src/branch/main/etc/passwd">x</a>'

	def test_query_kept(self):
		html = '<img src="badge.svg?v=2">'
		assert readme.absolute_links(html, BASE) == f'<img src="{BASE}/raw/branch/main/badge.svg?v=2">'

	@pytest.mark.parametrize(
		"value",
		[
			"https://frappe.io/",
			"mailto:a@example.com",
			"#usage",
			"//cdn.example.com/x.png",
			"HTTP://x.example/",
		],
	)
	def test_non_relative_left_alone(self, value):
		html = f'<a href="{value}">x</a>'
		assert readme.absolute_links(html, BASE) == html

	def test_other_attributes_untouched(self):
		html = '<a title="docs/x" href="docs/x">y</a>'
		assert (
			readme.absolute_links(html, BASE)
			== f'<a title="docs/x" href="{BASE}/src/branch/main/docs/x">y</a>'
		)

	def test_root_link_is_the_repo(self):
		assert readme.absolute_links('<a href="/">repo</a>', BASE) == f'<a href="{BASE}">repo</a>'


class TestDropTitle:
	def test_leading_h1_dropped(self):
		assert readme.drop_title('<h1 id="x">Licensing</h1>\n<p>Body</p>') == "<p>Body</p>"

	def test_only_the_leading_one(self):
		html = "<p>Intro</p><h1>Later</h1>"
		assert readme.drop_title(html) == html

	def test_only_once(self):
		assert readme.drop_title("<h1>A</h1><h1>B</h1>") == "<h1>B</h1>"


class TestSignature:
	def sign(self, secret, body):
		return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

	def test_valid(self):
		body = b'{"ref":"refs/heads/main"}'
		assert readme.signature_valid("s3cret", body, self.sign("s3cret", body))

	def test_upper_case_hex_accepted(self):
		body = b"{}"
		assert readme.signature_valid("s3cret", body, self.sign("s3cret", body).upper())

	def test_wrong_secret(self):
		body = b"{}"
		assert not readme.signature_valid("s3cret", body, self.sign("other", body))

	def test_body_changed(self):
		assert not readme.signature_valid("s3cret", b"{} ", self.sign("s3cret", b"{}"))

	@pytest.mark.parametrize(
		"secret,signature", [("", "abc"), (None, "abc"), ("s3cret", None), ("s3cret", "")]
	)
	def test_missing_never_valid(self, secret, signature):
		assert not readme.signature_valid(secret, b"{}", signature)


class TestPushedRepo:
	def test_push_to_main(self):
		payload = {"ref": "refs/heads/main", "repository": {"html_url": BASE}}
		assert readme.pushed_repo(payload) == BASE

	@pytest.mark.parametrize(
		"payload",
		[
			{"ref": "refs/heads/dev", "repository": {"html_url": BASE}},
			{"ref": "refs/tags/v1", "repository": {"html_url": BASE}},
			{"ref": "refs/heads/main", "repository": {"html_url": "https://github.com/a/b"}},
			{"ref": "refs/heads/main"},
			{"ref": "refs/heads/main", "repository": "x"},
			[],
			None,
		],
	)
	def test_ignored(self, payload):
		assert readme.pushed_repo(payload) is None
