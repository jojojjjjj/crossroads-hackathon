"""Freeze and verify rendered physical pages of a pinned offline PDF."""

import errno
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from records import fingerprint
from route_evidence import _source_path
from sources import digest


MAX_IMAGE_SIDE = 2400
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"


def _png_dimensions(data):
    if not (len(data) >= 45 and data.startswith(PNG_HEADER) and data.endswith(PNG_END)):
        raise ValueError("Expected a complete PNG")
    width, height = struct.unpack_from(">II", data, 16)
    if not (width and height):
        raise ValueError("Invalid PNG dimensions")
    return width, height


def _source_root(source_dir):
    source_dir = Path(source_dir)
    if source_dir.is_symlink():
        raise ValueError("Source directory is a symbolic link")
    return source_dir.resolve()


def verify_page_image(source_dir, document, page):
    """Resolve a sealed image descriptor and verify the bytes and dimensions."""
    if document.get("format") != "pdf" or type(page) is not int or page < 1:
        raise ValueError("A page image requires a PDF and a positive physical page number")
    origin = document.get("page_images")
    image = origin.get(str(page)) if isinstance(origin, dict) else None
    if not isinstance(image, dict) or not isinstance(image.get("path"), str):
        raise ValueError(f"No locked image for PDF physical page {page}")
    root = _source_root(source_dir)
    relative = Path(image["path"])
    if (relative.is_absolute() or ".." in relative.parts or relative.suffix != ".png"
            or (root / relative).is_symlink()):
        raise ValueError(f"Invalid image path for PDF physical page {page}")
    path = _source_path(root, relative)
    data = path.read_bytes()
    if digest(data) != image.get("sha256"):
        raise ValueError(f"Image SHA-256 differs for PDF physical page {page}")
    width, height = _png_dimensions(data)
    if (type(image.get("width")) is not int or type(image.get("height")) is not int or
            (image["width"], image["height"]) != (width, height)):
        raise ValueError(f"Image dimensions differ for PDF physical page {page}")
    return {"path": str(path), "sha256": image["sha256"], "width": width, "height": height}


def _render_page(pdf, pdftoppm, page):
    command = [pdftoppm, "-f", str(page), "-l", str(page), "-singlefile", "-scale-to", str(MAX_IMAGE_SIDE),
               "-png", str(pdf)]
    try:
        result = subprocess.run(command, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Could not render PDF physical page {page}: {error}") from error
    if result.returncode:
        diagnostic = result.stderr.decode("utf-8", errors="replace").partition("\n")[0]
        raise ValueError(f"Could not render PDF physical page {page}: {diagnostic or result.returncode}")
    return result.stdout


def prepare_page_images(source_dir, document, raw, pdf_tools):
    """Render all required pages before exposing an immutable image bundle."""
    pages = document.get("visual_pages", [])
    if not pages:
        return {}
    if document.get("format") != "pdf" or digest(raw) != document.get("sha256"):
        raise ValueError("Cannot render a changed or non-PDF original")
    if any(type(page) is not int or page < 1 for page in pages) or pages != sorted(set(pages)):
        raise ValueError("PDF visual pages must be unique physical page numbers in order")
    root = _source_root(source_dir)
    parent = _source_path(root, document["raw"]).parent / "page-images"
    if parent.is_symlink() or not parent.resolve().is_relative_to(root):
        raise ValueError("PDF page image directory resolves outside the locked source")
    parent.mkdir(exist_ok=True)
    pdftoppm = pdf_tools["pdftoppm"]["path"]

    with TemporaryDirectory(prefix=".render-", dir=parent) as temporary:
        staging = Path(temporary)
        pdf = staging / "source.pdf"
        pdf.write_bytes(raw)
        rendered = staging / "images"
        rendered.mkdir()
        images = {}
        for page in pages:
            data = _render_page(pdf, pdftoppm, page)
            try:
                width, height = _png_dimensions(data)
            except ValueError as error:
                raise ValueError(f"Invalid render for PDF physical page {page}: {error}") from error
            if max(width, height) > MAX_IMAGE_SIDE:
                raise ValueError(f"Render exceeds the size limit for PDF physical page {page}")
            name = f"page-{page}.png"
            (rendered / name).write_bytes(data)
            images[str(page)] = {"path": name, "sha256": digest(data), "width": width, "height": height}

        bundle = parent / fingerprint(images)
        if bundle.is_symlink():
            raise ValueError("PDF page image bundle is a symbolic link")
        try:
            rendered.rename(bundle)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not bundle.is_dir() or bundle.is_symlink():
                raise
        for image in images.values():
            image["path"] = str((bundle / image["path"]).relative_to(root))
        for page in pages:
            verify_page_image(root, document | {"page_images": images}, page)
    return images
