# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Public Site's /sitemap.xml (the router maps it here on the site's hosts; a 404 anywhere else)."""

from public_site_router.site_seo import sitemap_xml

# One endpoint serves every site's sitemap, so it must never be cached by endpoint.
no_cache = 1
base_template_path = "www/public_site_sitemap.xml"


def get_context(context: object) -> dict[str, str]:
	return {"sitemap_xml": sitemap_xml()}
