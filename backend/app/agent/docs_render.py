"""Turn a claim document into page images for the vision model (PDF -> PNG pages, images as they are)."""

from pathlib import Path

import pymupdf

MAX_PAGES = 3


def render_pages(
    path: Path, mime: str, max_pages: int = MAX_PAGES, zoom: float = 1.6
) -> list[tuple[str, bytes]]:
    """Return [(mime, bytes)] for up to `max_pages` pages. Raises OSError/RuntimeError if the file cannot be read."""
    if mime == "application/pdf" or path.suffix.lower() == ".pdf":
        out = []
        with pymupdf.open(path) as doc:
            for page in list(doc)[:max_pages]:
                out.append(("image/png", page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")))
        return out
    return [(mime or "image/png", path.read_bytes())]
