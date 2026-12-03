"""Look up the latest stable desktop release from the project's GitHub repository."""

import asyncio
import re

import httpx

_REPO = "GaussYuan191/turbo-stock-panel"
_RELEASES_URL = f"https://github.com/{_REPO}/releases"
_RELEASE_SOURCES = (
    (f"{_RELEASES_URL}/latest/download/latest.json", "tag"),
    (f"https://api.github.com/repos/{_REPO}/releases/latest", "tag_name"),
)


async def fetch_latest_release() -> dict[str, str] | None:
    # Fetch the Release asset server-side: its redirects lack browser CORS headers.
    # Prefer the manifest so unauthenticated GitHub API rate limits don't affect normal checks.
    async with httpx.AsyncClient(follow_redirects=True, timeout=10) as client:
        for source, tag_field in _RELEASE_SOURCES:
            try:
                async with asyncio.timeout(12):
                    response = await client.get(source)
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, TimeoutError, ValueError):
                continue

            if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
                continue
            tag = payload.get(tag_field)
            if isinstance(tag, str) and re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", tag):
                return {"latest": tag, "url": f"{_RELEASES_URL}/tag/{tag}"}
    return None
