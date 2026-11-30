"""Background image loading for previews (QPixmap, with Pillow as a fallback decoder)."""
from __future__ import annotations

import io
from typing import TYPE_CHECKING, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap

from ..api import gamebanana as gb

if TYPE_CHECKING:
    from .app import MainWindow

try:
    from PIL import Image  # optional: decodes formats Qt lacks (e.g. webp without the plugin)

    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False


def pixmap_from_bytes(data: bytes) -> QPixmap:
    pm = QPixmap()
    if pm.loadFromData(data) and not pm.isNull():
        return pm
    if HAVE_PIL:
        try:
            buf = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("RGBA").save(buf, "PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue(), "PNG")
        except Exception:
            pass
    return pm


MAX_SIDE = 960    # previews are shown at card / gallery size; bigger images are scaled down off the GUI thread


def image_from_bytes(data: bytes) -> QImage:
    """Decode (and shrink) on a worker thread - QImage, unlike QPixmap, is safe to use there."""
    img = QImage()
    if not img.loadFromData(data) or img.isNull():
        img = QImage()
        if HAVE_PIL:
            try:
                buf = io.BytesIO()
                Image.open(io.BytesIO(data)).convert("RGBA").save(buf, "PNG")
                img.loadFromData(buf.getvalue(), "PNG")
            except Exception:
                img = QImage()
    if not img.isNull() and max(img.width(), img.height()) > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


def prefetch(urls, deadline: float = 6.0, workers: int = 8) -> dict:
    """Worker thread: download + decode several previews in parallel, giving up on any that aren't in after
    `deadline` seconds (those load the normal way, after the page shows). Returns {url: QImage}."""
    from concurrent.futures import ThreadPoolExecutor, wait

    urls = [u for u in dict.fromkeys(urls) if u]
    if not urls:
        return {}
    out: dict = {}
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(urls))))
    try:
        futs = {pool.submit(lambda u=u: image_from_bytes(gb.fetch_bytes(u))): u for u in urls}
        done, _pending = wait(futs, timeout=max(0.1, deadline))
        for f in done:
            try:
                img = f.result()
            except Exception:  # noqa: BLE001 - a broken preview never stops the page
                continue
            if isinstance(img, QImage) and not img.isNull():
                out[futs[f]] = img
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out


class ImageCache:
    def __init__(self, win: "MainWindow"):
        self.win = win
        self._bytes: dict[str, bytes] = {}
        self._pixmaps: dict[str, QPixmap] = {}

    def prime(self, images: dict) -> None:
        """Put prefetched previews ({url: QImage}) in the cache, so cards get them the moment they're made."""
        for url, img in (images or {}).items():
            if url not in self._pixmaps:
                pm = QPixmap.fromImage(img) if isinstance(img, QImage) else QPixmap()
                if not pm.isNull():
                    self._pixmaps[url] = pm

    def has(self, url: str) -> bool:
        return url in self._pixmaps

    def load(self, url: str, callback: Callable[[QPixmap], None]) -> None:
        if not url:
            return
        if url in self._pixmaps:
            callback(self._pixmaps[url])
            return

        def done(img) -> None:
            # decoded and shrunk in the background; turning it into a pixmap here is quick, so opening a page
            # full of previews no longer stutters
            pm = QPixmap.fromImage(img) if isinstance(img, QImage) else pixmap_from_bytes(img)
            if not pm.isNull():
                self._pixmaps[url] = pm
                try:
                    callback(pm)
                except RuntimeError:  # the widget was closed meanwhile
                    pass

        self.win.run_bg(lambda: image_from_bytes(gb.fetch_bytes(url)), done, quiet=True, on_error=lambda e: None)
