# SPDX-License-Identifier: AGPL-3.0-or-later
"""App Readmes, the pure part (no Frappe): which repositories may be read, where a README is fetched from, how its
rendered HTML's relative links are made absolute, and how a Forgejo push webhook is checked and read.

The Frappe part (fetching, caching, the webhook endpoint, the page's Jinja method) is ``app_readmes``."""

import hashlib
import hmac
import posixpath
import re
from typing import cast

# Only this forge is read: a README is fetched over https from a public repository's main branch.
FORGE = "https://git.zephyrex.dev/"
BRANCH = "main"
README = "README.md"

_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_REPO_URL = re.compile(rf"^{re.escape(FORGE)}({_SEGMENT})/({_SEGMENT}?)(?:\.git)?/?$")
# An App Readme's name is the page's URL segment.
_APP = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_ATTR = re.compile(r'(<(?P<tag>[a-zA-Z][a-zA-Z0-9]*)\b[^>]*?\s(?P<attr>href|src)=")(?P<value>[^"]*)(")')
_LEADING_H1 = re.compile(r"^\s*<h1\b[^>]*>.*?</h1>\s*", re.DOTALL | re.IGNORECASE)


def repo_base(url: str) -> str:
	"""The repository's web address, ``https://git.zephyrex.dev/<owner>/<repo>``, from a repository URL on the
	forge (a trailing slash or ``.git`` is dropped). Raises ValueError for anything else, so a README is only ever
	fetched from the forge."""
	match = _REPO_URL.match((url or "").strip())
	if not match:
		raise ValueError(f"not a repository on {FORGE}: {url!r}")
	owner, repo = match.group(1), match.group(2)
	if repo.endswith(".git"):
		repo = repo[: -len(".git")]
	return f"{FORGE}{owner}/{repo}"


def valid_app(name: str) -> bool:
	"""Whether ``name`` can be an App Readme's name (the page's URL segment): lowercase letters, digits, ``-``, ``_``."""
	return bool(_APP.match(name or ""))


def raw_url(base: str, path: str = README) -> str:
	"""The raw file at ``path`` on the main branch."""
	return f"{base}/raw/branch/{BRANCH}/{path}"


def _repo_path(value: str) -> str | None:
	"""The repository path a relative link points at, or None if it is not relative (it has a scheme, is
	protocol-relative or is a fragment). ``/x`` is taken from the repository root, as the forge does."""
	if not value or value.startswith("#") or value.startswith("//") or _SCHEME.match(value):
		return None
	path, _, rest = value.partition("#")
	query = ""
	if "?" in path:
		path, query = path.split("?", 1)
	path = posixpath.normpath("/" + path.lstrip("/")).lstrip("/")
	suffix = (f"?{query}" if query else "") + (f"#{rest}" if rest else "")
	return path + suffix


def absolute_links(html: str, base: str) -> str:
	"""Point the rendered README's relative links at the forge: an image (``src``) at the raw file on main, a link
	(``href``) at the file's page on main. Fragments, absolute and protocol-relative URLs are left alone."""

	def replace(match: re.Match[str]) -> str:
		path = _repo_path(match.group("value"))
		if path is None:
			return match.group(0)
		if match.group("attr").lower() == "src":
			url = raw_url(base, path)
		else:
			url = f"{base}/src/branch/{BRANCH}/{path}" if path else base
		return f"{match.group(1)}{url}{match.group(5)}"

	return _ATTR.sub(replace, html)


def drop_title(html: str) -> str:
	"""The rendered README without its leading ``<h1>``: the page prints the app's own title."""
	return _LEADING_H1.sub("", html, count=1)


def signature_valid(secret: str, body: bytes, signature: str | None) -> bool:
	"""Whether ``signature`` (the hex HMAC-SHA256 of the raw body Forgejo sends in ``X-Forgejo-Signature``) was
	made with ``secret``. No secret configured, or no signature sent, is never valid."""
	if not secret or not signature:
		return False
	expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
	return hmac.compare_digest(expected, signature.strip().lower())


def pushed_repo(payload: object) -> str | None:
	"""The repository a Forgejo push event is for (as ``repo_base``), or None when it is not a push to main or
	names no repository on the forge."""
	if (
		not isinstance(payload, dict)
		or cast("dict[str, object]", payload).get("ref") != f"refs/heads/{BRANCH}"
	):
		return None
	repository = cast("dict[str, object]", payload).get("repository")
	if not isinstance(repository, dict):
		return None
	try:
		return repo_base(cast("dict[str, str | None]", repository).get("html_url") or "")
	except ValueError:
		return None
