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


def tesseract_available() -> bool:
    import shutil

    return shutil.which("tesseract") is not None


def ocr_text(images: list[tuple[str, bytes]], timeout: float = 60.0) -> str:
    """Plain text of page images with the `tesseract` program (a system package; nothing here installs it).
    Raises RuntimeError if the program is missing or fails."""
    import shutil
    import subprocess

    exe = shutil.which("tesseract")
    if exe is None:
        raise RuntimeError("Tesseract is not installed")
    parts = []
    for _, img in images:
        try:
            r = subprocess.run(
                [exe, "stdin", "stdout"], input=img, capture_output=True, timeout=timeout, check=True
            )
        except (subprocess.SubprocessError, OSError) as e:
            raise RuntimeError(f"Tesseract failed ({type(e).__name__})") from e
        parts.append(r.stdout.decode("utf-8", "replace"))
    return "\n".join(parts)
