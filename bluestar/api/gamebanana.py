"""Minimal GameBanana API (apiv11) client using only the standard library.

Endpoints used (all public, no API key needed):
  GET /apiv11/Game/{game}/Subfeed            - front-page style feed
  GET /apiv11/Mod/Index                      - list mods (filter by category)
  GET /apiv11/Mod/Categories                 - category list for a game
  GET /apiv11/Util/Search/Results            - text search
  GET /apiv11/{Model}/{id}/ProfilePage       - full mod details incl. files
  GET https://gamebanana.com/dl/{file_id}    - file download
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import __version__
from .. import games
from ..error import BluestarError

API_ROOT = "https://gamebanana.com/apiv11"
SITE_ROOT = "https://gamebanana.com"
USER_AGENT = f"BluestarManager2/{__version__} (Python urllib)"
PER_PAGE = 15

# Label -> value for the Subfeed "_sSort" parameter
SUBFEED_SORTS = {
    "Featured": "default",
    "Newest": "new",
    "Recently updated": "updated",
}

SUPPORTED_MODELS = {"Mod", "Sound"}
_URL_MODELS = {"mods": "Mod", "sounds": "Sound"}

ProgressFn = Callable[[int, int], None]


class GameBananaError(BluestarError):
    pass


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def _open(url: str, timeout: float):
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"}
    )
    return urllib.request.urlopen(req, timeout=timeout)


def get_json(path: str, params: Optional[dict] = None, timeout: float = 20):
    url = API_ROOT + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with _open(url, timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode("utf-8")).get("_sErrorMessage", "")
        except Exception:
            pass
        msg = f"GameBanana returned HTTP {e.code}"
        raise GameBananaError(f"{msg}: {detail}" if detail else msg) from e
    except urllib.error.URLError as e:
        raise GameBananaError(f"Couldn't reach GameBanana ({e.reason})") from e
    except TimeoutError as e:
        raise GameBananaError("GameBanana took too long to respond") from e
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as e:
        raise GameBananaError("GameBanana returned something that isn't JSON") from e
    if isinstance(data, dict) and data.get("_sErrorCode"):
        raise GameBananaError(data.get("_sErrorMessage") or data["_sErrorCode"])
    return data


def fetch_bytes(url: str, limit: int = 8 * 1024 * 1024, timeout: float = 20) -> bytes:
    try:
        with _open(url, timeout) as resp:
            data = resp.read(limit + 1)
    except (urllib.error.URLError, TimeoutError) as e:
        raise GameBananaError(f"Couldn't download {url}") from e
    if len(data) > limit:
        raise GameBananaError("Response too large")
    return data


# --------------------------------------------------------------------------- #
# Data models
# --------------------------------------------------------------------------- #
def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _image_urls(media, size: str = "220") -> list[str]:
    out = []
    images = (media or {}).get("_aImages") or [] if isinstance(media, dict) else []
    for img in images:
        base = img.get("_sBaseUrl") or ""
        name = img.get(f"_sFile{size}") or img.get("_sFile") or ""
        if base and name:
            out.append(f"{base}/{name}")
    return out


def _category_name(rec: dict) -> str:
    for key in ("_aRootCategory", "_aCategory", "_aSuperCategory"):
        cat = rec.get(key)
        if isinstance(cat, dict) and cat.get("_sName"):
            return cat["_sName"]
    return ""


def _flagged(rec: dict) -> bool:
    return rec.get("_sInitialVisibility") in ("warn", "hide") or bool(
        rec.get("_bHasContentRatings") or rec.get("_aContentRatings")
    )


def html_to_text(s: str) -> str:
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s or "")
    s = re.sub(r"(?i)<li[^>]*>", "  • ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def audio_url(preview_media) -> str:
    """A Sound's preview clip: _aPreviewMedia._aMetadata._sAudioUrl (https only)."""
    if not isinstance(preview_media, dict):
        return ""
    meta = preview_media.get("_aMetadata") or {}
    url = meta.get("_sAudioUrl") if isinstance(meta, dict) else ""
    return url if isinstance(url, str) and url.startswith("https://") else ""


YOUTUBE_RE = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|v/)|youtu\.be/)"
                        r"([A-Za-z0-9_-]{11})")


def youtube_id(url: str) -> str:
    m = YOUTUBE_RE.search(url or "")
    return m.group(1) if m else ""


@dataclass
class ModSummary:
    id: int
    model: str
    name: str
    submitter: str = ""
    category: str = ""
    thumbnail: str = ""
    date_updated: int = 0
    likes: int = 0
    views: int = 0
    url: str = ""
    flagged: bool = False
    audio_url: str = ""            # Sounds: GameBanana's preview clip (.ogg / .mp3)

    @classmethod
    def from_record(cls, r: dict) -> "ModSummary":
        model = r.get("_sModelName") or "Mod"
        mid = _int(r.get("_idRow"))
        thumbs = _image_urls(r.get("_aPreviewMedia"), "220")
        return cls(
            id=mid,
            model=model,
            name=r.get("_sName") or f"{model} {mid}",
            submitter=(r.get("_aSubmitter") or {}).get("_sName", ""),
            category=_category_name(r),
            thumbnail=thumbs[0] if thumbs else "",
            date_updated=_int(r.get("_tsDateUpdated") or r.get("_tsDateModified") or r.get("_tsDateAdded")),
            likes=_int(r.get("_nLikeCount")),
            views=_int(r.get("_nViewCount")),
            url=r.get("_sProfileUrl") or f"{SITE_ROOT}/{model.lower()}s/{mid}",
            flagged=_flagged(r),
            audio_url=audio_url(r.get("_aPreviewMedia")),
        )


@dataclass
class FileInfo:
    id: int
    filename: str
    size: int = 0
    description: str = ""
    date_added: int = 0
    downloads: int = 0
    download_url: str = ""
    md5: str = ""
    analysis: str = ""

    @classmethod
    def from_api(cls, f: dict) -> "FileInfo":
        fid = _int(f.get("_idRow"))
        return cls(
            id=fid,
            filename=f.get("_sFile") or f"file_{fid}",
            size=_int(f.get("_nFilesize")),
            description=f.get("_sDescription") or "",
            date_added=_int(f.get("_tsDateAdded")),
            downloads=_int(f.get("_nDownloadCount")),
            download_url=f.get("_sDownloadUrl") or f"{SITE_ROOT}/dl/{fid}",
            md5=(f.get("_sMd5Checksum") or "").lower(),
            analysis=f.get("_sAnalysisResult") or f.get("_sAnalysisState") or "",
        )

    @property
    def looks_unsafe(self) -> bool:
        return bool(re.search(r"virus|infect|malware|suspicious|trojan", self.analysis, re.I))


@dataclass
class ModDetails:
    id: int
    model: str
    name: str
    submitter: str = ""
    version: str = ""
    summary: str = ""
    description: str = ""
    category: str = ""
    date_updated: int = 0
    likes: int = 0
    views: int = 0
    downloads: int = 0
    url: str = ""
    images: list[str] = field(default_factory=list)
    thumbnail: str = ""
    files: list[FileInfo] = field(default_factory=list)
    flagged: bool = False
    obsolete: bool = False
    game_id: int = 0
    audio_url: str = ""                                   # Sounds: the preview clip
    videos: list[str] = field(default_factory=list)       # embedded media links (YouTube...)

    @classmethod
    def from_api(cls, d: dict, model: str) -> "ModDetails":
        mid = _int(d.get("_idRow"))
        files = [FileInfo.from_api(f) for f in (d.get("_aFiles") or []) if isinstance(f, dict)]
        return cls(
            id=mid,
            model=model,
            name=d.get("_sName") or f"{model} {mid}",
            submitter=(d.get("_aSubmitter") or {}).get("_sName", ""),
            version=d.get("_sVersion") or "",
            summary=d.get("_sDescription") or "",
            description=html_to_text(d.get("_sText") or ""),
            category=_category_name(d),
            date_updated=_int(d.get("_tsDateUpdated") or d.get("_tsDateModified") or d.get("_tsDateAdded")),
            likes=_int(d.get("_nLikeCount")),
            views=_int(d.get("_nViewCount")),
            downloads=_int(d.get("_nDownloadCount")),
            url=d.get("_sProfileUrl") or f"{SITE_ROOT}/{model.lower()}s/{mid}",
            images=_image_urls(d.get("_aPreviewMedia"), "530"),
            thumbnail=next(iter(_image_urls(d.get("_aPreviewMedia"), "100")), ""),
            files=files,
            flagged=_flagged(d),
            obsolete=bool(d.get("_bIsObsolete")),
            game_id=_int((d.get("_aGame") or {}).get("_idRow")),
            audio_url=audio_url(d.get("_aPreviewMedia")),
            videos=[u for u in (d.get("_aEmbeddedMedia") or []) if isinstance(u, str) and u.startswith("http")],
        )

    @property
    def latest_file(self) -> Optional[FileInfo]:
        if not self.files:
            return None
        return max(self.files, key=lambda f: (f.date_added, f.id))


@dataclass
class Category:
    id: int
    name: str
    count: int = 0
    parent_id: int = 0


@dataclass
class Page:
    items: list[ModSummary]
    page: int
    is_last: bool
    total: int = 0


def _page_from(data, page: int) -> Page:
    records = (data or {}).get("_aRecords") or [] if isinstance(data, dict) else []
    meta = (data or {}).get("_aMetadata") or {} if isinstance(data, dict) else {}
    items = [
        ModSummary.from_record(r)
        for r in records
        if isinstance(r, dict) and (r.get("_sModelName") or "Mod") in SUPPORTED_MODELS
    ]
    is_last = bool(meta.get("_bIsComplete")) if "_bIsComplete" in meta else len(records) < PER_PAGE
    return Page(items=items, page=page, is_last=is_last, total=_int(meta.get("_nRecordCount")))


# --------------------------------------------------------------------------- #
# API calls
# --------------------------------------------------------------------------- #
# Sections a user can browse (label -> GameBanana model)
SECTIONS = {"Mods": "Mod", "Sounds & voice lines": "Sound"}


def browse(page: int = 1, sort: str = "default", game_id: Optional[int] = None, model: str = "Mod") -> Page:
    data = get_json(
        f"/Game/{game_id or games.active().gb_game_id}/Subfeed",
        {"_nPage": page, "_sSort": sort, "_csvModelInclusions": model},
    )
    return _page_from(data, page)


def list_category(category_id: int, page: int = 1, game_id: Optional[int] = None, model: str = "Mod") -> Page:
    data = get_json(
        f"/{model}/Index",
        {
            "_nPage": page,
            "_nPerpage": PER_PAGE,
            "_aFilters[Generic_Game]": game_id or games.active().gb_game_id,
            "_aFilters[Generic_Category]": category_id,
        },
    )
    return _page_from(data, page)


def search(query: str, page: int = 1, game_id: Optional[int] = None, model: str = "Mod") -> Page:
    data = get_json(
        "/Util/Search/Results",
        {
            "_sModelName": model,
            "_sOrder": "best_match",
            "_idGameRow": game_id or games.active().gb_game_id,
            "_sSearchString": query,
            "_csvFields": "name,description,article,attribs,studio,owner,credits",
            "_nPage": page,
        },
    )
    return _page_from(data, page)


def get_categories(game_id: Optional[int] = None, model: str = "Mod") -> list[Category]:
    data = get_json(
        f"/{model}/Categories",
        {"_idGameRow": game_id or games.active().gb_game_id, "_sSort": "a_to_z", "_bShowEmpty": "true"},
    )
    if isinstance(data, dict):
        data = data.get("_aRecords") or []
    out = []
    for c in data or []:
        if isinstance(c, dict) and c.get("_idRow"):
            out.append(
                Category(
                    id=_int(c["_idRow"]),
                    name=c.get("_sName") or str(c["_idRow"]),
                    count=_int(c.get("_nItemCount")),
                    parent_id=_int(c.get("_idParentCategoryRow")),
                )
            )
    return out


def file_key(filename: str) -> str:
    """Name of a file without extension/version, so 'Shadow_Voice_v2.zip' and
    'Shadow_Voice_v3.zip' are recognised as versions of the same file."""
    stem = re.sub(r"\.(zip|7z|rar|pak|wav|mp3)$", "", (filename or "").lower())
    stem = re.sub(r"_[0-9a-f]{5,}$", "", stem)
    stem = re.sub(r"[\s_.-]*v?\d+(\.\d+)*[a-z]?$", "", stem)
    stem = re.sub(r"[\s_.-]+", " ", stem).strip()
    return stem or (filename or "").lower()


def get_profile_raw(mod_id: int, model: str = "Mod") -> dict:
    if model not in SUPPORTED_MODELS:
        raise GameBananaError(f"Unsupported GameBanana section: {model}")
    data = get_json(f"/{model}/{int(mod_id)}/ProfilePage")
    if not isinstance(data, dict):
        raise GameBananaError("Unexpected response for mod details")
    return data


def get_details(mod_id: int, model: str = "Mod") -> ModDetails:
    return ModDetails.from_api(get_profile_raw(mod_id, model), model)


def parse_mod_ref(text: str) -> Optional[tuple[str, int]]:
    """Accepts '12345', 'https://gamebanana.com/mods/12345', '.../sounds/123'."""
    text = (text or "").strip()
    if text.isdigit():
        return "Mod", int(text)
    m = re.search(r"gamebanana\.com/(mods|sounds)/(?:download/)?(\d+)", text, re.I)
    if m:
        return _URL_MODELS[m.group(1).lower()], int(m.group(2))
    return None


def parse_mod_refs(text: str) -> list[tuple[str, int]]:
    """All GameBanana mod/sound links (or bare ids, one per line) in a block of text, in order, no repeats."""
    out: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for m in re.finditer(r"gamebanana\.com/(mods|sounds)/(?:download/)?(\d+)|^\s*(\d{3,9})\s*$",
                         text or "", re.I | re.M):
        ref = (_URL_MODELS[m.group(1).lower()], int(m.group(2))) if m.group(1) else ("Mod", int(m.group(3)))
        if ref not in seen:
            seen.add(ref)
            out.append(ref)
    return out


def _safe_filename(name: str, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return name or fallback


def download_file(
    file: FileInfo,
    dest_dir: Path,
    progress: Optional[ProgressFn] = None,
    cancel=None,
    chunk: int = 64 * 1024,
) -> Path:
    """Stream a GameBanana file to dest_dir, verifying its MD5 when available."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / _safe_filename(file.filename, f"file_{file.id}")
    part = target.with_name(target.name + ".part")
    digest = hashlib.md5()
    req = urllib.request.Request(file.download_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
            total = _int(resp.headers.get("Content-Length")) or file.size
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise GameBananaError("Download cancelled")
                buf = resp.read(chunk)
                if not buf:
                    break
                out.write(buf)
                digest.update(buf)
                done += len(buf)
                if progress:
                    progress(done, total)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        part.unlink(missing_ok=True)
        raise GameBananaError(f"Download failed: {getattr(e, 'reason', e)}") from e
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if file.md5 and digest.hexdigest() != file.md5:
        part.unlink(missing_ok=True)
        raise GameBananaError("Downloaded file is corrupted (checksum mismatch). Try again.")
    os.replace(part, target)
    return target
