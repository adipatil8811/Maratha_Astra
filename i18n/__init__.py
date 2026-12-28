"""Centralized localization engine for MARATHA ASTRA (English & Marathi)."""

from __future__ import annotations

from flask import g, has_request_context, request, session

from i18n.content_mr import CONTENT_MR
from i18n.taxonomy_mr import TAXONOMY_MR
from i18n.translations_en import TRANSLATIONS_EN
from i18n.translations_mr import TRANSLATIONS_MR

SUPPORTED_LANGUAGES = ("en", "mr")
DEFAULT_LANGUAGE = "en"

TRANSLATIONS = {
    "en": TRANSLATIONS_EN,
    "mr": TRANSLATIONS_MR,
}

# Subset of translation keys exposed to client-side JS components.
_JS_KEYS = (
    "search.prompt_min",
    "search.searching",
    "search.unavailable",
    "search.network_error",
    "search.no_results",
    "search.type_weapon",
    "search.type_warrior",
    "search.type_fort",
    "search.type_battle",
    "common.show_more",
    "common.show_less",
    "common.showing_all",
    "common.showing_partial",
    "common.visual_unavailable",
    "common.preserved_record",
    "common.noun_events",
    "common.noun_sites",
    "viewer.init",
    "viewer.hint",
    "viewer.switch_to_ai",
    "viewer.switch_to_local",
    "viewer.switch_to_sketchfab",
    "viewer.engine_ai",
    "viewer.engine_local",
    "viewer.engine_sketchfab",
    "viewer.missing_model_msg",
    "viewer.fetch_error",
    "viewer.error_title",
    "viewer.error_msg",
    "viewer.error_webgl",
    "viewer.retry",
    "admin.ai3d_preview",
    "admin.ai3d_hide_preview",
    "admin.ai3d_status_none",
    "admin.ai3d_status_pending",
    "admin.ai3d_status_processing",
    "admin.ai3d_status_completed",
    "admin.ai3d_status_rejected",
    "admin.ai3d_status_failed",
    "common.learn_more",
    "common.explore_more",
    "common.close_details",
    "common.back_to_overview",
    "filter.category_prefix",
    "filter.era_prefix",
    "filter.search_prefix",
    "filter.type_prefix",
    "modal.photo_title",
    "chronicles.chapter_label",
    "chronicles.explore_event",
    "chronicles.close_event",
    "chronicles.map_fullscreen",
    "chronicles.map_exit_fullscreen",
    "chronicles.map_event_count",
    "chronicles.modal_date",
    "chronicles.modal_certainty",
    "chronicles.modal_location",
    "chronicles.modal_coords",
    "chronicles.modal_explanation",
    "chronicles.modal_related",
    "chronicles.modal_sources",
    "chronicles.modal_source_link",
    "chronicles.approx_badge",
    "chronicles.confirmed_badge",
    "timeline.personality",
    "timeline.campaign",
    "timeline.fort",
    "scroll.progress_label",
    "scroll.portrait_authenticity",
    "scroll.placeholder_caption",
    "scroll.significance_label",
    "scroll.related_personalities",
    "scroll.related_locations",
    "scroll.archival_gallery",
    "scroll.open_dossier",
    "scroll.empty_era",
    "scroll.pre_context",
    "forts.explore_fort",
    "forts.load_more",
    "forts.loading_more",
    "forts.showing_progress",
    "forts.fallback_caption",
)


def normalize_lang(raw_lang: str | None) -> str:
    val = (raw_lang or "").strip().lower()
    return val if val in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def detect_request_lang() -> str:
    """Resolve current language from query param, session, or cookie (default: en)."""
    if not has_request_context():
        return DEFAULT_LANGUAGE

    q_lang = request.args.get("lang")
    if q_lang and q_lang.strip().lower() in SUPPORTED_LANGUAGES:
        return q_lang.strip().lower()

    s_lang = session.get("lang")
    if s_lang and s_lang in SUPPORTED_LANGUAGES:
        return s_lang

    c_lang = request.cookies.get("ma_lang")
    if c_lang and c_lang.strip().lower() in SUPPORTED_LANGUAGES:
        return c_lang.strip().lower()

    return DEFAULT_LANGUAGE


def get_current_lang() -> str:
    if has_request_context() and hasattr(g, "lang") and g.lang in SUPPORTED_LANGUAGES:
        return g.lang
    return detect_request_lang()


def t(key: str, lang: str | None = None, **kwargs) -> str:
    """Translate a stable UI key into the active language with safe English fallback."""
    active = normalize_lang(lang or get_current_lang())
    text = TRANSLATIONS.get(active, {}).get(key)
    if text is None:
        text = TRANSLATIONS_EN.get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError, IndexError):
            return text
    return text


def t_val(value: str | None, lang: str | None = None) -> str:
    """Translate canonical taxonomy values (categories, roles, fort types, etc.)."""
    raw = (value or "").strip()
    if not raw:
        return ""
    active = normalize_lang(lang or get_current_lang())
    if active != "mr":
        return raw
    return TAXONOMY_MR.get(raw, raw)


def loc(obj, field: str, lang: str | None = None) -> str:
    """Resolve localized dynamic content from a database model instance.

    Resolution order when lang == 'mr':
    1. Explicit `<field>_mr` column on the model (admin-authored Marathi text).
    2. Curated `CONTENT_MR` dictionary entry keyed by `(tablename, slug)`.
    3. Graceful fallback to the original English `<field>` column.
    """
    if obj is None:
        return ""
    english_val = getattr(obj, field, "") or ""
    active = normalize_lang(lang or get_current_lang())
    if active != "mr":
        return english_val

    mr_override = getattr(obj, f"{field}_mr", None)
    if isinstance(mr_override, str) and mr_override.strip():
        return mr_override.strip()

    tablename = getattr(obj, "__tablename__", "")
    slug = getattr(obj, "slug", "") or str(getattr(obj, "id", ""))
    if tablename and slug:
        entry = CONTENT_MR.get((tablename, slug))
        if entry and entry.get(field):
            return entry[field]

    return english_val


def matching_content_slugs(tablename: str, query_text: str) -> list[str]:
    """Return slugs from CONTENT_MR matching a search query in curated Marathi fields."""
    needle = (query_text or "").strip().lower()
    if not needle:
        return []
    matched = []
    for (tbl, slug), fields in CONTENT_MR.items():
        if tbl != tablename:
            continue
        if any(needle in (val or "").lower() for val in fields.values()):
            matched.append(slug)
    return matched


def matching_taxonomy_keys(query_text: str) -> list[str]:
    """Return canonical English taxonomy keys whose Marathi label matches query_text."""
    needle = (query_text or "").strip().lower()
    if not needle:
        return []
    return [
        eng_key
        for eng_key, mr_val in TAXONOMY_MR.items()
        if needle in (mr_val or "").lower()
    ]


def get_js_bundle(lang: str | None = None) -> dict[str, str]:
    active = normalize_lang(lang or get_current_lang())
    return {k: t(k, lang=active) for k in _JS_KEYS}
