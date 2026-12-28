"""Centralized timeline image registry and auto-discovery for MARATHA ASTRA.

Reads ONLY from ``static/images/timeline/`` and ``static/assets/timeline/``
(never from other website image directories or external URLs). Never renames,
overwrites, or deletes uploaded files. Prefers ``.webp`` automatically when
multiple formats share a stem.
"""

from __future__ import annotations

import os
import re
from typing import TypedDict

TIMELINE_IMAGE_SUBDIRS = ("images/timeline", "assets/timeline")

# Preferred extension order (optimized WebP first, originals preserved).
_FORMAT_PRIORITY = (".webp", ".avif", ".jpg", ".jpeg", ".png")
_ALLOWED_EXTS = set(_FORMAT_PRIORITY)


class TimelineImageSpec(TypedDict, total=False):
    preferred_stems: tuple[str, ...]
    object_position: str
    kind: str  # "portrait" | "battle" | "fort" | "coronation" | "archival"
    subject_hint: str


# Central mapping keyed by canonical TimelineEvent ID (1..32).
# Object positions are tuned individually after inspecting every image so faces,
# royal headgear, weapons, and fort architecture stay centered in 16:9 frames.
TIMELINE_EVENT_IMAGE_MAP: dict[int, TimelineImageSpec] = {
    1: {
        "preferred_stems": ("shahaji-raje", "shahaji raje", "birth-of-shahaji-raje-bhosale"),
        "object_position": "50% 22%",
        "kind": "portrait",
        "subject_hint": "Shahaji Raje Bhosale",
    },
    2: {
        "preferred_stems": ("battle_of_bhatavadi", "battle-of-bhatvadi", "battle-bhatvadi", "bhatvadi"),
        "object_position": "50% 50%",
        "kind": "battle",
        "subject_hint": "Battle of Bhatvadi",
    },
    3: {
        "preferred_stems": ("birth of chhatrapati shivaji maharaj", "shivaji-birth", "birth-shivaji-maharaj"),
        "object_position": "46% 66%",
        "kind": "fort",
        "subject_hint": "Birthplace Cradle at Shivneri Fort",
    },
    4: {
        "preferred_stems": ("torna-fort", "torna", "capture-of-torna", "torna-capture"),
        "object_position": "50% 48%",
        "kind": "fort",
        "subject_hint": "Torna Fort (Prachandagad)",
    },
    5: {
        "preferred_stems": ("fortification-of-vijaydurg", "vijaydurg-fort", "vijaydurg"),
        "object_position": "50% 58%",
        "kind": "fort",
        "subject_hint": "Vijaydurg Sea Fort",
    },
    6: {
        "preferred_stems": ("sambhaji maharaj", "sambhaji-maharaj", "birth-of-chhatrapati-sambhaji-maharaj"),
        "object_position": "46% 24%",
        "kind": "portrait",
        "subject_hint": "Chhatrapati Sambhaji Maharaj",
    },
    7: {
        "preferred_stems": ("battle-pratapgarh", "battle-of-pratapgad", "pratapgad"),
        "object_position": "50% 24%",
        "kind": "battle",
        "subject_hint": "Battle of Pratapgad",
    },
    8: {
        "preferred_stems": ("battle-pavan-khind", "battle-of-pavan-khind", "pavan-khind"),
        "object_position": "52% 45%",
        "kind": "battle",
        "subject_hint": "Battle of Pavan Khind",
    },
    9: {
        "preferred_stems": ("battle of umberkhind", "battle-umberkhind", "umberkhind"),
        "object_position": "50% 24%",
        "kind": "battle",
        "subject_hint": "Battle of Umberkhind",
    },
    10: {
        "preferred_stems": ("sindhudurg-fort", "sindhudurg-sea-fort", "foundation-of-sindhudurg-sea-fort", "sindhudurg"),
        "object_position": "50% 52%",
        "kind": "fort",
        "subject_hint": "Sindhudurg Sea Fort",
    },
    11: {
        "preferred_stems": ("treaty-of-purandar", "purandar-treaty", "purandar-fort", "purandar"),
        "object_position": "50% 46%",
        "kind": "archival",
        "subject_hint": "Treaty of Purandar",
    },
    12: {
        "preferred_stems": ("agra visit and escape", "agra-escape", "escape-from-agra"),
        "object_position": "50% 42%",
        "kind": "archival",
        "subject_hint": "Agra Visit and Escape",
    },
    13: {
        "preferred_stems": ("recapture-of-sinhagad", "battle-of-sinhagad", "sinhagad-fort", "sinhagad"),
        "object_position": "50% 54%",
        "kind": "fort",
        "subject_hint": "Recapture of Sinhagad (Kondhana)",
    },
    14: {
        "preferred_stems": ("battle-of-salher", "battle-salher", "salher"),
        "object_position": "50% 46%",
        "kind": "battle",
        "subject_hint": "Battle of Salher",
    },
    15: {
        "preferred_stems": ("coronation (rajyabhisheka) at raigad", "shivaji-coronation", "raigad-coronation"),
        "object_position": "50% 58%",
        "kind": "coronation",
        "subject_hint": "Chhatrapati Shivaji Maharaj",
    },
    16: {
        "preferred_stems": ("southern-digvijay", "southern-digvijay-expedition", "gingee-fort", "gingee"),
        "object_position": "48% 36%",
        "kind": "portrait",
        "subject_hint": "Chhatrapati Shivaji Maharaj — Southern Digvijay",
    },
    17: {
        "preferred_stems": ("khanderi-island", "fortification-of-khanderi", "khanderi"),
        "object_position": "50% 52%",
        "kind": "fort",
        "subject_hint": "Khanderi Island Naval Fort",
    },
    18: {
        "preferred_stems": ("passing of chhatrapati shivaji maharaj", "shivaji-passing", "passing-shivaji-maharaj"),
        "object_position": "50% 40%",
        "kind": "archival",
        "subject_hint": "Passing of Chhatrapati Shivaji Maharaj",
    },
    19: {
        "preferred_stems": ("six-year defense of ramsej & goa campaign", "ramsej-defense", "ramsej-goa", "ramsej"),
        "object_position": "50% 50%",
        "kind": "battle",
        "subject_hint": "Six-Year Defense of Ramsej & Goa Campaign",
    },
    20: {
        "preferred_stems": ("battle-of-wai", "battle-wai", "wai"),
        "object_position": "50% 68%",
        "kind": "battle",
        "subject_hint": "Wai Krishna Riverfront",
    },
    21: {
        "preferred_stems": ("execution-of-sambhaji", "sambhaji-martyrdom", "transfer-to-gingee"),
        "object_position": "50% 18%",
        "kind": "fort",
        "subject_hint": "Gingee Citadel (Transfer of Capital)",
    },
    22: {
        "preferred_stems": ("santaji-dhanaji", "kanhoji-angre", "kanhoji-sarkhel"),
        "object_position": "50% 34%",
        "kind": "portrait",
        "subject_hint": "Santaji Ghorpade & Maratha Commanders",
    },
    23: {
        "preferred_stems": ("maharani-tarabai", "regency-of-maharani-tarabai", "tarabai"),
        "object_position": "42% 60%",
        "kind": "portrait",
        "subject_hint": "Maharani Tarabai Bhonsale",
    },
    24: {
        "preferred_stems": ("shahu-maharaj", "chhatrapati-shahu", "coronation-of-shahu"),
        "object_position": "50% 42%",
        "kind": "portrait",
        "subject_hint": "Chhatrapati Shahu I",
    },
    25: {
        "preferred_stems": ("ajnapatra", "ajnapatra-treatise", "chauth-sanads"),
        "object_position": "50% 35%",
        "kind": "archival",
        "subject_hint": "Ajnapatra & 1719 Imperial Sanads",
    },
    26: {
        "preferred_stems": ("bajirao-peshwa", "battle-of-palkhed", "palkhed"),
        "object_position": "50% 44%",
        "kind": "portrait",
        "subject_hint": "Peshwa Bajirao I",
    },
    27: {
        "preferred_stems": ("delhi-raid-bhopal", "bhopal-victory", "delhi-bhopal"),
        "object_position": "50% 44%",
        "kind": "battle",
        "subject_hint": "Delhi Raid & Bhopal Victory",
    },
    28: {
        "preferred_stems": ("expansion-to-attock", "fall-of-vijaydurg", "attock"),
        "object_position": "50% 46%",
        "kind": "archival",
        "subject_hint": "Expansion to Attock",
    },
    29: {
        "preferred_stems": ("third-panipat", "third-battle-of-panipat", "panipat-1761", "panipat"),
        "object_position": "50% 48%",
        "kind": "battle",
        "subject_hint": "Third Battle of Panipat",
    },
    30: {
        "preferred_stems": ("madhavrao-peshwa", "mahadji-shinde", "maratha-resurrection"),
        "object_position": "54% 28%",
        "kind": "portrait",
        "subject_hint": "Mahadji Shinde & Maratha Resurrection",
    },
    31: {
        "preferred_stems": ("treaty-of-salbai", "wadgaon-victory", "salbai", "wadgaon"),
        "object_position": "50% 48%",
        "kind": "archival",
        "subject_hint": "Victory at Wadgaon & Treaty of Salbai",
    },
    32: {
        "preferred_stems": ("anglo-maratha-wars", "third-anglo-maratha-war", "second-third-anglo-maratha"),
        "object_position": "50% 62%",
        "kind": "battle",
        "subject_hint": "Second & Third Anglo-Maratha Wars",
    },
}


def _normalize_stem(text: str) -> str:
    """Normalize filenames and event titles for reliable matching."""
    cleaned = (text or "").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned)
    return cleaned.strip("-")


def scan_timeline_directory(static_folder: str) -> dict[str, tuple[str, str]]:
    """Scan ``static/images/timeline/`` (and ``static/assets/timeline/`` if present).

    Maps each normalized stem to ``(static_rel_path, filename)``.
    When both an optimized ``.webp`` and an original ``.jpg``/``.png`` share the
    same stem, ``.webp`` is selected automatically without touching originals.
    """
    candidates: dict[str, tuple[int, str, str]] = {}
    for subdir in TIMELINE_IMAGE_SUBDIRS:
        folder = os.path.join(static_folder, *subdir.split("/"))
        if not os.path.isdir(folder):
            continue
        for entry in sorted(os.listdir(folder)):
            full_path = os.path.join(folder, entry)
            if not os.path.isfile(full_path):
                continue
            stem, ext = os.path.splitext(entry)
            ext_l = ext.lower()
            if ext_l not in _ALLOWED_EXTS:
                continue
            norm = _normalize_stem(stem)
            if not norm:
                continue
            priority = _FORMAT_PRIORITY.index(ext_l)
            existing = candidates.get(norm)
            if existing is None or priority < existing[0]:
                candidates[norm] = (priority, f"{subdir}/{entry}", entry)

    return {norm: (rel_path, fname) for norm, (_, rel_path, fname) in candidates.items()}


def resolve_timeline_image(
    event_id: int,
    event_title: str,
    available_files: dict[str, tuple[str, str]],
) -> dict[str, str]:
    """Resolve the matching image strictly from the timeline upload folders.

    Returns a dict with ``static_path``, ``filename``, ``object_position``,
    ``kind``, and ``subject_hint``. ``static_path`` is empty when no matching
    uploaded file exists so the caller renders a tasteful placeholder.
    """
    spec = TIMELINE_EVENT_IMAGE_MAP.get(event_id, {})
    object_pos = spec.get("object_position", "50% 28%")
    kind = spec.get("kind", "archival")
    subject_hint = spec.get("subject_hint", "")

    matched_rel = ""
    matched_filename = ""
    # 1. Explicit central mapping stems first (never relies solely on event title).
    for stem in spec.get("preferred_stems", ()):
        norm = _normalize_stem(stem)
        if norm in available_files:
            matched_rel, matched_filename = available_files[norm]
            break

    # 2. Fallback: exact normalized match against the event title for newly added admin events.
    if not matched_rel and event_title:
        norm_title = _normalize_stem(event_title)
        if norm_title in available_files:
            matched_rel, matched_filename = available_files[norm_title]

    return {
        "static_path": matched_rel,
        "filename": matched_filename,
        "object_position": object_pos,
        "kind": kind if matched_rel else "placeholder",
        "subject_hint": subject_hint,
    }
