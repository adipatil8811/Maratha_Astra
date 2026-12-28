import logging
import os
import urllib.error
import urllib.request
from xml.sax.saxutils import escape as xml_escape

from flask import Response, abort, current_app, jsonify, render_template, request, url_for
from sqlalchemy import text
from sqlalchemy.orm import joinedload

from i18n import get_current_lang, loc, matching_content_slugs, matching_taxonomy_keys, t, t_val
from models import (
    Battle,
    Fort,
    HeritageTopic,
    HistoricalDocument,
    HistoricalLocation,
    HistoricalPeriod,
    MediaAsset,
    TimelineEvent,
    Warrior,
    WeaponArtifact,
    db,
)
from security import escape_like, is_valid_png_bytes, sanitize_external_url
from timeline_images import resolve_timeline_image, scan_timeline_directory

logger = logging.getLogger(__name__)

CARTO_STYLE_TEMPLATES = {
    "voyager": "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key={key}",
    "dark_all": "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png?key={key}",
}


def _client_ip() -> str:
    return (request.remote_addr or "unknown").strip()


def _canonical_origin() -> str:
    configured = (current_app.config.get("SITE_CANONICAL_ORIGIN") or "").rstrip("/")
    return configured or request.url_root.rstrip("/")


def _count_cached_tiles(cache_root: str) -> int:
    count = 0
    if not os.path.isdir(cache_root):
        return 0
    for _, _, files in os.walk(cache_root):
        count += len(files)
    return count


WARRIOR_LOCAL_PORTRAITS = {
    "chhatrapati-rajaram-maharaj": "images/warriors/Chhatrapati Rajaram Maharaj.jpeg",
    "peshwa-balaji-vishwanath": "images/warriors/Peshwa Balaji Vishwanath Bhat.jpeg",
    "peshwa-balaji-bajirao": "images/warriors/eshwa Balaji Bajirao (Nanasaheb).jpg",
    "tanaji-malusare": "images/warriors/Subhedar Tanaji Malusare.jpg",
    "baji-prabhu-deshpande": "images/warriors/Baji Prabhu Deshpande.jpg",
    "murarbaji-deshpande": "images/warriors/Murarbaji Deshpande.jpg",
    "yesaji-kank": "images/warriors/Yesaji Kank.jpeg",
    "netaji-palkar": "images/warriors/Netaji Palkar.webp",
    "hambirrao-mohite": "images/warriors/Hambirrao Mohite.jpeg",
    "jivaji-mahale": "images/warriors/Jivaji Mahale .jpeg",
    "suryaji-kakade": "images/warriors/Suryaji Kakade.jpg",
    "shahaji-raje-bhosale": "images/warriors/Shahaji Raje .jpeg",
    "rajmata-jijabai": "images/warriors/Rajmata Jijabai .jpeg",
    "mahadji-shinde": "images/warriors/Mahadji Shinde .jpg",
}


def _is_valid_local_warrior_portrait(relative: str) -> bool:
    """Check that a portrait path resolves to a readable image in the local collection."""
    relative = (relative or "").replace("\\", "/").strip()
    if not relative.startswith("images/warriors/"):
        return False

    static_root = os.path.realpath(current_app.static_folder or "")
    image_path = os.path.realpath(os.path.join(static_root, relative))
    try:
        if os.path.commonpath((static_root, image_path)) != static_root:
            return False
        if not os.path.isfile(image_path) or os.path.getsize(image_path) < 16:
            return False
        with open(image_path, "rb") as image_file:
            header = image_file.read(12)
    except (OSError, ValueError):
        return False

    return (
        header.startswith(b"\xff\xd8\xff")
        or header.startswith(b"\x89PNG\r\n\x1a\n")
        or (header.startswith(b"RIFF") and header[8:12] == b"WEBP")
    )


WARRIOR_PORTRAIT_FOCUS = {
    "chhatrapati-shahu-maharaj": "warrior-portrait--right",
    "ahilyabai-holkar": "warrior-portrait--left",
    "maharani-tarabai": "warrior-portrait--mid",
    "hambirrao-mohite": "warrior-portrait--hambirrao",
}


def _warrior_portrait_path(warrior: Warrior) -> str:
    """Prefer a valid DB path, then use the curated local slug-to-file mapping."""
    candidates = (
        warrior.portrait_path,
        WARRIOR_LOCAL_PORTRAITS.get(warrior.slug, ""),
    )
    for candidate in candidates:
        if _is_valid_local_warrior_portrait(candidate):
            return candidate.strip()
    return ""


def _attach_warrior_display_media(warrior: Warrior) -> str:
    """Attach resolved public portrait path and CSS focal class on a warrior record."""
    portrait_path = _warrior_portrait_path(warrior)
    warrior.public_portrait_path = portrait_path
    warrior.portrait_focus_class = WARRIOR_PORTRAIT_FOCUS.get(warrior.slug, "")
    return portrait_path


def register_public_routes(bp):
    @bp.route("/health")
    def health_check():
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({"status": "ok"}), 200
        except Exception:
            logger.exception("Health check database failure")
            return jsonify({"status": "error"}), 503

    @bp.route("/robots.txt")
    def robots_txt():
        origin = _canonical_origin()
        lines = [
            "User-agent: *",
            "Allow: /",
            "Disallow: /admin/",
            "Disallow: /api/",
            "Disallow: /tiles/",
            f"Sitemap: {origin}/sitemap.xml",
            "",
        ]
        return Response("\n".join(lines), mimetype="text/plain; charset=utf-8")

    @bp.route("/sitemap.xml")
    def sitemap_xml():
        origin = _canonical_origin()
        urls = [
            (url_for("public.home"), "1.0", "weekly"),
            (url_for("public.models_exhibition"), "0.9", "weekly"),
            (url_for("public.artifacts_index"), "0.8", "weekly"),
            (url_for("public.warriors_index"), "0.9", "weekly"),
            (url_for("public.battles_index"), "0.8", "weekly"),
            (url_for("public.forts_index"), "0.9", "weekly"),
            (url_for("public.maratha_empire"), "0.8", "monthly"),
            (url_for("public.naval_history"), "0.8", "monthly"),
            (url_for("public.administration_culture"), "0.8", "monthly"),
            (url_for("public.timeline_page"), "0.8", "monthly"),
            (url_for("public.about_museum"), "0.5", "monthly"),
        ]

        for (slug,) in WeaponArtifact.query.with_entities(WeaponArtifact.slug).filter_by(is_published=True).order_by(WeaponArtifact.display_order.asc()).all():
            urls.append((url_for("public.artifact_detail", slug=slug), "0.8", "monthly"))
        for (slug,) in Warrior.query.with_entities(Warrior.slug).filter_by(is_published=True).order_by(Warrior.display_order.asc()).all():
            urls.append((url_for("public.warrior_detail", slug=slug), "0.8", "monthly"))
        for (slug,) in Fort.query.with_entities(Fort.slug).filter_by(is_published=True).order_by(Fort.display_order.asc()).all():
            urls.append((url_for("public.fort_detail", slug=slug), "0.8", "monthly"))
        for (slug,) in Battle.query.with_entities(Battle.slug).filter_by(is_published=True).order_by(Battle.year.asc()).all():
            urls.append((url_for("public.battle_detail", slug=slug), "0.8", "monthly"))

        xml_parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        ]
        for path, priority, changefreq in urls:
            loc = xml_escape(f"{origin}{path}")
            xml_parts.append(
                f"  <url><loc>{loc}</loc><changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
            )
        xml_parts.append("</urlset>")
        return Response("\n".join(xml_parts), mimetype="application/xml; charset=utf-8")

    @bp.route("/")
    def home():
        featured_weapons = (
            WeaponArtifact.query.filter_by(is_published=True)
            .order_by(WeaponArtifact.is_featured.desc(), WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc())
            .all()
        )
        featured_warriors = []
        for warrior in (
            Warrior.query.filter_by(is_published=True)
            .order_by(Warrior.is_featured.desc(), Warrior.display_order.asc(), Warrior.id.asc())
            .all()
        ):
            if _attach_warrior_display_media(warrior):
                featured_warriors.append(warrior)
        featured_forts = (
            Fort.query.filter_by(is_published=True)
            .order_by(Fort.is_featured.desc(), Fort.display_order.asc(), Fort.id.asc())
            .all()
        )
        featured_battles = (
            Battle.query.filter_by(is_published=True)
            .order_by(Battle.is_featured.desc(), Battle.year.asc(), Battle.display_order.asc())
            .all()
        )
        counts = {
            "weapons": len(featured_weapons),
            "maratha_weapons": sum(
                1 for w in featured_weapons if "maratha" in (w.origin_classification or "").lower()
            ),
            "warriors": len(featured_warriors),
            "forts": Fort.query.filter(
                Fort.is_published.is_(True),
                ~Fort.district_region.ilike("%Tamil Nadu%"),
            ).count(),
            "battles": len(featured_battles),
            "locations": HistoricalLocation.query.filter_by(is_published=True).count(),
        }
        return render_template(
            "index.html",
            featured=featured_weapons,
            hero_relics=[
                w for slug in ("dhal-shield", "katar", "kulah-khud", "tabar-axe", "wagh-nakh", "pata-dandpatta", "bichwa", "firangi-sword")
                for w in featured_weapons if w.slug == slug and w.primary_photo_path
            ],
            featured_warriors=featured_warriors,
            featured_forts=featured_forts,
            featured_battles=featured_battles,
            total_count=counts["weapons"],
            maratha_count=counts["maratha_weapons"],
            counts=counts,
        )

    # ---------------- Shared Weapon & Heritage Filter Helpers ----------------

    def _extract_weapon_filters():
        category_filter = (request.args.get("category") or "").strip()[:80]
        origin_filter = (request.args.get("origin") or "").strip()[:40]
        search_q = (request.args.get("q") or "").strip()[:100]

        query = WeaponArtifact.query.filter_by(is_published=True)
        if category_filter:
            query = query.filter(WeaponArtifact.category == category_filter)
        if origin_filter == "maratha":
            query = query.filter(WeaponArtifact.origin_classification.ilike("%Maratha%"))
        elif origin_filter == "broader":
            query = query.filter(~WeaponArtifact.origin_classification.ilike("%Maratha-Associated%"))
        if search_q:
            like = f"%{escape_like(search_q)}%"
            mr_slugs = matching_content_slugs("weapon_artifacts", search_q)
            cond = (
                WeaponArtifact.name.ilike(like, escape="\\")
                | WeaponArtifact.name_mr.ilike(like, escape="\\")
                | WeaponArtifact.subtitle.ilike(like, escape="\\")
                | WeaponArtifact.subtitle_mr.ilike(like, escape="\\")
                | WeaponArtifact.short_description.ilike(like, escape="\\")
                | WeaponArtifact.short_description_mr.ilike(like, escape="\\")
                | WeaponArtifact.origin_classification.ilike(like, escape="\\")
                | WeaponArtifact.category.ilike(like, escape="\\")
            )
            if mr_slugs:
                cond = cond | WeaponArtifact.slug.in_(mr_slugs)
            query = query.filter(cond)

        artifacts = query.order_by(
            WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()
        ).all()

        categories = [
            row[0]
            for row in WeaponArtifact.query.with_entities(WeaponArtifact.category)
            .filter_by(is_published=True)
            .distinct()
            .order_by(WeaponArtifact.category.asc())
            .all()
            if row[0]
        ]

        return artifacts, categories, category_filter, origin_filter, search_q

    def _canonical_fort_region(raw_region: str) -> str:
        raw = (raw_region or "").strip()
        if not raw:
            return ""
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        district_part = ""
        for p in parts:
            cleaned = p.split("(")[0].strip()
            if "District" in cleaned:
                district_part = cleaned
                break
        if district_part:
            state = parts[-1] if len(parts) > 1 else ""
            if state and state.lower() != "maharashtra":
                return f"{district_part}, {state}"
            return district_part
        return raw.split("(")[0].strip()

    # ---------------- Weapons 3D Exhibition & Catalogue ----------------

    @bp.route("/models")
    def models_exhibition():
        artifacts, categories, category_filter, origin_filter, search_q = _extract_weapon_filters()
        return render_template(
            "models.html",
            artifacts=artifacts,
            categories=categories,
            selected_category=category_filter,
            selected_origin=origin_filter,
            search_q=search_q,
        )

    @bp.route("/artifacts")
    def artifacts_index():
        artifacts, categories, category_filter, origin_filter, search_q = _extract_weapon_filters()
        return render_template(
            "artifacts.html",
            artifacts=artifacts,
            categories=categories,
            selected_category=category_filter,
            selected_origin=origin_filter,
            search_q=search_q,
        )

    @bp.route("/artifacts/<slug>")
    def artifact_detail(slug):
        artifact = (
            WeaponArtifact.query.options(joinedload(WeaponArtifact.photos))
            .filter_by(slug=slug, is_published=True)
            .first()
        )
        if not artifact:
            abort(404)

        all_items = (
            WeaponArtifact.query.with_entities(WeaponArtifact.id, WeaponArtifact.name, WeaponArtifact.slug)
            .filter_by(is_published=True)
            .order_by(WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc())
            .all()
        )
        idx = next((i for i, a in enumerate(all_items) if a.id == artifact.id), 0)
        prev_artifact = all_items[idx - 1] if idx > 0 else None
        next_artifact = all_items[idx + 1] if idx + 1 < len(all_items) else None

        existing_paths = {p.image_path for p in artifact.photos if p.image_path}
        if artifact.primary_photo_path:
            existing_paths.add(artifact.primary_photo_path)
        extra_media = [
            m
            for m in MediaAsset.query.filter_by(
                subject_type="weapon", subject_slug=artifact.slug, is_placeholder=False
            ).all()
            if m.file_path and m.file_path not in existing_paths
        ]

        published_warriors = [w for w in artifact.associated_warriors if w.is_published]

        return render_template(
            "artifact_detail.html",
            artifact=artifact,
            published_warriors=published_warriors,
            prev_artifact=prev_artifact,
            next_artifact=next_artifact,
            extra_media=extra_media,
        )

    def _serialize_weapon_3d_spec(artifact: WeaponArtifact, lang: str) -> dict:
        method = artifact.active_render_method
        glb_rel = artifact.available_glb_path
        glb_url = url_for("static", filename=glb_rel) if glb_rel else ""
        sf_url = artifact.sketchfab_embed_url or ""
        return {
            "id": artifact.id,
            "slug": artifact.slug,
            "name": loc(artifact, "name", lang=lang),
            "subtitle": loc(artifact, "subtitle", lang=lang),
            "category": t_val(artifact.category, lang=lang),
            "origin_classification": t_val(artifact.origin_classification, lang=lang),
            "is_maratha": "Maratha" in (artifact.origin_classification or ""),
            "era": loc(artifact, "era", lang=lang),
            "region": loc(artifact, "region", lang=lang),
            "materials": loc(artifact, "materials", lang=lang),
            "dimensions": loc(artifact, "dimensions", lang=lang),
            "short_description": loc(artifact, "short_description", lang=lang),
            "render_method": method,
            "glb_url": glb_url,
            "local_model_path": artifact.active_glb_path,
            "sketchfab_embed_url": sf_url,
            "has_dual_models": bool(artifact.has_dual_models),
            "is_ai_generated": bool(method == "ai_glb" and artifact.is_ai_generated),
            "ai_badge_label": t("viewer.ai_badge", lang=lang) if (method == "ai_glb" and artifact.is_ai_generated) else "",
            "labels": {
                "loading": t("viewer.loading", lang=lang),
                "reset_camera": t("viewer.reset_camera", lang=lang),
                "auto_rotate": t("viewer.auto_rotate", lang=lang),
                "zoom_in": t("viewer.zoom_in", lang=lang),
                "zoom_out": t("viewer.zoom_out", lang=lang),
                "wireframe": t("viewer.wireframe", lang=lang),
                "fullscreen": t("viewer.fullscreen", lang=lang),
                "engine_pending": t("viewer.engine_pending", lang=lang),
                "spec_era": t("artifact_detail.spec_era", lang=lang),
                "spec_materials": t("artifact_detail.spec_materials", lang=lang),
                "spec_dimensions": t("artifact_detail.spec_dimensions", lang=lang),
                "license": t("artifact_detail.license", lang=lang),
                "source": t("common.source", lang=lang),
            },
            "model_attribution": artifact.model_attribution or t("brand.title", lang=lang),
            "model_license": artifact.model_license or "",
            "model_source_url": sanitize_external_url(artifact.model_source_url),
            "primary_photo_url": url_for("static", filename=artifact.primary_photo_path) if artifact.primary_photo_path else "",
            "primary_photo_attribution": artifact.primary_photo_attribution or "",
            "detail_url": url_for("public.artifact_detail", slug=artifact.slug),
            "viewer_url": url_for("public.artifact_3d_viewer", slug=artifact.slug),
        }

    @bp.route("/artifacts/<slug>/3d")
    def artifact_3d_viewer(slug):
        artifact = WeaponArtifact.query.filter_by(slug=slug, is_published=True).first_or_404()
        return render_template("weapon_3d_viewer.html", artifact=artifact)

    @bp.route("/api/artifacts/<int:artifact_id>/3d")
    def api_artifact_3d_model(artifact_id: int):
        artifact = WeaponArtifact.query.filter_by(id=artifact_id, is_published=True).first_or_404()
        return jsonify(_serialize_weapon_3d_spec(artifact, get_current_lang()))

    @bp.route("/api/artifacts")
    def api_artifacts():
        artifacts = (
            WeaponArtifact.query.filter_by(is_published=True)
            .order_by(WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc())
            .all()
        )
        return jsonify([
            {
                "id": a.id,
                "name": loc(a, "name"),
                "slug": a.slug,
                "subtitle": loc(a, "subtitle"),
                "category": t_val(a.category),
                "origin_classification": t_val(a.origin_classification),
                "render_method": a.active_render_method,
                "is_ai_generated": bool(a.active_render_method == "ai_glb" and a.is_ai_generated),
                "sketchfab_embed_url": a.sketchfab_embed_url,
                "local_model_path": a.active_glb_path,
                "model_attribution": a.model_attribution,
                "primary_photo_path": a.primary_photo_path,
            }
            for a in artifacts
        ])

    # ---------------- Section A: The Maratha Empire ----------------

    @bp.route("/empire")
    def maratha_empire():
        periods = HistoricalPeriod.query.order_by(
            HistoricalPeriod.start_year.asc(), HistoricalPeriod.display_order.asc()
        ).all()
        topics = HeritageTopic.query.filter_by(
            section_group="empire", is_published=True
        ).order_by(HeritageTopic.display_order.asc()).all()
        naval_topics = HeritageTopic.query.filter_by(
            section_group="naval", is_published=True
        ).order_by(HeritageTopic.display_order.asc()).all()
        documents = HistoricalDocument.query.filter_by(is_published=True).order_by(
            HistoricalDocument.display_order.asc()
        ).all()
        return render_template(
            "empire.html",
            periods=periods,
            topics=topics,
            naval_topics=naval_topics,
            documents=documents,
        )

    # ---------------- Section B: Great Maratha Warriors ----------------

    @bp.route("/warriors")
    def warriors_index():
        role_filter = (request.args.get("role") or "").strip()[:80]
        period_slug = (request.args.get("period") or "").strip()[:120]
        search_q = (request.args.get("q") or "").strip()[:100]

        query = Warrior.query.filter_by(is_published=True)
        if role_filter:
            role_like = f"%{escape_like(role_filter)}%"
            query = query.filter(
                (Warrior.role_category == role_filter)
                | Warrior.role_tags.ilike(role_like, escape="\\")
            )
        if period_slug:
            period_obj = HistoricalPeriod.query.filter_by(slug=period_slug).first()
            if period_obj:
                query = query.filter(Warrior.period_id == period_obj.id)
        if search_q:
            like = f"%{escape_like(search_q)}%"
            search_condition = (
                Warrior.name.ilike(like, escape="\\")
                | Warrior.historical_title.ilike(like, escape="\\")
                | Warrior.introduction.ilike(like, escape="\\")
                | Warrior.role_tags.ilike(like, escape="\\")
            )
            mr_slugs = matching_content_slugs("warriors", search_q)
            if mr_slugs:
                search_condition = search_condition | Warrior.slug.in_(mr_slugs)
            query = query.filter(search_condition)

        warriors = []
        for warrior in query.order_by(Warrior.display_order.asc(), Warrior.id.asc()).all():
            if _attach_warrior_display_media(warrior):
                warriors.append(warrior)
        periods = HistoricalPeriod.query.order_by(HistoricalPeriod.start_year.asc()).all()
        db_roles = {warrior.role_category for warrior in warriors if warrior.role_category}
        canonical_roles = [
            "Rulers",
            "Military Commanders",
            "Naval Leaders",
            "Women in Maratha History",
            "Administrators",
            "Diplomats",
            "Regional Leaders",
        ]
        role_choices = [r for r in canonical_roles if r in db_roles] + sorted(
            r for r in db_roles if r not in canonical_roles
        )
        return render_template(
            "warriors.html",
            warriors=warriors,
            periods=periods,
            role_choices=role_choices,
            selected_role=role_filter,
            selected_period=period_slug,
            search_q=search_q,
        )

    @bp.route("/warriors/<slug>")
    def warrior_detail(slug):
        warrior = (
            Warrior.query.options(
                joinedload(Warrior.period),
                joinedload(Warrior.battles),
                joinedload(Warrior.forts),
                joinedload(Warrior.weapons),
                joinedload(Warrior.related_warriors),
            )
            .filter_by(slug=slug, is_published=True)
            .first()
        )
        if not warrior:
            abort(404)

        _attach_warrior_display_media(warrior)

        media_gallery = MediaAsset.query.filter_by(
            subject_type="warrior", subject_slug=warrior.slug, is_placeholder=False
        ).all()

        return render_template(
            "warrior_detail.html",
            warrior=warrior,
            published_battles=[b for b in warrior.battles if b.is_published],
            published_forts=[f for f in warrior.forts if f.is_published],
            published_weapons=[wp for wp in warrior.weapons if wp.is_published],
            published_related=[rw for rw in warrior.related_warriors if rw.is_published],
            media_gallery=media_gallery,
        )

    # ---------------- Section C: Historical Battles & Campaigns ----------------

    @bp.route("/battles")
    def battles_index():
        campaign_type = (request.args.get("type") or "").strip()[:80]
        period_slug = (request.args.get("period") or "").strip()[:120]
        search_q = (request.args.get("q") or "").strip()[:100]

        query = Battle.query.filter_by(is_published=True)
        if campaign_type:
            query = query.filter(Battle.campaign_type == campaign_type)
        if period_slug:
            period_obj = HistoricalPeriod.query.filter_by(slug=period_slug).first()
            if period_obj:
                query = query.filter(Battle.period_id == period_obj.id)
        if search_q:
            like = f"%{escape_like(search_q)}%"
            query = query.filter(
                Battle.name.ilike(like, escape="\\")
                | Battle.location_name.ilike(like, escape="\\")
                | Battle.involved_powers.ilike(like, escape="\\")
                | Battle.historical_background.ilike(like, escape="\\")
            )

        battles = query.order_by(Battle.year.asc(), Battle.display_order.asc()).all()
        periods = HistoricalPeriod.query.order_by(HistoricalPeriod.start_year.asc()).all()
        campaign_types = [
            row[0]
            for row in Battle.query.with_entities(Battle.campaign_type)
            .filter_by(is_published=True)
            .distinct()
            .order_by(Battle.campaign_type.asc())
            .all()
            if row[0]
        ]
        return render_template(
            "battles.html",
            battles=battles,
            periods=periods,
            campaign_types=campaign_types,
            selected_type=campaign_type,
            selected_period=period_slug,
            search_q=search_q,
        )

    @bp.route("/battles/<slug>")
    def battle_detail(slug):
        battle = (
            Battle.query.options(
                joinedload(Battle.period),
                joinedload(Battle.primary_fort),
                joinedload(Battle.warriors),
            )
            .filter_by(slug=slug, is_published=True)
            .first()
        )
        if not battle:
            abort(404)
        primary_fort = battle.primary_fort if (battle.primary_fort and battle.primary_fort.is_published) else None
        return render_template(
            "battle_detail.html",
            battle=battle,
            primary_fort=primary_fort,
            published_warriors=[w for w in battle.warriors if w.is_published],
        )

    # ---------------- Section D: Forts of Maharashtra & the Maratha Empire ----------------

    FORTS_PAGE_SIZE = 24
    FORT_FALLBACK_IMAGE = "assets/forts/fort-fallback.svg"

    def _build_maharashtra_forts_query(fort_type: str, location_filter: str, search_q: str):
        query = Fort.query.filter(
            Fort.is_published.is_(True),
            ~Fort.district_region.ilike("%Tamil Nadu%"),
        )
        if fort_type:
            query = query.filter(Fort.fort_type == fort_type)
        if location_filter:
            district_token = location_filter.split(",")[0].strip()
            query = query.filter(
                Fort.district_region.ilike(f"%{escape_like(district_token)}%", escape="\\")
            )
        if search_q:
            like = f"%{escape_like(search_q)}%"
            cond = (
                Fort.name.ilike(like, escape="\\")
                | Fort.marathi_name.ilike(like, escape="\\")
                | Fort.district_region.ilike(like, escape="\\")
                | Fort.historical_background.ilike(like, escape="\\")
            )
            mr_fort_slugs = matching_content_slugs("forts", search_q)
            if mr_fort_slugs:
                cond = cond | Fort.slug.in_(mr_fort_slugs)
            for eng_tax in matching_taxonomy_keys(search_q):
                tax_token = eng_tax.split(",")[0].strip()
                if tax_token:
                    tax_like = f"%{escape_like(tax_token)}%"
                    cond = cond | Fort.district_region.ilike(tax_like, escape="\\") | Fort.fort_type.ilike(tax_like, escape="\\")
            query = query.filter(cond)
        return query.order_by(Fort.display_order.asc(), Fort.id.asc())

    def _serialize_fort_card(fort: Fort, lang: str) -> dict:
        display_name = fort.marathi_name if (lang == "mr" and fort.marathi_name) else loc(fort, "name", lang=lang)
        has_real_photo = bool(fort.primary_photo_path)
        photo_rel = fort.primary_photo_path if has_real_photo else FORT_FALLBACK_IMAGE
        district_raw = _canonical_fort_region(fort.district_region) if fort.district_region else ""
        district_label = t_val(fort.district_region, lang=lang) if fort.district_region else ""
        if district_raw and lang == "mr":
            district_label = t_val(fort.district_region, lang=lang)
        elif district_raw:
            district_label = fort.district_region
        return {
            "id": fort.id,
            "slug": fort.slug,
            "name": display_name,
            "english_name": fort.name,
            "fort_type": fort.fort_type or "",
            "fort_type_label": t_val(fort.fort_type, lang=lang) if fort.fort_type else "",
            "district_label": district_label,
            "photo_url": url_for("static", filename=photo_rel),
            "fallback_url": url_for("static", filename=FORT_FALLBACK_IMAGE),
            "is_fallback": not has_real_photo,
            "detail_url": url_for("public.fort_detail", slug=fort.slug),
        }

    @bp.route("/forts")
    def forts_index():
        fort_type = (request.args.get("type") or "").strip()[:80]
        location_filter = (request.args.get("location") or "").strip()[:120]
        search_q = (request.args.get("q") or "").strip()[:100]
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1

        query = _build_maharashtra_forts_query(fort_type, location_filter, search_q)
        total_forts = query.count()
        display_limit = min(max(total_forts, FORTS_PAGE_SIZE), FORTS_PAGE_SIZE * page)
        forts = query.limit(display_limit).all()
        has_more = len(forts) < total_forts

        base_mh = Fort.query.filter(
            Fort.is_published.is_(True),
            ~Fort.district_region.ilike("%Tamil Nadu%"),
        )
        fort_types = [
            row[0]
            for row in base_mh.with_entities(Fort.fort_type)
            .filter(Fort.fort_type != "")
            .distinct()
            .order_by(Fort.fort_type.asc())
            .all()
            if row[0]
        ]
        location_choices = sorted({
            _canonical_fort_region(row[0])
            for row in base_mh.with_entities(Fort.district_region)
            .filter(Fort.district_region != "")
            .distinct()
            .all()
            if row[0] and _canonical_fort_region(row[0])
        })
        return render_template(
            "forts.html",
            forts=forts,
            total_forts=total_forts,
            has_more=has_more,
            next_page=page + 1,
            page_size=FORTS_PAGE_SIZE,
            fallback_image=FORT_FALLBACK_IMAGE,
            fort_types=fort_types,
            location_choices=location_choices,
            selected_type=fort_type,
            selected_location=location_filter,
            search_q=search_q,
        )

    @bp.route("/api/forts")
    def api_forts():
        fort_type = (request.args.get("type") or "").strip()[:80]
        location_filter = (request.args.get("location") or "").strip()[:120]
        search_q = (request.args.get("q") or "").strip()[:100]
        try:
            offset = max(0, int(request.args.get("offset", 0)))
        except (TypeError, ValueError):
            offset = 0
        try:
            limit = min(48, max(1, int(request.args.get("limit", FORTS_PAGE_SIZE))))
        except (TypeError, ValueError):
            limit = FORTS_PAGE_SIZE

        lang = get_current_lang()
        query = _build_maharashtra_forts_query(fort_type, location_filter, search_q)
        total = query.count()
        rows = query.offset(offset).limit(limit).all()
        shown = min(total, offset + len(rows))
        remaining = max(0, total - shown)
        return jsonify({
            "items": [_serialize_fort_card(f, lang) for f in rows],
            "total": total,
            "offset": offset,
            "limit": limit,
            "shown": shown,
            "remaining": remaining,
            "has_more": shown < total,
            "explore_label": t("forts.explore_fort", lang=lang),
            "fallback_caption": t("forts.fallback_caption", lang=lang),
        })

    @bp.route("/forts/<slug>")
    def fort_detail(slug):
        fort = (
            Fort.query.options(
                joinedload(Fort.warriors),
                joinedload(Fort.battles),
            )
            .filter_by(slug=slug, is_published=True)
            .first()
        )
        if not fort:
            abort(404)
        media_gallery = MediaAsset.query.filter_by(
            subject_type="fort", subject_slug=fort.slug, is_placeholder=False
        ).all()
        return render_template(
            "fort_detail.html",
            fort=fort,
            published_warriors=[w for w in fort.warriors if w.is_published],
            published_battles=[b for b in fort.battles if b.is_published],
            media_gallery=media_gallery,
        )

    # ---------------- Section E & F: Naval History & Administration ----------------

    @bp.route("/naval")
    def naval_history():
        topics = HeritageTopic.query.filter_by(
            section_group="naval", is_published=True
        ).order_by(HeritageTopic.display_order.asc()).all()
        sea_forts = Fort.query.filter(
            Fort.is_published.is_(True),
            Fort.fort_type.in_(["Sea Fort (Janjira / Jaladurg)", "Coastal Fort"]),
        ).order_by(Fort.display_order.asc()).all()
        naval_battles = Battle.query.filter_by(
            is_published=True, campaign_type="Naval Engagement"
        ).order_by(Battle.year.asc()).all()
        kanhoji = Warrior.query.filter_by(slug="kanhoji-angre", is_published=True).first()
        return render_template(
            "naval.html",
            topics=topics,
            sea_forts=sea_forts,
            naval_battles=naval_battles,
            kanhoji=kanhoji,
        )

    @bp.route("/administration")
    def administration_culture():
        topics = HeritageTopic.query.filter(
            HeritageTopic.section_group.in_(["administration", "culture"]),
            HeritageTopic.is_published.is_(True),
        ).order_by(HeritageTopic.display_order.asc()).all()
        documents = HistoricalDocument.query.filter_by(is_published=True).order_by(
            HistoricalDocument.display_order.asc()
        ).all()
        return render_template(
            "administration.html",
            topics=topics,
            documents=documents,
        )

    # ---------------- Section 5 & 6: Interactive Timeline, Map & About ----------------

    @bp.route("/timeline")
    def timeline_page():
        periods = (
            HistoricalPeriod.query.filter_by(is_published=True)
            .order_by(
                HistoricalPeriod.chapter_number.asc(),
                HistoricalPeriod.display_order.asc(),
                HistoricalPeriod.start_year.asc(),
            )
            .all()
        )
        events = (
            TimelineEvent.query.options(
                joinedload(TimelineEvent.period),
                joinedload(TimelineEvent.warrior),
                joinedload(TimelineEvent.battle),
                joinedload(TimelineEvent.fort),
            )
            .filter_by(is_published=True)
            .order_by(TimelineEvent.year.asc(), TimelineEvent.display_order.asc(), TimelineEvent.id.asc())
            .all()
        )
        locs = HistoricalLocation.query.all()
        by_fort = {l.fort_id: (l.latitude, l.longitude) for l in locs if l.fort_id}
        by_battle = {l.battle_id: (l.latitude, l.longitude) for l in locs if l.battle_id}

        events_by_period: dict[int, list[dict]] = {p.id: [] for p in periods}
        timeline_payload: list[dict] = []

        # Scan ONLY static/images/timeline/ for manually uploaded timeline imagery
        available_timeline_files = scan_timeline_directory(current_app.static_folder or "")

        for idx, e in enumerate(events, 1):
            lat, lng = e.latitude, e.longitude
            if lat is None or lng is None:
                coords = by_fort.get(e.fort_id) or by_battle.get(e.battle_id)
                if coords:
                    lat, lng = coords

            w_name = loc(e.warrior, "name") if (e.warrior and e.warrior.is_published) else ""
            w_title = loc(e.warrior, "historical_title") if (e.warrior and e.warrior.is_published) else ""

            resolved_img = resolve_timeline_image(e.id, e.title, available_timeline_files)
            matched_path = resolved_img["static_path"]
            matched_kind = resolved_img["kind"]
            matched_pos = resolved_img["object_position"]

            if matched_path:
                portrait_path = matched_path
                portrait_kind = matched_kind
                portrait_subject = (
                    w_name if matched_kind == "portrait" and w_name
                    else (loc(e, "location_name") if e.location_name else loc(e, "title"))
                )
                portrait_subtitle = w_title if matched_kind == "portrait" and w_title else t_val(e.category)
                portrait_auth = t("scroll.portrait_authenticity") if matched_kind in ("portrait", "coronation") else t("chronicles.caption_label")
                portrait_attr = e.image_attribution or ""
                portrait_src = e.image_source_url or ""
            else:
                portrait_path = ""
                portrait_kind = "placeholder"
                portrait_subject = w_name or (loc(e, "location_name") if e.location_name else loc(e, "title"))
                portrait_subtitle = w_title or t_val(e.category)
                portrait_auth = t("scroll.placeholder_caption")
                portrait_attr = ""
                portrait_src = ""

            # Single-source gallery (strictly from static/images/timeline/ — never other sections)
            gallery = []
            if portrait_path:
                gallery.append({
                    "url": url_for("static", filename=portrait_path),
                    "caption": loc(e, "image_caption") if e.image_caption else portrait_subject,
                    "attribution": portrait_attr,
                    "source_url": sanitize_external_url(portrait_src),
                    "kind": portrait_kind,
                    "object_position": matched_pos,
                })

            date_text = loc(e, "date_display")
            raw_date_l = (e.date_display or "").lower()
            is_approx = (
                "c." in raw_date_l
                or "approx" in raw_date_l
                or "uncertain" in (e.certainty_level or "").lower()
                or "सु." in (date_text or "")
                or "सुमारे" in (date_text or "")
            )

            learn_more_url = None
            if e.battle and e.battle.is_published:
                learn_more_url = url_for("public.battle_detail", slug=e.battle.slug)
            elif e.fort and e.fort.is_published:
                learn_more_url = url_for("public.fort_detail", slug=e.fort.slug)
            elif e.warrior and e.warrior.is_published:
                learn_more_url = url_for("public.warrior_detail", slug=e.warrior.slug)

            # Determine monogram character for tasteful placeholder frames
            monogram_src = (portrait_subject or loc(e, "title") or "M").strip()
            monogram_char = monogram_src[0].upper() if monogram_src else "M"

            item = {
                "id": e.id,
                "order": idx,
                "year": e.year,
                "date_display": date_text,
                "is_approx": is_approx,
                "is_pre_context": e.year < 1630,
                "title": loc(e, "title"),
                "category": e.category,
                "category_label": t_val(e.category),
                "summary": loc(e, "summary"),
                "detailed_description": loc(e, "detailed_description") or loc(e, "summary"),
                "significance": loc(e.period, "military_doctrine") if e.period else "",
                "certainty_level": t_val(e.certainty_level),
                "location_name": loc(e, "location_name") if e.location_name else "",
                "lat": float(lat) if lat is not None else None,
                "lng": float(lng) if lng is not None else None,
                "portrait_url": url_for("static", filename=portrait_path) if portrait_path else "",
                "portrait_filename": resolved_img["filename"],
                "portrait_kind": portrait_kind,
                "portrait_position": matched_pos,
                "portrait_subject": portrait_subject,
                "portrait_subtitle": portrait_subtitle,
                "portrait_auth": portrait_auth,
                "portrait_attr": portrait_attr,
                "monogram": monogram_char,
                "image_url": url_for("static", filename=portrait_path) if portrait_path else "",
                "image_caption": loc(e, "image_caption") if e.image_caption else "",
                "image_attribution": portrait_attr,
                "image_source_url": sanitize_external_url(portrait_src),
                "gallery": gallery,
                "period_id": e.period_id,
                "period_slug": e.period.slug if e.period else "",
                "chapter_number": e.period.chapter_number if e.period else None,
                "period_range": loc(e.period, "date_range") if e.period else "",
                "period_name": loc(e.period, "name") if e.period else "",
                "period_full": f"{loc(e.period, 'date_range')} — {loc(e.period, 'name')}" if e.period else "",
                "warrior": {
                    "name": w_name,
                    "title": w_title,
                    "url": url_for("public.warrior_detail", slug=e.warrior.slug),
                } if (e.warrior and e.warrior.is_published) else None,
                "battle": {
                    "name": loc(e.battle, "name"),
                    "url": url_for("public.battle_detail", slug=e.battle.slug),
                } if (e.battle and e.battle.is_published) else None,
                "fort": {
                    "name": loc(e.fort, "name"),
                    "url": url_for("public.fort_detail", slug=e.fort.slug),
                } if (e.fort and e.fort.is_published) else None,
                "references": e.references_list,
                "learn_more_url": learn_more_url,
            }
            timeline_payload.append(item)
            if e.period_id in events_by_period:
                events_by_period[e.period_id].append(item)

        # Default focus: 1674 Raigad Coronation (or first event with an uploaded timeline image)
        default_event = next(
            (ev for ev in timeline_payload if ev["year"] == 1674 and ev["portrait_url"]),
            next(
                (ev for ev in timeline_payload if ev["portrait_url"]),
                timeline_payload[0] if timeline_payload else None,
            ),
        )
        default_event_id = default_event["id"] if default_event else None

        chapters = []
        for idx, p in enumerate(periods, 1):
            p_events = events_by_period.get(p.id, [])
            chapters.append({
                "id": p.id,
                "slug": p.slug,
                "index": idx,
                "chapter_number": p.chapter_number or idx,
                "chapter_code": f"{(p.chapter_number or idx):02d}",
                "name": loc(p, "name"),
                "date_range": loc(p, "date_range"),
                "start_year": p.start_year,
                "end_year": p.end_year,
                "summary": loc(p, "summary"),
                "overview_essay": loc(p, "overview_essay") or loc(p, "summary"),
                "military_doctrine": loc(p, "military_doctrine"),
                "bg_image": url_for("static", filename=p.background_image_path) if p.background_image_path else "",
                "bg_caption": loc(p, "background_caption") if p.background_caption else "",
                "bg_attribution": p.background_attribution or "",
                "bg_source_url": sanitize_external_url(p.background_source_url),
                "events": p_events,
                "first_event_id": p_events[0]["id"] if p_events else None,
                "has_prelude": any(ev["year"] < p.start_year for ev in p_events),
            })

        return render_template(
            "timeline.html",
            chapters=chapters,
            periods=periods,
            events=events,
            default_event=default_event,
            default_event_id=default_event_id,
            timeline_payload=timeline_payload,
            chapters_payload=[
                {
                    "id": c["id"],
                    "slug": c["slug"],
                    "chapter_number": c["chapter_number"],
                    "chapter_code": c["chapter_code"],
                    "name": c["name"],
                    "date_range": c["date_range"],
                    "start_year": c["start_year"],
                    "end_year": c["end_year"],
                    "first_event_id": c["first_event_id"],
                }
                for c in chapters
            ],
        )

    @bp.route("/about")
    def about_museum():
        media_assets = MediaAsset.query.filter_by(is_placeholder=False).order_by(
            MediaAsset.display_order.asc()
        ).limit(16).all()
        return render_template("about.html", media_assets=media_assets)

    @bp.route("/api/timeline")
    def api_timeline():
        events = (
            TimelineEvent.query.options(
                joinedload(TimelineEvent.period),
                joinedload(TimelineEvent.warrior),
                joinedload(TimelineEvent.battle),
                joinedload(TimelineEvent.fort),
            )
            .filter_by(is_published=True)
            .order_by(TimelineEvent.year.asc(), TimelineEvent.display_order.asc())
            .all()
        )
        return jsonify([
            {
                "id": e.id,
                "year": e.year,
                "date_display": e.date_display,
                "title": loc(e, "title"),
                "category": t_val(e.category),
                "summary": loc(e, "summary"),
                "certainty_level": t_val(e.certainty_level),
                "location_name": loc(e, "location_name"),
                "period_slug": e.period.slug if e.period else None,
                "warrior": (
                    {"name": loc(e.warrior, "name"), "slug": e.warrior.slug}
                    if e.warrior and e.warrior.is_published
                    else None
                ),
                "battle": (
                    {"name": loc(e.battle, "name"), "slug": e.battle.slug}
                    if e.battle and e.battle.is_published
                    else None
                ),
                "fort": (
                    {"name": loc(e.fort, "name"), "slug": e.fort.slug}
                    if e.fort and e.fort.is_published
                    else None
                ),
            }
            for e in events
        ])

    @bp.route("/api/search")
    def api_search():
        limiter = current_app.extensions["search_limiter"]
        allowed, retry_after = limiter.check(f"search:{_client_ip()}", limit=60, window_seconds=60)
        if not allowed:
            resp = jsonify({"error": "Rate limit exceeded", "results": []})
            resp.status_code = 429
            resp.headers["Retry-After"] = str(retry_after)
            return resp

        q = (request.args.get("q") or "").strip()[:100]
        if not q:
            return jsonify({"results": []})
        like = f"%{escape_like(q)}%"
        mr_weapon_slugs = matching_content_slugs("weapon_artifacts", q)
        weapon_cond = WeaponArtifact.name.ilike(like, escape="\\") | WeaponArtifact.name_mr.ilike(like, escape="\\")
        if mr_weapon_slugs:
            weapon_cond = weapon_cond | WeaponArtifact.slug.in_(mr_weapon_slugs)
        results = []
        for w in WeaponArtifact.query.filter(
            WeaponArtifact.is_published.is_(True),
            weapon_cond,
        ).limit(5):
            results.append({
                "type": t("search.type_weapon"),
                "title": loc(w, "name"),
                "subtitle": t_val(w.category),
                "url": url_for("public.artifact_detail", slug=w.slug),
            })
        mr_warrior_slugs = matching_content_slugs("warriors", q)
        warrior_cond = Warrior.name.ilike(like, escape="\\")
        if mr_warrior_slugs:
            warrior_cond = warrior_cond | Warrior.slug.in_(mr_warrior_slugs)
        for wr in Warrior.query.filter(
            Warrior.is_published.is_(True),
            warrior_cond,
        ).limit(5):
            results.append({
                "type": t("search.type_warrior"),
                "title": loc(wr, "name"),
                "subtitle": loc(wr, "era_label"),
                "url": url_for("public.warrior_detail", slug=wr.slug),
            })
        for f in Fort.query.filter(
            Fort.is_published.is_(True),
            Fort.name.ilike(like, escape="\\") | Fort.marathi_name.ilike(like, escape="\\") | Fort.district_region.ilike(like, escape="\\"),
        ).limit(5):
            results.append({
                "type": t("search.type_fort"),
                "title": f.marathi_name if (get_current_lang() == "mr" and f.marathi_name) else loc(f, "name"),
                "subtitle": t_val(f.district_region) if f.district_region else t("search.type_fort"),
                "url": url_for("public.fort_detail", slug=f.slug),
            })
        mr_battle_slugs = matching_content_slugs("battles", q)
        battle_cond = Battle.name.ilike(like, escape="\\")
        if mr_battle_slugs:
            battle_cond = battle_cond | Battle.slug.in_(mr_battle_slugs)
        for b in Battle.query.filter(
            Battle.is_published.is_(True),
            battle_cond,
        ).limit(5):
            results.append({
                "type": t("search.type_battle"),
                "title": loc(b, "name"),
                "subtitle": b.date_display,
                "url": url_for("public.battle_detail", slug=b.slug),
            })
        return jsonify({"results": results})

    # ---------------- Server-Side Cached Carto Tile Proxy ----------------

    @bp.route("/tiles/<string:style>/<int:z>/<int:x>/<int:y>.png")
    def carto_tile_proxy(style: str, z: int, x: int, y: int):
        template = CARTO_STYLE_TEMPLATES.get(style)
        max_zoom = 18
        if not template or z < 0 or z > max_zoom:
            abort(404)
        max_coord = 1 << z
        if x < 0 or x >= max_coord or y < 0 or y >= max_coord:
            abort(404)

        cache_root = os.path.abspath(os.path.join(current_app.instance_path, "tile_cache"))
        cache_path = os.path.abspath(os.path.join(cache_root, style, str(z), str(x), f"{y}.png"))
        if os.path.commonpath([cache_root, cache_path]) != cache_root:
            abort(404)

        if os.path.isfile(cache_path):
            with open(cache_path, "rb") as f:
                data = f.read()
            return Response(
                data,
                mimetype="image/png",
                headers={"Cache-Control": "public, max-age=86400"},
            )

        # Rate-limit uncached upstream tile fetches to protect API quota & disk.
        limiter = current_app.extensions["tile_limiter"]
        allowed, retry_after = limiter.check(f"tile:{_client_ip()}", limit=120, window_seconds=60)
        if not allowed:
            resp = Response("Tile rate limit exceeded", status=429, mimetype="text/plain")
            resp.headers["Retry-After"] = str(retry_after)
            return resp

        api_key = current_app.config.get("CARTO_API_KEY", "")
        max_bytes = int(current_app.config.get("TILE_MAX_BYTES", 2 * 1024 * 1024))
        upstream_url = template.format(z=z, x=x, y=y, key=api_key)
        try:
            req = urllib.request.Request(
                upstream_url,
                headers={"User-Agent": "MARATHA-ASTRA-Museum/1.0"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                headers = getattr(resp, "headers", None)
                if headers:
                    ctype = (headers.get("Content-Type") or "").lower()
                    if ctype and "image/png" not in ctype:
                        abort(502)
                tile_bytes = resp.read(max_bytes + 1) if hasattr(resp, "read") else b""
                if len(tile_bytes) > max_bytes or not is_valid_png_bytes(tile_bytes):
                    abort(502)
        except (urllib.error.URLError, TimeoutError, OSError):
            abort(502)

        # Guard against unbounded disk growth and avoid caching keyless placeholder PNGs
        should_cache = bool(api_key)
        max_files = int(current_app.config.get("TILE_CACHE_MAX_FILES", 2000))
        if should_cache and _count_cached_tiles(cache_root) < max_files:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "wb") as f:
                f.write(tile_bytes)

        cache_header = "public, max-age=86400" if should_cache else "no-store"
        return Response(
            tile_bytes,
            mimetype="image/png",
            headers={"Cache-Control": cache_header},
        )
