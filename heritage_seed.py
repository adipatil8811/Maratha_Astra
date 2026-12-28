import json
from data.heritage_seed_part1 import DOCUMENTS_DATA, FORTS_DATA, PERIODS_DATA, TOPICS_DATA
from data.maharashtra_forts import MAHARASHTRA_FORTS_DATA
from data.heritage_seed_part2 import WARRIORS_DATA
from data.heritage_seed_part3 import (
    BATTLES_DATA,
    MAP_LOCATIONS_DATA,
    TIMELINE_EVENTS_DATA,
    WARRIOR_BATTLE_LINKS,
    WARRIOR_FORT_LINKS,
    WARRIOR_RELATION_PAIRS,
    WARRIOR_WEAPON_LINKS,
)
from models import (
    ArtifactPhoto,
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


def _sync_weapon_image_updates():
    """Apply Phase 2 image/attribution fixes cleanly to existing weapon records if unchanged."""
    fixes = {
        "sosun-pattah": (
            "images/artifacts/sosun_pattah.jpg",
            "Historical Illustration: Sosun-Pattah Sabre Profile, Wikimedia Commons · CC BY-SA 3.0",
        ),
        "guruj-mace": (
            "images/artifacts/guruj.jpg",
            "Archival Photograph: Indian Shishpar (Flanged Mace), Samuraiantiqueworld · CC BY-SA 3.0",
        ),
    }
    for slug, (path, attr) in fixes.items():
        w = WeaponArtifact.query.filter_by(slug=slug).first()
        if w and (not w.primary_photo_path or w.primary_photo_path == path):
            w.primary_photo_path = path
            w.primary_photo_attribution = attr

    tabar = WeaponArtifact.query.filter_by(slug="tabar-axe").first()
    if tabar and (not tabar.primary_photo_path or tabar.primary_photo_path == "images/artifacts/tabar.jpg"):
        tabar.primary_photo_path = "images/artifacts/tabar.webp"
        for ap in tabar.photos:
            if ap.image_path == "images/artifacts/tabar.jpg":
                ap.image_path = "images/artifacts/tabar.webp"
        for ma in MediaAsset.query.filter_by(subject_type="weapon", subject_slug="tabar-axe").all():
            if not ma.file_path or ma.file_path == "images/artifacts/tabar.jpg":
                ma.file_path = "images/artifacts/tabar.webp"

    # Remove deprecated catalogue entries (Gada & Dhanusha) from pre-existing databases
    for deprecated_slug in ("gada", "dhanusha"):
        dep = WeaponArtifact.query.filter_by(slug=deprecated_slug).first()
        if dep:
            dep.associated_warriors = []
            db.session.delete(dep)
        MediaAsset.query.filter_by(subject_type="weapon", subject_slug=deprecated_slug).delete()


def _sync_heritage_image_updates():
    """Backfill verified local images on pre-existing warrior & battle rows when empty."""
    hambirrao = Warrior.query.filter_by(slug="hambirrao-mohite").first()
    if hambirrao and not hambirrao.portrait_path:
        hambirrao.portrait_path = "images/warriors/Hambirrao Mohite.jpeg"
        hambirrao.portrait_authenticity = "Archival Visual"
        hambirrao.portrait_attribution = "Historical Representation of Sar-naubat Hambirrao Mohite (Battle of Wai, 1687)"

    battle_wai = Battle.query.filter_by(slug="battle-of-wai").first()
    if battle_wai and not battle_wai.image_path:
        battle_wai.image_path = "images/timeline/Battle of Wai .jpeg"
        battle_wai.image_authenticity = "Original Location Photograph"
        battle_wai.image_attribution = "Wai Krishna Riverfront & Temples — Site of the 1687 Battle of Wai"


def _ensure_hambirrao_media_assets():
    """Ensure Hambirrao Mohite's portrait and Battle of Wai visual exist in MediaAsset."""
    if MediaAsset.query.count() == 0:
        return
    for file_path, title, auth_type, attr, caption in (
        (
            "images/warriors/Hambirrao Mohite.jpeg",
            "Hambirrao Mohite — Visual Representation",
            "Archival Visual",
            "Historical Representation of Sar-naubat Hambirrao Mohite (Battle of Wai, 1687)",
            "Sar-naubat Hambirrao Mohite (1674–1687 CE)",
        ),
        (
            "images/timeline/Battle of Wai .jpeg",
            "Battle of Wai Site — Krishna Riverfront, Wai",
            "Original Location Photograph",
            "Wai Krishna Riverfront & Temples — Site of the 1687 Battle of Wai",
            "Wai, Satara District — Theater of Hambirrao Mohite's 1687 Battle of Wai",
        ),
    ):
        exists = MediaAsset.query.filter_by(
            subject_type="warrior", subject_slug="hambirrao-mohite", file_path=file_path
        ).first()
        if not exists:
            db.session.add(
                MediaAsset(
                    title=title,
                    file_path=file_path,
                    source_url="",
                    creator_institution=attr,
                    license="Archival Heritage",
                    attribution=attr,
                    authenticity_type=auth_type,
                    subject_type="warrior",
                    subject_slug="hambirrao-mohite",
                    caption=caption,
                    is_placeholder=False,
                    display_order=(MediaAsset.query.count() + 1),
                )
            )


def _register_media_assets():
    """Populate MediaAsset central catalog from verified museum images if empty."""
    if MediaAsset.query.count() > 0:
        return

    order = 1
    for w in WeaponArtifact.query.order_by(WeaponArtifact.display_order.asc()).all():
        db.session.add(
            MediaAsset(
                title=f"{w.name} — Archival Specimen",
                file_path=w.primary_photo_path or "",
                source_url=w.model_source_url or "",
                creator_institution=w.primary_photo_attribution or "MARATHA ASTRA Archive",
                license=w.model_license or "CC0 / CC BY-SA",
                attribution=w.primary_photo_attribution or w.model_attribution,
                authenticity_type="Museum Artifact Photograph" if w.primary_photo_path else "Placeholder",
                subject_type="weapon",
                subject_slug=w.slug,
                caption=w.subtitle or w.name,
                is_placeholder=not bool(w.primary_photo_path),
                display_order=order,
            )
        )
        order += 1

    for wr in Warrior.query.order_by(Warrior.display_order.asc()).all():
        if wr.portrait_path:
            db.session.add(
                MediaAsset(
                    title=f"{wr.name} — Visual Representation",
                    file_path=wr.portrait_path,
                    source_url=wr.portrait_source_url,
                    creator_institution=wr.portrait_attribution,
                    license="Public Domain / CC BY-SA",
                    attribution=wr.portrait_attribution,
                    authenticity_type=wr.portrait_authenticity,
                    subject_type="warrior",
                    subject_slug=wr.slug,
                    caption=f"{wr.name} ({wr.era_label})",
                    is_placeholder=False,
                    display_order=order,
                )
            )
            order += 1

    for ft in Fort.query.order_by(Fort.display_order.asc()).all():
        if ft.primary_photo_path:
            db.session.add(
                MediaAsset(
                    title=f"{ft.name} — Location View",
                    file_path=ft.primary_photo_path,
                    source_url=ft.primary_photo_source_url,
                    creator_institution=ft.primary_photo_attribution,
                    license="Public Domain / CC BY-SA",
                    attribution=ft.primary_photo_attribution,
                    authenticity_type="Original Location Photograph",
                    subject_type="fort",
                    subject_slug=ft.slug,
                    caption=f"{ft.name}, {ft.district_region}",
                    is_placeholder=False,
                    display_order=order,
                )
            )
            order += 1

    for doc in HistoricalDocument.query.order_by(HistoricalDocument.display_order.asc()).all():
        if doc.image_path:
            db.session.add(
                MediaAsset(
                    title=doc.title,
                    file_path=doc.image_path,
                    source_url=doc.image_source_url,
                    creator_institution=doc.image_attribution,
                    license="Public Domain / CC BY-SA",
                    attribution=doc.image_attribution,
                    authenticity_type=doc.image_authenticity,
                    subject_type="document",
                    subject_slug=doc.slug,
                    caption=doc.date_display,
                    is_placeholder=False,
                    display_order=order,
                )
            )
            order += 1

    # Add Raigad throne statue as clearly labelled secondary visual for Raigad / Shivaji
    db.session.add(
        MediaAsset(
            title="Chhatrapati Shivaji Maharaj Throne Statue at Raigad",
            file_path="images/heritage/raigad_statue.jpg",
            source_url="https://commons.wikimedia.org/wiki/File:Shivaji_Maharaj_Raigad.jpg",
            creator_institution="Wikimedia Commons",
            license="GFDL 1.2 / CC BY-SA",
            attribution="Commemorative Throne Statue at Raigad Fort · Wikimedia Commons",
            authenticity_type="Memorial / Sculpture",
            subject_type="fort",
            subject_slug="raigad-fort",
            caption="Modern commemorative statue honoring Chhatrapati Shivaji Maharaj at Raigad",
            is_placeholder=False,
            display_order=order,
        )
    )
    order += 1

    # Add Maheshwar Mandir view for Ahilyabai Holkar secondary gallery
    db.session.add(
        MediaAsset(
            title="Ahilya Fort & Temple Complex, Maheshwar",
            file_path="images/warriors/ahilyabai_holkar.jpg",
            source_url="https://commons.wikimedia.org/wiki/File:Devi_Ahilyabai_Holkar_Mandir.jpg",
            creator_institution="Sharvarism",
            license="CC BY-SA 4.0",
            attribution="Devi Ahilyabai Mandir at Maheshwar Fort, Sharvarism · CC BY-SA 4.0 · Wikimedia Commons",
            authenticity_type="Original Location Photograph",
            subject_type="warrior",
            subject_slug="ahilyabai-holkar",
            caption="Historic Maheshwar riverside architecture commissioned under Ahilyabai Holkar",
            is_placeholder=False,
            display_order=order,
        )
    )


def seed_heritage_database() -> None:
    """Idempotently populate expanded Maratha heritage sections without overwriting user edits."""
    _sync_weapon_image_updates()
    _sync_heritage_image_updates()

    # 1. Periods
    periods_by_slug = {}
    if HistoricalPeriod.query.count() == 0:
        for pdata in PERIODS_DATA:
            p = HistoricalPeriod(**pdata)
            db.session.add(p)
            db.session.flush()
            periods_by_slug[p.slug] = p
    else:
        for p in HistoricalPeriod.query.all():
            periods_by_slug[p.slug] = p

    # 2. Heritage Topics (Empire, Naval, Administration)
    if HeritageTopic.query.count() == 0:
        for tdata in TOPICS_DATA:
            db.session.add(HeritageTopic(**tdata))

    # 3. Historical Documents
    if HistoricalDocument.query.count() == 0:
        for ddata in DOCUMENTS_DATA:
            db.session.add(HistoricalDocument(**ddata))

    # 4. Forts — enrich existing seeded strongholds with local assets & populate full Maharashtra archive
    maharashtra_by_slug = {row["slug"]: row for row in MAHARASHTRA_FORTS_DATA}
    forts_by_slug = {f.slug: f for f in Fort.query.all()}

    def _apply_local_fort_media(fort_obj: Fort, src_row: dict) -> None:
        if src_row.get("primary_photo_path") and (
            not fort_obj.primary_photo_path or fort_obj.primary_photo_path.startswith("images/forts/")
        ):
            fort_obj.primary_photo_path = src_row["primary_photo_path"]
            fort_obj.primary_photo_attribution = src_row.get("primary_photo_attribution") or fort_obj.primary_photo_attribution
            fort_obj.primary_photo_source_url = src_row.get("primary_photo_source_url") or fort_obj.primary_photo_source_url

    if not forts_by_slug:
        created_forts = []
        for fdata in FORTS_DATA:
            row = dict(fdata)
            m_src = maharashtra_by_slug.get(row["slug"])
            if m_src:
                if m_src.get("primary_photo_path"):
                    row["primary_photo_path"] = m_src["primary_photo_path"]
                    row["primary_photo_attribution"] = m_src["primary_photo_attribution"]
                    row["primary_photo_source_url"] = m_src["primary_photo_source_url"]
                row["display_order"] = m_src["display_order"]
                row["is_featured"] = m_src["is_featured"]
            else:
                # Non-Maharashtra stronghold (e.g. Gingee Fort, Tamil Nadu) stays published at end
                row["display_order"] = 999
            f = Fort(**row)
            created_forts.append(f)
            forts_by_slug[f.slug] = f
        for mdata in MAHARASHTRA_FORTS_DATA:
            if mdata["slug"] not in forts_by_slug:
                f = Fort(**mdata)
                created_forts.append(f)
                forts_by_slug[f.slug] = f
        db.session.add_all(created_forts)
        db.session.flush()
    else:
        # Non-destructive upgrade of pre-existing DBs that only have legacy 16 forts
        has_full_collection = Fort.query.count() > 25 or any(
            s in forts_by_slug for s in ("shivgad", "vasota-fort", "harishchandragad", "daulatabad-fort", "murud-janjira-fort")
        )
        for slug, fort_obj in forts_by_slug.items():
            m_src = maharashtra_by_slug.get(slug)
            if m_src:
                _apply_local_fort_media(fort_obj, m_src)
                if not has_full_collection:
                    fort_obj.display_order = m_src["display_order"]
                    fort_obj.is_featured = m_src["is_featured"]
            elif slug == "gingee-fort" and not has_full_collection:
                fort_obj.display_order = 999
        if not has_full_collection:
            extra_forts = []
            for mdata in MAHARASHTRA_FORTS_DATA:
                if mdata["slug"] not in forts_by_slug:
                    f = Fort(**mdata)
                    extra_forts.append(f)
                    forts_by_slug[f.slug] = f
            if extra_forts:
                db.session.add_all(extra_forts)
                db.session.flush()

    # 5. Warriors
    warriors_by_slug = {}
    if Warrior.query.count() == 0:
        for wdata in WARRIORS_DATA:
            row = dict(wdata)
            p_slug = row.pop("period_slug", None)
            if p_slug and p_slug in periods_by_slug:
                row["period_id"] = periods_by_slug[p_slug].id
            w = Warrior(**row)
            db.session.add(w)
            db.session.flush()
            warriors_by_slug[w.slug] = w
    else:
        for w in Warrior.query.all():
            warriors_by_slug[w.slug] = w

    # 6. Battles
    battles_by_slug = {}
    if Battle.query.count() == 0:
        for bdata in BATTLES_DATA:
            row = dict(bdata)
            p_slug = row.pop("period_slug", None)
            f_slug = row.pop("fort_slug", None)
            if p_slug and p_slug in periods_by_slug:
                row["period_id"] = periods_by_slug[p_slug].id
            if f_slug and f_slug in forts_by_slug:
                row["fort_id"] = forts_by_slug[f_slug].id
            b = Battle(**row)
            db.session.add(b)
            db.session.flush()
            if f_slug and f_slug in forts_by_slug:
                b.forts.append(forts_by_slug[f_slug])
            battles_by_slug[b.slug] = b
    else:
        for b in Battle.query.all():
            battles_by_slug[b.slug] = b

    # 7. Relational M2M bindings (only attach if currently empty so admin edits persist)
    weapons_by_slug = {w.slug: w for w in WeaponArtifact.query.all()}
    for w_slug, b_slugs in WARRIOR_BATTLE_LINKS.items():
        wr = warriors_by_slug.get(w_slug)
        if wr and len(wr.battles) == 0:
            for bs in b_slugs:
                if bs in battles_by_slug:
                    wr.battles.append(battles_by_slug[bs])

    for w_slug, f_slugs in WARRIOR_FORT_LINKS.items():
        wr = warriors_by_slug.get(w_slug)
        if wr and len(wr.forts) == 0:
            for fs in f_slugs:
                if fs in forts_by_slug:
                    wr.forts.append(forts_by_slug[fs])

    for w_slug, wp_slugs in WARRIOR_WEAPON_LINKS.items():
        wr = warriors_by_slug.get(w_slug)
        if wr and len(wr.weapons) == 0:
            for wps in wp_slugs:
                if wps in weapons_by_slug:
                    wr.weapons.append(weapons_by_slug[wps])

    for w1_slug, w2_slug in WARRIOR_RELATION_PAIRS:
        w1 = warriors_by_slug.get(w1_slug)
        w2 = warriors_by_slug.get(w2_slug)
        if w1 and w2:
            if w2 not in w1.related_warriors:
                w1.related_warriors.append(w2)
            if w1 not in w2.related_warriors:
                w2.related_warriors.append(w1)

    # 8. Timeline Events
    if TimelineEvent.query.count() == 0:
        for (
            date_disp,
            year,
            title,
            cat,
            summary,
            certainty,
            loc_name,
            p_slug,
            w_slug,
            b_slug,
            f_slug,
            order_idx,
        ) in TIMELINE_EVENTS_DATA:
            db.session.add(
                TimelineEvent(
                    date_display=date_disp,
                    year=year,
                    title=title,
                    category=cat,
                    summary=summary,
                    certainty_level=certainty,
                    location_name=loc_name,
                    period_id=periods_by_slug[p_slug].id if p_slug in periods_by_slug else None,
                    warrior_id=warriors_by_slug[w_slug].id if w_slug and w_slug in warriors_by_slug else None,
                    battle_id=battles_by_slug[b_slug].id if b_slug and b_slug in battles_by_slug else None,
                    fort_id=forts_by_slug[f_slug].id if f_slug and f_slug in forts_by_slug else None,
                    references_json=json.dumps([{"title": "Jedhe Shakavali & Sardesai New History", "citation": "Maratha Archival Chronology", "url": ""}]),
                    display_order=order_idx,
                )
            )

    # 9. Interactive Heritage Map Locations
    if HistoricalLocation.query.count() == 0:
        for (
            name,
            slug,
            ltype,
            region,
            lat,
            lng,
            sig,
            photo_path,
            photo_attr,
            photo_src,
            f_slug,
            b_slug,
            pers_txt,
            ev_txt,
            refs,
        ) in MAP_LOCATIONS_DATA:
            db.session.add(
                HistoricalLocation(
                    name=name,
                    slug=slug,
                    location_type=ltype,
                    modern_region=region,
                    latitude=lat,
                    longitude=lng,
                    significance=sig,
                    photo_path=photo_path,
                    photo_attribution=photo_attr,
                    photo_source_url=photo_src,
                    fort_id=forts_by_slug[f_slug].id if f_slug and f_slug in forts_by_slug else None,
                    battle_id=battles_by_slug[b_slug].id if b_slug and b_slug in battles_by_slug else None,
                    associated_personalities_text=pers_txt,
                    related_events_text=ev_txt,
                    references_json=json.dumps(refs),
                )
            )

    # 10. Media Asset Library
    _register_media_assets()
    _ensure_hambirrao_media_assets()

    db.session.commit()

    # 11. Enrich Chronicles chapters & timeline events idempotently
    from chronicles_seed import seed_chronicles_data
    seed_chronicles_data()
