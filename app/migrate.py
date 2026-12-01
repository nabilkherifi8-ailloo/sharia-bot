# ================================================================
#  migrate.py — ترحيل البيانات من النسخة القديمة
#  ─────────────────────────────────────────────────────────────
#  يعمل مرة واحدة تلقائياً عند أول تشغيل للنسخة الجديدة:
#  يقرأ المفاتيح القديمة (lessons_data.json, users.json, ...)
#  ويحوّلها إلى البنية الجديدة (sb:*). المفاتيح القديمة لا تُمسّ،
#  فيمكن الرجوع للنسخة القديمة في أي وقت دون فقدان شيء.
# ================================================================

import json
import hashlib
import logging

from .storage import store
from . import catalog, users, content
from .ui import normalize_ar

log = logging.getLogger(__name__)

OLD = {
    "lessons": "lessons_data.json", "users": "users.json", "points": "points.json",
    "profiles": "profiles.json", "notes": "notes.json", "likes": "likes.json",
    "quiz": "quiz_data.json", "cal": "calendar.json", "terms": "terms.json",
    "poll": "poll.json", "map": "msg_map.json",
}

# أسئلة الكويز الافتراضية القديمة التي فيها خلاف أو خطأ (تُصحَّح أو تُحذف)
_BAD_DEFAULT_QS = {"كم عدد أركان الصلاة؟", "الزكاة فرضت في السنة؟"}
_FIX_WUDU = "حكم الوضوء للصلاة؟"


def _old_like_key(year, spec, sem, subj, idx):
    s = f"{year}|{spec}|{sem}|{subj}|{idx}"
    return hashlib.md5(s.encode()).hexdigest()[:10]


def build_catalog(tree: dict):
    """تحويل الشجرة القديمة المتداخلة إلى كتالوج بمعرّفات.
    يعيد (doc, like_map) حيث like_map: مفتاح الإعجاب القديم ← معرّف الدرس."""
    catalog.set_doc(catalog.empty_doc())
    d = catalog.doc()
    like_map = {}

    def mk(name, kind, parent):
        nid = catalog._new_id("n")
        n = {"id": nid, "name": name, "kind": kind, "parent": parent}
        if kind == "subj":
            n["items"] = []
        else:
            n["children"] = []
        d["nodes"][nid] = n
        if parent:
            d["nodes"][parent]["children"].append(nid)
        else:
            d["roots"].append(nid)
        return nid

    for year, specs in (tree or {}).items():
        y = mk(year, "year", None)
        for spec, sems in (specs or {}).items():
            s = mk(spec, "spec", y)
            for sem, subjs in (sems or {}).items():
                m = mk(sem, "sem", s)
                for subj, items in (subjs or {}).items():
                    sb = mk(subj, "subj", m)
                    for idx, it in enumerate(items or []):
                        if not it or len(it) < 2:
                            continue
                        lid = catalog._new_id("l")
                        title = str(it[0]).replace("📄", "").strip() or "درس"
                        value = str(it[1])
                        cat = catalog.cat_from_label(it[2] if len(it) > 2 else "")
                        les = {"id": lid, "title": title, "cat": cat, "subj": sb,
                               "added": 0, "by": None}
                        if value.startswith("http://") or value.startswith("https://"):
                            les["url"] = value
                        else:
                            les["file"] = value
                        d["lessons"][lid] = les
                        d["nodes"][sb]["items"].append(lid)
                        like_map[_old_like_key(year, spec, sem, subj, idx)] = lid
    return d, like_map


def _match_node(name: str, kind: str, parent=None):
    if not name:
        return None
    target = normalize_ar(name)
    pool = catalog.children(parent) if parent else [
        n for n in catalog.doc()["nodes"].values() if n["kind"] == kind]
    for n in pool:
        nn = normalize_ar(n["name"])
        if nn == target or target in nn or nn in target:
            return n["id"]
    return None


async def run(force=False) -> str | None:
    """يعيد تقريراً نصياً إن تم الترحيل، أو None إن لم يكن لازماً."""
    if not force and await store.exists(store.k("catalog")):
        return None

    report = []
    old_tree = await store.get_json(OLD["lessons"])
    source = "Upstash (النسخة القديمة)"
    if not isinstance(old_tree, dict) or not old_tree:
        try:
            from lessons import LESSONS
            old_tree, source = LESSONS, "lessons.py"
        except Exception:
            old_tree, source = {}, "فارغ"

    d, like_map = build_catalog(old_tree)
    await catalog.save()
    report.append(f"📚 الدروس: {len(d['lessons'])} (المصدر: {source})")

    cmds = []

    # الطلاب
    old_users = await store.get_json(OLD["users"], []) or []
    uids = []
    for x in old_users:
        try:
            uids.append(int(x))
        except Exception:
            pass
    if uids:
        cmds.append(["SADD", users.K_USERS(), *uids])
    report.append(f"👥 الطلاب: {len(uids)}")

    # النقاط والإنجازات
    old_points = await store.get_json(OLD["points"], {}) or {}
    for uid, p in old_points.items():
        pts = int((p or {}).get("points", 0) or 0)
        if pts:
            cmds.append(["ZADD", users.K_POINTS(), pts, uid])
        # الأسماء القديمة كانت «🥉 مجتهد — 10 نقاط» والجديدة «🥉 مجتهد»
        badges = sorted({str(b).split(" — ")[0].strip() for b in ((p or {}).get("badges") or [])})
        if badges:
            cmds.append(["HSET", users.K_USER(uid), "badges",
                         json.dumps(badges, ensure_ascii=False)])
    report.append(f"🏆 سجلات النقاط: {len(old_points)}")

    # الملفات الشخصية
    old_prof = await store.get_json(OLD["profiles"], {}) or {}
    for uid, p in old_prof.items():
        p = p or {}
        fields = {}
        if p.get("name"):
            fields["name"] = p["name"]
        year_id = _match_node(p.get("year", ""), "year")
        if year_id:
            fields["year"] = year_id
            spec_id = _match_node(p.get("spec", ""), "spec", year_id)
            if spec_id:
                fields["spec"] = spec_id
        if fields:
            flat = []
            for k, v in fields.items():
                flat += [k, v]
            cmds.append(["HSET", users.K_USER(uid), *flat])
    report.append(f"👤 الملفات الشخصية: {len(old_prof)}")

    # الملاحظات
    old_notes = await store.get_json(OLD["notes"], {}) or {}
    for uid, lst in old_notes.items():
        if lst:
            cmds.append(["SET", users.K_NOTES(uid), json.dumps(lst, ensure_ascii=False)])
    report.append(f"📝 ملاحظات: {sum(len(v or []) for v in old_notes.values())}")

    # الإعجابات
    old_likes = await store.get_json(OLD["likes"], {}) or {}
    moved = 0
    for k, v in old_likes.items():
        lid = like_map.get(k)
        us = (v or {}).get("users") or []
        if lid and us:
            cmds.append(["SADD", users.K_LIKES(lid), *us])
            moved += len(us)
    report.append(f"❤️ إعجابات: {moved}")

    # ربط رسائل المشرفين
    old_map = await store.get_json(OLD["map"], {}) or {}
    for mid, sid in list(old_map.items())[-2000:]:
        cmds.append(["SET", content.K_MSG(mid), json.dumps({"s": int(sid), "h": None}),
                     "EX", 60 * 86400])

    for i in range(0, len(cmds), 200):
        await store.pipe(cmds[i:i + 200])

    # الكويز
    old_quiz = await store.get_json(OLD["quiz"], None)
    if isinstance(old_quiz, list) and old_quiz:
        items, seq, fixed = [], 0, 0
        for q in old_quiz:
            if q.get("q") in _BAD_DEFAULT_QS:
                fixed += 1
                continue
            if q.get("q") == _FIX_WUDU:
                q = {**q, "q": "حكم الوضوء لصحة الصلاة؟",
                     "choices": ["سنة", "فرض وشرط لصحتها", "مستحب", "مباح"], "answer": 1}
                fixed += 1
            seq += 1
            items.append({"id": seq, "q": q["q"], "choices": q["choices"],
                          "answer": int(q["answer"]), "points": int(q.get("points", 1)),
                          "explain": q.get("explain", "")})
        await content.quiz_doc.save({"seq": seq, "items": items, "seeded": True})
        report.append(f"❓ أسئلة الكويز: {len(items)} (صُحّح/حُذف {fixed} من الافتراضية)")

    # القاموس
    old_terms = await store.get_json(OLD["terms"], None)
    if isinstance(old_terms, dict) and old_terms:
        await content.terms_doc.save(old_terms)
        report.append(f"📚 مصطلحات: {len(old_terms)}")

    # التقويم
    old_cal = await store.get_json(OLD["cal"], None)
    if isinstance(old_cal, dict) and old_cal:
        await content.cal_doc.save({"sections": old_cal, "exams": []})
        report.append(f"🗓️ أقسام التقويم: {len(old_cal)}")

    await store.set(store.k("meta", "migrated"), "1")
    log.info("migration done: %s", report)
    return "\n".join(report)
