"""Raw on-disk copy of fetched files, laid out as host/path."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlsplit


class Mirror:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, url: str) -> Path:
        parts = urlsplit(url)
        rel = unquote(parts.path).lstrip("/")
        if not rel or rel.endswith("/"):
            rel += "index.html"
        segments = [s for s in rel.split("/") if s not in ("", ".", "..")]
        return self.root.joinpath(parts.hostname or "_", *segments)

    def exists(self, url: str) -> bool:
        return self.path_for(url).is_file()

    def read(self, url: str) -> bytes | None:
        path = self.path_for(url)
        return path.read_bytes() if path.is_file() else None

    def write(self, url: str, data: bytes) -> Path:
        path = self.path_for(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return path
