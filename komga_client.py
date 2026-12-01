"""
komga_client.py — Intégration avec l'API REST de Komga pour la détection de doublons par métadonnées.
"""
import os
import requests
from difflib import SequenceMatcher
from fuzzy_matcher import parse_bd_metadata, normalize


def _is_missing_local_file(bk_url: str) -> bool:
    if not bk_url:
        return False
    if (len(bk_url) > 2 and bk_url[1] == ":") or bk_url.startswith("\\\\"):
        return not os.path.exists(bk_url)
    return False


def _build_session(config: dict):
    url = (config.get("komga_url") or "http://127.0.0.1:25600").rstrip("/")
    api_key = (config.get("komga_api_key") or "").strip()
    username = (config.get("komga_username") or "").strip()
    password = (config.get("komga_password") or "").strip()

    sess = requests.Session()
    if api_key:
        sess.headers["X-API-Key"] = api_key
    elif username and password:
        sess.auth = (username, password)
    return url, sess


def test_komga_connection(config: dict) -> dict:
    """Teste la connexion et l'authentification à Komga."""
    url, sess = _build_session(config)
    try:
        r = sess.get(f"{url}/api/v1/libraries", timeout=5)
        if r.status_code == 200:
            libs = r.json()
            return {"ok": True, "libraries": len(libs), "names": [l.get("name", "") for l in libs]}
        if r.status_code == 401:
            return {"ok": False, "error": "Authentification requise (401). Vérifiez la clé API ou les identifiants."}
        return {"ok": False, "error": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def search_komga_matches(filename: str, config: dict) -> list:
    """
    Interroge Komga (/api/v1/series et /api/v1/books) avec les métadonnées extraites du fichier
    et retourne une liste de matches scorés compatibles avec rank_matches().
    """
    if not config.get("komga_enabled"):
        return []

    url, sess = _build_session(config)
    meta = parse_bd_metadata(filename)
    series_q = meta["series"] or meta["clean_title"]
    if not series_q or len(series_q) < 2:
        return []

    matches = []
    seen_book_ids = set()

    try:
        # 1. Recherche par série
        r_ser = sess.get(f"{url}/api/v1/series", params={"search": series_q, "size": 8}, timeout=4)
        if r_ser.status_code == 200:
            series_list = r_ser.json().get("content", [])
            for ser in series_list:
                ser_id = ser.get("id")
                ser_title = (ser.get("metadata") or {}).get("title") or ser.get("name", "")
                ser_sim = SequenceMatcher(None, normalize(series_q), normalize(ser_title)).ratio()
                if ser_sim < 0.55:
                    continue

                r_books = sess.get(f"{url}/api/v1/series/{ser_id}/books", params={"size": 100}, timeout=4)
                if r_books.status_code != 200:
                    continue
                for bk in r_books.json().get("content", []):
                    bk_id = bk.get("id")
                    if bk_id in seen_book_ids:
                        continue
                    bk_meta = bk.get("metadata") or {}
                    bk_num_str = str(bk_meta.get("number") or "").strip()
                    bk_num = int(bk_num_str) if bk_num_str.isdigit() else None
                    bk_title = bk_meta.get("title") or bk.get("name", "")
                    bk_url = bk.get("url", "")
                    if _is_missing_local_file(bk_url):
                        continue
                    bk_size = bk.get("sizeBytes", 0)
                    bk_pages = (bk.get("media") or {}).get("pagesCount", 0)

                    # Calcul du score Komga basé sur série + tome + titre + auteurs
                    tg_ser_norm = normalize(meta["series"] or meta["clean_title"])
                    kg_ser_norm = normalize(ser_title)
                    kg_tit_norm = normalize(bk_title)

                    def _token_sim(a: str, b: str) -> float:
                        ta = set(w for w in a.split() if len(w) >= 2 and not w.isdigit() and w not in ("os", "hs", "int"))
                        tb = set(w for w in b.split() if len(w) >= 2 and not w.isdigit() and w not in ("os", "hs", "int"))
                        if not ta or not tb:
                            return 0.0
                        inter = len(ta & tb)
                        return max(inter / len(tb), inter / max(len(ta), len(tb)))

                    title_sim = max(
                        SequenceMatcher(None, tg_ser_norm, kg_tit_norm).ratio(),
                        SequenceMatcher(None, normalize(meta["clean_title"]), kg_tit_norm).ratio(),
                        _token_sim(normalize(filename), kg_tit_norm) * 0.96,
                    )
                    ser_best_sim = max(ser_sim, _token_sim(tg_ser_norm, kg_ser_norm) * 0.95)

                    score = int(max(ser_best_sim * 78, title_sim * 94))
                    if meta["tome"] is not None and bk_num is not None:
                        if meta["tome"] == bk_num:
                            score = min(100, max(score, int(ser_best_sim * 90 + 10)))
                        else:
                            # Si le tome Komga diffère (sauf one-shot '1' vs 'OS')
                            if not (meta["is_oneshot"] and bk_num == 1):
                                score = min(45, int(ser_best_sim * 45))

                    # Bonus si un auteur Komga apparaît dans le nom de fichier Telegram
                    bk_authors = [a.get("name") for a in (bk_meta.get("authors") or []) if a.get("name")]
                    fn_norm = normalize(filename)
                    if bk_authors and any(normalize(au).split()[-1] in fn_norm for au in bk_authors if normalize(au)):
                        score = min(100, score + 6)

                    seen_book_ids.add(bk_id)
                    matches.append({
                        "filename": os.path.basename(bk_url) if bk_url else f"{ser_title} - {bk_title}",
                        "path": os.path.dirname(bk_url) if bk_url else f"Komga ({ser_title})",
                        "full_path": bk_url,
                        "score": score,
                        "size": bk_size,
                        "pages": bk_pages,
                        "source": "Komga",
                        "komga_series": ser_title,
                        "komga_title": bk_title,
                        "komga_number": bk_num_str,
                        "komga_authors": [a.get("name") for a in (bk_meta.get("authors") or []) if a.get("name")],
                    })

        # 2. Recherche directe par livres si rien trouvé sur les séries
        if not matches:
            r_bk = sess.get(f"{url}/api/v1/books", params={"search": series_q, "size": 10}, timeout=4)
            if r_bk.status_code == 200:
                for bk in r_bk.json().get("content", []):
                    bk_id = bk.get("id")
                    if bk_id in seen_book_ids:
                        continue
                    bk_meta = bk.get("metadata") or {}
                    bk_title = bk_meta.get("title") or bk.get("name", "")
                    bk_url = bk.get("url", "")
                    if _is_missing_local_file(bk_url):
                        continue
                    title_sim = SequenceMatcher(None, normalize(meta["clean_title"]), normalize(bk_title)).ratio()
                    score = int(title_sim * 92)
                    seen_book_ids.add(bk_id)
                    matches.append({
                        "filename": os.path.basename(bk_url) if bk_url else bk_title,
                        "path": os.path.dirname(bk_url) if bk_url else "Komga",
                        "full_path": bk_url,
                        "score": score,
                        "size": bk.get("sizeBytes", 0),
                        "pages": (bk.get("media") or {}).get("pagesCount", 0),
                        "source": "Komga",
                        "komga_series": bk.get("seriesTitle", ""),
                        "komga_title": bk_title,
                        "komga_number": str(bk_meta.get("number") or ""),
                        "komga_authors": [a.get("name") for a in (bk_meta.get("authors") or []) if a.get("name")],
                    })
    except Exception:
        return []

    return sorted(matches, key=lambda x: x["score"], reverse=True)


def fetch_all_komga_books(config: dict) -> list:
    """
    Récupère la liste des livres indexés dans Komga avec leurs métadonnées
    (série, numéro de tome, titre, chemin fichier, taille, nb de pages).
    """
    if not config or not config.get("komga_enabled"):
        return []
    url, sess = _build_session(config)
    books = []
    page = 0
    try:
        while page < 20:
            r = sess.get(f"{url}/api/v1/books", params={"page": page, "size": 500}, timeout=6)
            if r.status_code != 200:
                break
            data = r.json()
            content = data.get("content", [])
            if not content:
                break
            for bk in content:
                bk_meta = bk.get("metadata") or {}
                bk_url = bk.get("url", "")
                if not bk_url or _is_missing_local_file(bk_url):
                    continue
                books.append({
                    "full_path": bk_url,
                    "series": bk.get("seriesTitle") or "",
                    "number": str(bk_meta.get("number") or "").strip(),
                    "title": bk_meta.get("title") or bk.get("name") or "",
                    "size": bk.get("sizeBytes", 0),
                    "pages": (bk.get("media") or {}).get("pagesCount", 0),
                })
            if data.get("last", True):
                break
            page += 1
    except Exception:
        pass
    return books


def rescan_komga_for_path(file_path: str, config: dict) -> dict:
    """
    Déclenche un scan + vidage de corbeille sur la ou les bibliothèques Komga concernées
    après suppression ou déplacement d'un fichier local.
    """
    if not config or not config.get("komga_enabled"):
        return {"ok": False, "skipped": True}
    url, sess = _build_session(config)
    try:
        r = sess.get(f"{url}/api/v1/libraries", timeout=5)
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        libs = r.json() or []
        fp_low = os.path.abspath(file_path).lower() if file_path else ""
        matched = []
        for lib in libs:
            root = os.path.abspath(lib.get("root") or "").lower()
            if root and fp_low and (fp_low == root or fp_low.startswith(root.rstrip("\\/") + os.sep)):
                matched.append(lib)
        targets = matched if matched else libs
        scanned = []
        for lib in targets:
            lid = lib.get("id")
            if not lid:
                continue
            sess.post(f"{url}/api/v1/libraries/{lid}/scan", timeout=5)
            sess.post(f"{url}/api/v1/libraries/{lid}/empty-trash", timeout=5)
            scanned.append(lib.get("name") or lid)
        return {"ok": True, "scanned": scanned}
    except Exception as e:
        return {"ok": False, "error": str(e)}
