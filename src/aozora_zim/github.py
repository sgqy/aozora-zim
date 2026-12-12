"""A small client for GitHub releases: the CI's permanent storage and its ZIM downloads.

Only the REST calls this project needs. Draft releases are found by listing,
because a draft has no git tag yet and the by-tag endpoint does not return it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

import httpx

API = "https://api.github.com"
MAX_ASSET = 2 * 1024**3  # GitHub refuses release assets of 2 GiB and more


class GitHubError(RuntimeError):
    pass


def token_from_env() -> str:
    """GITHUB_TOKEN or GH_TOKEN, else the token of a local `gh auth login`."""
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(key):
            return os.environ[key]
    gh = shutil.which("gh")
    if gh:
        res = subprocess.run([gh, "auth", "token"], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    raise GitHubError("no GitHub token: set GITHUB_TOKEN, or run gh auth login first")


def repo_from_env() -> str:
    """OWNER/NAME from GITHUB_REPOSITORY, else from the origin remote of the current checkout."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    git = shutil.which("git")
    if git:
        res = subprocess.run([git, "config", "--get", "remote.origin.url"], capture_output=True, text=True)
        m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", res.stdout.strip())
        if m:
            return m[1]
    raise GitHubError("which repository? Give it with --repo OWNER/NAME")


def _chunks(f: BinaryIO, size: int = 1 << 20) -> Iterator[bytes]:
    while block := f.read(size):
        yield block


class GitHub:
    def __init__(self, repo: str, token: str, api: str = API, transport: httpx.BaseTransport | None = None,
                 pause: float = 2.0) -> None:
        self.repo = repo
        self.api = api.rstrip("/")
        self.pause = pause  # seconds before the first retry; doubles after that
        self.http = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "aozora-zim",
            },
            timeout=httpx.Timeout(60.0, read=600.0, write=None),
            follow_redirects=True,  # httpx drops Authorization when the redirect leaves the host
            transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    def _request(self, method: str, url: str, ok: tuple[int, ...] = (200,), **kw: Any) -> httpx.Response:
        error = ""
        for attempt in range(3):
            try:
                resp = self.http.request(method, url, **kw)
            except httpx.TransportError as exc:
                error = repr(exc)
            else:
                if resp.status_code in ok:
                    return resp
                error = f"HTTP {resp.status_code} {resp.text[:300]}"
                if resp.status_code < 500 and resp.status_code != 429:
                    break
            time.sleep(self.pause * 2**attempt)
        raise GitHubError(f"{method} {url}: {error}")

    def _pages(self, url: str) -> Iterator[dict[str, Any]]:
        next_url: str | None = url
        while next_url:
            resp = self._request("GET", next_url)
            yield from resp.json()
            next_url = resp.links.get("next", {}).get("url")

    # releases -----------------------------------------------------------------
    def releases(self) -> list[dict[str, Any]]:
        """All releases, newest first; drafts are listed for tokens with push access."""
        return list(self._pages(f"{self.api}/repos/{self.repo}/releases?per_page=100"))

    def release(self, tag: str) -> dict[str, Any] | None:
        return next((r for r in self.releases() if r["tag_name"] == tag), None)

    def create_release(self, tag: str, name: str, body: str = "", draft: bool = True,
                       prerelease: bool = False) -> dict[str, Any]:
        payload = {"tag_name": tag, "name": name, "body": body, "draft": draft, "prerelease": prerelease}
        return self._request("POST", f"{self.api}/repos/{self.repo}/releases", ok=(201,), json=payload).json()

    # assets -------------------------------------------------------------------
    def assets(self, release: dict[str, Any]) -> list[dict[str, Any]]:
        return list(self._pages(f"{self.api}/repos/{self.repo}/releases/{release['id']}/assets?per_page=100"))

    def download(self, asset: dict[str, Any], dest: Path) -> None:
        url = f"{self.api}/repos/{self.repo}/releases/assets/{asset['id']}"
        tmp = dest.with_name(dest.name + ".part")
        error = ""
        for attempt in range(3):
            try:
                with self.http.stream("GET", url, headers={"Accept": "application/octet-stream"}) as resp:
                    if resp.status_code == 200:
                        with tmp.open("wb") as f:
                            for block in resp.iter_bytes(1 << 20):
                                f.write(block)
                        os.replace(tmp, dest)
                        return
                    error = f"HTTP {resp.status_code}"
                    if resp.status_code < 500:
                        break
            except httpx.TransportError as exc:
                error = repr(exc)
            time.sleep(self.pause * 2**attempt)
        raise GitHubError(f"download of {asset['name']} failed: {error}")

    def upload(self, release: dict[str, Any], path: Path, name: str,
               content_type: str = "application/octet-stream") -> dict[str, Any]:
        """Upload a file as an asset. A leftover asset of the same name (from a failed try) is replaced."""
        size = path.stat().st_size
        if size >= MAX_ASSET:
            raise GitHubError(f"{name} has {size:,} bytes, over the 2 GiB limit for a file of a GitHub release")
        url = release["upload_url"].split("{", 1)[0]
        error = ""
        for attempt in range(3):
            try:
                with path.open("rb") as f:
                    resp = self.http.post(url, params={"name": name}, content=_chunks(f),
                                          headers={"Content-Type": content_type, "Content-Length": str(size)})
            except httpx.TransportError as exc:
                error = repr(exc)
            else:
                if resp.status_code == 201:
                    return resp.json()
                error = f"HTTP {resp.status_code} {resp.text[:300]}"
                if resp.status_code < 500 and resp.status_code != 422:
                    break
            for asset in self.assets(release):  # 422: the name is taken, e.g. by a half-finished upload
                if asset["name"] == name:
                    self.delete_asset(asset)
            time.sleep(self.pause * 2**attempt)
        raise GitHubError(f"upload of {name} failed: {error}")

    def delete_asset(self, asset: dict[str, Any]) -> None:
        self._request("DELETE", f"{self.api}/repos/{self.repo}/releases/assets/{asset['id']}", ok=(204, 404))
