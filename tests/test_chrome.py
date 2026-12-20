# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unit tests for which Public Site pages render standalone (no bench)."""

import pytest

from public_site_router import chrome


class TestIsStandalone:
	def test_web_page_on_a_standalone_site(self) -> None:
		assert chrome.is_standalone(1, "Web Page", None)

	@pytest.mark.parametrize("setting", [0, None, False])
	def test_site_without_the_setting_keeps_frappe_assets(self, setting: object) -> None:
		# None is also a site whose Standalone Pages column a migrate hasn't added yet.
		assert not chrome.is_standalone(setting, "Web Page", None)

	@pytest.mark.parametrize(
		"doctype", ["Website Item", "Item Group", "Blog Post", "Web Form", "Builder Page", None]
	)
	def test_pages_other_apps_style_keep_frappe_assets(self, doctype: str | None) -> None:
		assert not chrome.is_standalone(1, doctype, None)

	def test_page_with_its_own_template_keeps_it(self) -> None:
		assert not chrome.is_standalone(1, "Web Page", "templates/custom.html")


class TestAddHeadHtml:
	def test_frappe_page_gets_it_in_head_html(self) -> None:
		context: dict[str, str | None] = {"head_html": "<meta a>"}
		chrome.add_head_html(context, "<link b>")
		assert context == {"head_html": "<meta a><link b>"}

	def test_builder_page_gets_it_in_its_own_head_too(self) -> None:
		# Builder fills _head_html (its page and settings head HTML) before the hooks run.
		context: dict[str, str | None] = {"_head_html": "<style>x</style>"}
		chrome.add_head_html(context, "<link b>")
		assert context == {"_head_html": "<style>x</style><link b>", "head_html": "<link b>"}

	def test_builder_page_with_an_empty_head(self) -> None:
		context: dict[str, str | None] = {"_head_html": None}
		chrome.add_head_html(context, "<link b>")
		assert context["_head_html"] == "<link b>"

	@pytest.mark.parametrize("html", ["", None])
	def test_nothing_to_add_leaves_the_context_alone(self, html: str | None) -> None:
		context: dict[str, str | None] = {"_head_html": "h"}
		chrome.add_head_html(context, html)
		assert context == {"_head_html": "h"}


HEADER = '<header class="h"><a href="#main">Skip</a><nav>Menu</nav></header>'
FOOTER = "<footer>Foot</footer>"


class TestWrapMain:
	def test_wraps_the_marked_run_between_header_and_footer(self) -> None:
		blocks = '<section data-main-content class="a">A</section>\n<div data-main-content><p>B</p></div>'
		html = HEADER + blocks + FOOTER
		assert chrome.wrap_main(html) == f'{HEADER}<main id="main">{blocks}</main>{FOOTER}'

	def test_unmarked_blocks_inside_the_run_stay_in_it(self) -> None:
		html = (
			HEADER
			+ "<section data-main-content>A</section><aside>X</aside><section data-main-content>B</section>"
			+ FOOTER
		)
		out = chrome.wrap_main(html)
		assert (
			out.index('<main id="main">')
			< out.index("<aside>")
			< out.index("</main>")
			< out.index("<footer>")
		)

	def test_content_with_its_own_main_is_untouched(self) -> None:
		html = HEADER + '<div class="zx"><main id="zx-main" data-main-content>A</main></div>' + FOOTER
		assert chrome.wrap_main(html) == html

	def test_nothing_marked_is_untouched(self) -> None:
		html = HEADER + "<section>A</section>" + FOOTER
		assert chrome.wrap_main(html) == html

	def test_nested_markers_do_not_count(self) -> None:
		html = HEADER + '<div class="w"><section data-main-content>A</section></div>' + FOOTER
		assert chrome.wrap_main(html) == html

	def test_scripts_styles_and_void_tags_are_handled(self) -> None:
		html = (
			HEADER + '<style>.a>b{}</style><img src="x"><section data-main-content>A<br>B</section>'
			'<script>if (a < b && c > d) { x("</p>"); }</script>' + FOOTER
		)
		out = chrome.wrap_main(html)
		assert '<main id="main"><section data-main-content>A<br>B</section></main><script>' in out
		assert out.replace('<main id="main">', "").replace("</main>", "") == html

	def test_stray_and_void_end_tags_are_ignored(self) -> None:
		# A closing tag with nothing open, or one for a void element, neither ends a block nor opens one.
		block = "<div data-main-content>A<br></br></div>"
		html = HEADER + "</div>" + block + FOOTER
		assert chrome.wrap_main(html) == f'{HEADER}</div><main id="main">{block}</main>{FOOTER}'


class TestHeroPreload:
	def test_srcset_without_sizes(self) -> None:
		html = '<img src="/files/a.webp" srcset="/files/a-480w.webp 480w" fetchpriority="high">'
		assert chrome.hero_preload(html) == (
			'<link rel="preload" as="image" href="/files/a.webp" imagesrcset="/files/a-480w.webp 480w" '
			'fetchpriority="high">'
		)

	def test_first_high_priority_image_with_its_candidates(self) -> None:
		html = (
			'<img src="/files/logo.svg" alt="">'
			'<img src="/files/a-1280w.webp" srcset="/files/a-480w.webp 480w, /files/a-1280w.webp 1280w" '
			'sizes="100vw" fetchpriority="high" alt="A">'
			'<img src="/files/b.webp" fetchpriority="high" alt="B">'
		)
		assert chrome.hero_preload(html) == (
			'<link rel="preload" as="image" href="/files/a-1280w.webp" '
			'imagesrcset="/files/a-480w.webp 480w, /files/a-1280w.webp 1280w" imagesizes="100vw" fetchpriority="high">'
		)

	def test_without_srcset_only_the_src(self) -> None:
		assert chrome.hero_preload('<img src="/files/a.webp" fetchpriority="HIGH">') == (
			'<link rel="preload" as="image" href="/files/a.webp" fetchpriority="high">'
		)

	@pytest.mark.parametrize(
		"html",
		[
			"",
			None,
			'<img src="/files/a.webp">',
			'<img src="/files/a.webp" fetchpriority="low">',
			'<img src="/files/a.webp" fetchpriority="high" loading="lazy">',
			'<img fetchpriority="high">',
		],
	)
	def test_no_hero_no_preload(self, html: str | None) -> None:
		assert chrome.hero_preload(html) == ""

	def test_attribute_values_are_escaped(self) -> None:
		out = chrome.hero_preload(
			'<img src="/files/a&quot;b.webp" sizes="x&quot;><script>" srcset="/s 1w" fetchpriority="high">'
		)
		assert '"><script>' not in out
		assert 'href="/files/a&quot;b.webp"' in out


class TestPrependHeadHtml:
	def test_goes_first_in_head_html(self) -> None:
		context: dict[str, str | None] = {"head_html": "<script>analytics()</script>"}
		chrome.prepend_head_html(context, "<link rel=preload>")
		assert context["head_html"] == "<link rel=preload><script>analytics()</script>"

	def test_builder_page_gets_it_first_in_its_own_head_too(self) -> None:
		context: dict[str, str | None] = {"head_html": "", chrome.BUILDER_HEAD_HTML: "<meta>"}
		chrome.prepend_head_html(context, "<link rel=preload>")
		assert context[chrome.BUILDER_HEAD_HTML] == "<link rel=preload><meta>"

	def test_nothing_to_add_leaves_the_context_alone(self) -> None:
		context: dict[str, str | None] = {"head_html": "<x>"}
		chrome.prepend_head_html(context, "")
		assert context == {"head_html": "<x>"}
