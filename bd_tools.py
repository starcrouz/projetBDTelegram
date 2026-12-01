r"""
bd_tools.py — Feuilletage d'archives BD, détection de doublons locaux,
scraping Bedetheque, génération ComicInfo.xml et classement vers F:\BD.
"""
import html
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import quote_plus

import requests

from fuzzy_matcher import fuzzy_score, normalize, parse_bd_metadata
from komga_client import fetch_all_komga_books

IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")


def _natural_sort_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def _is_valid_image(name: str) -> bool:
    base = os.path.basename(name)
    if not base or base.startswith(".") or base.lower() == "thumbs.db":
        return False
    return os.path.splitext(base)[1].lower() in IMG_EXTS


def find_7z_exe():
    found = shutil.which("7z")
    if found:
        return found
    for candidate in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if os.path.isfile(candidate):
            return candidate
    return None


def guess_image_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    if data.startswith(b"GIF8"):
        return "image/gif"
    return "image/jpeg"


def _list_7z_entries(seven_zip: str, abs_path: str) -> list:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        [seven_zip, "l", "-slt", "-sccUTF-8", abs_path],
        capture_output=True,
        timeout=20,
        creationflags=flags,
    )
    if proc.returncode != 0:
        return []
    listing = proc.stdout.decode("utf-8", errors="replace")
    sep_idx = listing.find("----------")
    if sep_idx == -1:
        return []
    entries = []
    for line in listing[sep_idx:].splitlines():
        if line.startswith("Path = "):
            entry = line[7:].strip()
            if _is_valid_image(entry):
                entries.append(entry)
    entries.sort(key=_natural_sort_key)
    return entries


def _extract_7z_entry(seven_zip: str, abs_path: str, entry: str) -> bytes | None:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        [seven_zip, "e", "-so", "-sccUTF-8", abs_path, entry],
        capture_output=True,
        timeout=20,
        creationflags=flags,
    )
    if proc.returncode == 0 and proc.stdout:
        return proc.stdout
    return None


def _parse_comicinfo_xml(xml_bytes: bytes) -> dict:
    try:
        root = ET.fromstring(xml_bytes)
        by_local = {}
        for el in root:
            local = el.tag.split("}")[-1].lower()
            if el.text and el.text.strip():
                by_local[local] = el.text.strip()
        return {
            "series": by_local.get("series", ""),
            "title": by_local.get("title", ""),
            "number": by_local.get("number", ""),
            "writer": by_local.get("writer", ""),
            "penciller": by_local.get("penciller", ""),
            "publisher": by_local.get("publisher", ""),
            "year": by_local.get("year", ""),
            "summary": by_local.get("summary", ""),
        }
    except Exception:
        return {}


def inspect_archive(abs_path: str) -> dict:
    """Retourne les infos d'une archive BD locale (taille, nb de pages, liste des pages, ComicInfo)."""
    if not os.path.isfile(abs_path):
        raise FileNotFoundError(abs_path)

    ext = os.path.splitext(abs_path)[1].lower()
    size_bytes = os.path.getsize(abs_path)
    pages = []
    comicinfo = {}

    if ext in (".cbz", ".zip"):
        try:
            with zipfile.ZipFile(abs_path, "r") as zf:
                names = zf.namelist()
                pages = sorted([n for n in names if _is_valid_image(n)], key=_natural_sort_key)
                ci_name = next((n for n in names if os.path.basename(n).lower() == "comicinfo.xml"), None)
                if ci_name:
                    comicinfo = _parse_comicinfo_xml(zf.read(ci_name))
        except zipfile.BadZipFile:
            seven_zip = find_7z_exe()
            if seven_zip:
                pages = _list_7z_entries(seven_zip, abs_path)
    elif ext in (".cbr", ".rar"):
        seven_zip = find_7z_exe()
        if seven_zip:
            pages = _list_7z_entries(seven_zip, abs_path)
            # Vérifier si un ComicInfo.xml est présent dans le CBR/RAR
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                proc = subprocess.run(
                    [seven_zip, "l", "-slt", "-sccUTF-8", abs_path],
                    capture_output=True,
                    timeout=15,
                    creationflags=flags,
                )
                if proc.returncode == 0:
                    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
                        if line.startswith("Path = ") and os.path.basename(line[7:].strip()).lower() == "comicinfo.xml":
                            ci_bytes = _extract_7z_entry(seven_zip, abs_path, line[7:].strip())
                            if ci_bytes:
                                comicinfo = _parse_comicinfo_xml(ci_bytes)
                            break
            except Exception:
                pass

    return {
        "path": abs_path,
        "filename": os.path.basename(abs_path),
        "ext": ext.lstrip(".").upper(),
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "pages_count": len(pages),
        "pages": pages,
        "comicinfo": comicinfo,
        "parsed": parse_bd_metadata(os.path.basename(abs_path)),
    }


def extract_archive_page(abs_path: str, page_index: int) -> bytes | None:
    """Extrait l'image à l'index page_index depuis une archive CBZ/CBR."""
    info = inspect_archive(abs_path)
    pages = info["pages"]
    if not pages or page_index < 0 or page_index >= len(pages):
        return None
    target = pages[page_index]
    ext = os.path.splitext(abs_path)[1].lower()

    if ext in (".cbz", ".zip"):
        try:
            with zipfile.ZipFile(abs_path, "r") as zf:
                return zf.read(target)
        except zipfile.BadZipFile:
            pass

    seven_zip = find_7z_exe()
    if seven_zip:
        return _extract_7z_entry(seven_zip, abs_path, target)
    return None


def find_local_duplicates(everything_url: str, search_paths: list, query: str = "", config: dict = None, limit: int = 1500) -> list:
    """
    Recherche des doublons locaux (CBZ et CBR uniquement) sur TOUS les dossiers BD
    (F:\\Téléchargements, F:\\BD, F:\\BD Topectra, D:\\BD) + tous les livres Komga.
    """
    ext_filter = "ext:cbz;cbr"
    all_paths = []
    seen_p = set()
    for p in list(search_paths or []) + [r"F:\Téléchargements", r"F:\BD", r"F:\BD Topectra", r"D:\BD"]:
        if p and p.lower() not in seen_p:
            seen_p.add(p.lower())
            all_paths.append(p)

    # Charger toutes les métadonnées Komga en premier
    komga_books = fetch_all_komga_books(config or {})
    komga_by_path = {b["full_path"].lower(): b for b in komga_books}

    items = []
    seen_paths = set()

    def _add_item(name, path, full_path, size_val, kb=None):
        ext = os.path.splitext(name)[1].lstrip(".").upper()
        if ext not in ("CBZ", "CBR"):
            return
        fp_low = full_path.lower()
        if fp_low in seen_paths:
            return
        seen_paths.add(fp_low)

        if size_val == 0 and os.path.isfile(full_path):
            try:
                size_val = os.path.getsize(full_path)
            except Exception:
                pass

        meta = parse_bd_metadata(name)
        if kb and kb.get("series"):
            series_name = kb["series"]
            tome_val = int(kb["number"]) if kb.get("number", "").isdigit() else meta["tome"]
            title_val = kb.get("title") or meta["clean_title"]
            source_tag = "Komga"
        else:
            series_name = meta["series"]
            tome_val = meta["tome"]
            title_val = meta["clean_title"]
            source_tag = "Fichier"

        ser_norm = normalize(series_name)
        if not ser_norm or len(ser_norm) < 2:
            return

        items.append({
            "filename": name,
            "path": path,
            "full_path": full_path,
            "size": size_val,
            "ext": ext,
            "series": series_name,
            "ser_norm": ser_norm,
            "tome": tome_val,
            "title": title_val,
            "is_integral": meta["is_integral"],
            "source": source_tag,
            "pages": kb.get("pages", 0) if kb else 0,
        })

    # 1. Interroger chaque dossier séparément dans Everything pour ne rien tronquer
    for folder in all_paths:
        if not os.path.exists(folder):
            continue
        ev_query = f'<"{folder}"> {query} {ext_filter}'.strip()
        try:
            resp = requests.get(
                everything_url,
                params={"s": ev_query, "json": 1, "count": limit, "path_column": 1, "size_column": 1},
                timeout=10,
            )
            resp.raise_for_status()
            for r in resp.json().get("results", []):
                name = r.get("name", "")
                path = r.get("path", "")
                if not name or not path:
                    continue
                full_path = os.path.join(path, name)
                _add_item(name, path, full_path, int(r.get("size", 0) or 0), komga_by_path.get(full_path.lower()))
        except Exception:
            pass

    # 2. Ajouter tous les livres Komga qui n'auraient pas été remontés par Everything
    q_low = normalize(query) if query else ""
    for kb in komga_books:
        full_path = kb.get("full_path", "")
        if not full_path or full_path.lower() in seen_paths:
            continue
        if q_low and q_low not in normalize(kb.get("series", "")) and q_low not in normalize(kb.get("title", "")) and q_low not in normalize(os.path.basename(full_path)):
            continue
        _add_item(
            os.path.basename(full_path),
            os.path.dirname(full_path),
            full_path,
            int(kb.get("size", 0) or 0),
            kb,
        )

    # Regroupement strict :
    # 1) Si tome explicite : (ser_norm, tome)
    # 2) Si pas de tome : clustering par similarité >= 76 sur le titre d'album
    tome_groups = {}
    no_tome_buckets = {}

    for it in items:
        if it["tome"] is not None:
            key = f"{it['ser_norm']}::T{it['tome']}"
            tome_groups.setdefault(key, {
                "key": key,
                "series": it["series"],
                "tome": it["tome"],
                "files": [],
            })["files"].append(it)
        else:
            no_tome_buckets.setdefault(it["ser_norm"], []).append(it)

    dup_groups = [g for g in tome_groups.values() if len(g["files"]) >= 2]

    for ser_norm, bucket in no_tome_buckets.items():
        if len(bucket) < 2:
            continue
        used = [False] * len(bucket)
        for i in range(len(bucket)):
            if used[i]:
                continue
            cluster = [bucket[i]]
            used[i] = True
            for j in range(i + 1, len(bucket)):
                if used[j]:
                    continue
                if bucket[i]["source"] == "Komga" and bucket[j]["source"] == "Komga":
                    same = normalize(bucket[i]["title"]) == normalize(bucket[j]["title"])
                else:
                    same = fuzzy_score(bucket[i]["filename"], bucket[j]["filename"]) >= 76
                if same:
                    cluster.append(bucket[j])
                    used[j] = True
            if len(cluster) >= 2:
                dup_groups.append({
                    "key": f"{ser_norm}::{normalize(cluster[0]['title'])}",
                    "series": cluster[0]["series"],
                    "tome": None,
                    "files": cluster,
                })

    dup_groups.sort(key=lambda g: (len(g["files"]), g["series"].lower()), reverse=True)
    return dup_groups


def find_unscraped_bds(everything_url: str, search_paths: list, library_root: str = r"F:\BD", query: str = "", limit: int = 20000) -> list:
    """
    Liste les BD (.cbz, .cbr) non encore classées/scrappées (hors F:\\BD et F:\\BD Topectra).
    """
    classified_roots = [
        os.path.abspath(library_root or r"F:\BD").lower(),
        os.path.abspath(r"F:\BD Topectra").lower(),
    ]
    ext_filter = "ext:cbz;cbr"
    scan_folders = []
    for p in list(search_paths or []) + [r"F:\Téléchargements"]:
        if not p:
            continue
        p_low = os.path.abspath(p).lower()
        if any(p_low == cr or p_low.startswith(cr + os.sep) for cr in classified_roots):
            continue
        if p_low not in [os.path.abspath(x).lower() for x in scan_folders]:
            scan_folders.append(p)

    items = []
    seen = set()
    for folder in scan_folders:
        if not os.path.exists(folder):
            continue
        ev_query = f'<"{folder}"> {query} {ext_filter}'.strip()
        try:
            resp = requests.get(
                everything_url,
                params={"s": ev_query, "json": 1, "count": limit, "path_column": 1, "size_column": 1},
                timeout=10,
            )
            resp.raise_for_status()
            for r in resp.json().get("results", []):
                name = r.get("name", "")
                path = r.get("path", "")
                if not name or not path:
                    continue
                ext = os.path.splitext(name)[1].lstrip(".").upper()
                if ext not in ("CBZ", "CBR"):
                    continue
                full_path = os.path.join(path, name)
                fp_low = full_path.lower()
                if fp_low in seen:
                    continue
                if any(fp_low.startswith(cr + os.sep) for cr in classified_roots):
                    continue
                seen.add(fp_low)
                size_val = int(r.get("size", 0) or 0)
                if size_val == 0 and os.path.isfile(full_path):
                    try:
                        size_val = os.path.getsize(full_path)
                    except Exception:
                        pass
                items.append({
                    "filename": name,
                    "path": path,
                    "full_path": full_path,
                    "size": size_val,
                    "ext": ext,
                    "parsed": parse_bd_metadata(name),
                })
        except Exception:
            pass
    items.sort(key=lambda x: x["filename"].lower())
    return items


def check_bd_duplicates_by_meta(
    source_path: str,
    series: str,
    tome,
    title: str,
    everything_url: str,
    search_paths: list,
    config: dict = None,
) -> list:
    """
    Vérifie si une BD (identifiée par série, tome, titre remplis dans la fenêtre de scrap)
    existe déjà sur les disques (Everything) ou dans Komga, en excluant source_path.
    """
    from everything_checker import search_by_keywords
    from fuzzy_matcher import rank_matches
    from komga_client import search_komga_matches

    synthetic_parts = [series or ""]
    if tome not in (None, ""):
        synthetic_parts.append(f"T{tome}")
    if title and normalize(title) != normalize(series or ""):
        synthetic_parts.append(title)
    synthetic_name = " - ".join(p for p in synthetic_parts if p).strip() or os.path.basename(source_path)

    all_paths = []
    seen_p = set()
    for p in list(search_paths or []) + [r"F:\BD", r"F:\BD Topectra", r"D:\BD", r"F:\Téléchargements"]:
        if p and p.lower() not in seen_p:
            seen_p.add(p.lower())
            all_paths.append(p)

    ev_results = search_by_keywords(synthetic_name, all_paths, api_url=everything_url, count=40)
    ranked = rank_matches(synthetic_name, ev_results)

    if (config or {}).get("komga_enabled"):
        komga_ranked = search_komga_matches(synthetic_name, config)
        if komga_ranked:
            by_path = {m.get("full_path", "").lower(): m for m in ranked if m.get("full_path")}
            for km in komga_ranked:
                kp = km.get("full_path", "").lower()
                if kp and kp in by_path:
                    ex = by_path[kp]
                    ex["score"] = max(ex.get("score", 0), km.get("score", 0))
                    ex["source"] = "Komga"
                    if km.get("pages"):
                        ex["pages"] = km["pages"]
                else:
                    ranked.append(km)

    src_low = os.path.abspath(source_path).lower() if source_path else ""
    filtered = []
    seen_fp = set()
    for m in ranked:
        fp = (m.get("full_path") or "").strip()
        if not fp:
            continue
        fp_low = os.path.abspath(fp).lower()
        if fp_low == src_low or fp_low in seen_fp:
            continue
        if not fp_low.endswith((".cbz", ".cbr")):
            continue
        if m.get("score", 0) >= 60:
            seen_fp.add(fp_low)
            filtered.append(m)
    filtered.sort(key=lambda x: x.get("score", 0), reverse=True)
    return filtered[:5]


def _clean_html(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    return re.sub(r"[ \t]+", " ", txt).strip()


def _get_groq_api_key(config: dict = None) -> str:
    if config and config.get("groq_api_key"):
        return config["groq_api_key"].strip()
    env_key = os.environ.get("GROQ_API_KEY", "").strip()
    if env_key:
        return env_key
    for env_path in (
        os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
        r"C:\Users\steph\Documents\projetScrapBD\.env",
    ):
        if os.path.isfile(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip().startswith("GROQ_API_KEY="):
                            return line.split("=", 1)[1].strip().strip('"\'')
            except Exception:
                pass
    return ""


def _groq_clean_filename(filename: str, config: dict = None) -> dict | None:
    """Utilise Groq pour extraire série, tome, titre et requête de recherche propre depuis un nom de fichier brut."""
    api_key = _get_groq_api_key(config)
    if not api_key or not filename:
        return None
    prompt = (
        "Analyse ce nom de fichier de BD et renvoie UNIQUEMENT un objet JSON valide (sans markdown) avec :\n"
        '{"series":"Nom naturel de la série","tome":null,"title":"Titre de l\'album","authors":["Auteur"],"search_query":"requête courte optimale pour SensCritique (titre + auteur principal)"}\n'
        f"Fichier : {filename}"
    )
    try:
        r = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": "llama-3.3-70b-versatile",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 250,
            },
            timeout=8,
        )
        if r.status_code != 200:
            return None
        txt = r.json()["choices"][0]["message"]["content"].strip()
        if txt.startswith("```"):
            txt = txt.split("```")[1]
            if txt.startswith("json"):
                txt = txt[4:]
        import json as _json
        return _json.loads(txt.strip())
    except Exception:
        return None


def _query_senscritique(query_text: str, filename: str = "") -> dict | None:
    """
    Interroge l'API GraphQL publique de SensCritique (SearchProductExplorer)
    et extrait le synopsis complet + auteurs/dessinateurs depuis la fiche /bd/...
    """
    parsed = parse_bd_metadata(filename or query_text)
    clean_q = re.sub(r"@\S+", "", query_text or "").strip()
    clean_q = re.sub(r"\b(digital|retail|hd|neo_rip|1920px|n&b|nb|os|hs)\b", " ", clean_q, flags=re.IGNORECASE)
    clean_q = re.sub(r"[_\.]+", " ", clean_q)
    clean_q = re.sub(r"\s+", " ", clean_q).strip()
    if not clean_q:
        return None

    gql_url = "https://apollo.senscritique.com/"
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
    gql = """
    query SearchProductExplorer($query: String, $filters: [SearchFilter], $sortBy: SearchProductExplorerSort, $limit: Int) {
      searchProductExplorer(query: $query, filters: $filters, sortBy: $sortBy, limit: $limit) {
        items {
          id
          title
          yearOfProduction
          category
          url
          authors { name }
          creators { name }
        }
      }
    }"""

    # Construire variantes de recherche (titre complet nettoyé, puis mots principaux)
    words = [w for w in clean_q.split() if len(w) >= 2 and not w.isdigit()]
    variants = [clean_q]
    if len(words) > 4:
        variants.append(" ".join(words[:4]))
    if parsed["clean_title"] and parsed["clean_title"] != clean_q:
        variants.append(parsed["clean_title"])

    best_item = None
    for qv in variants:
        try:
            payload = {
                "operationName": "SearchProductExplorer",
                "variables": {
                    "query": qv,
                    "filters": [{"identifier": "universe", "termValues": ["comics"]}],
                    "sortBy": "RELEVANCE",
                    "limit": 6,
                },
                "query": gql,
            }
            r = requests.post(gql_url, json=payload, headers={"User-Agent": ua, "Content-Type": "application/json"}, timeout=7)
            items = r.json().get("data", {}).get("searchProductExplorer", {}).get("items", [])
            if not items:
                # Réessayer sans filtre universe (certains albums/romans graphiques sont classés hors 'comics')
                payload["variables"].pop("filters", None)
                r = requests.post(gql_url, json=payload, headers={"User-Agent": ua, "Content-Type": "application/json"}, timeout=7)
                items = r.json().get("data", {}).get("searchProductExplorer", {}).get("items", [])
            if items:
                bd_items = [x for x in items if "/bd/" in (x.get("url") or "") or "bd" in (x.get("category") or "").lower() or "roman graphique" in (x.get("category") or "").lower()]
                best_item = bd_items[0] if bd_items else items[0]
                break
        except Exception:
            continue

    if not best_item:
        return None

    synopsis = ""
    reviews = []
    page_year = best_item.get("yearOfProduction")
    writers = [a.get("name") for a in (best_item.get("authors") or []) if a.get("name")]
    pencillers = [c.get("name") for c in (best_item.get("creators") or []) if c.get("name")]
    publisher = ""
    sc_url = ("https://www.senscritique.com" + best_item["url"]) if best_item.get("url") else ""

    if sc_url:
        try:
            rp = requests.get(sc_url, headers={"User-Agent": ua}, timeout=8)
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', rp.text, re.S)
            if m:
                import json as _json
                ap = _json.loads(m.group(1)).get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {})
                prod = ap.get(f"Product:{best_item.get('id')}", {})
                if isinstance(prod, dict) and prod.get("synopsis"):
                    synopsis = prod["synopsis"]
                    if not page_year and prod.get("yearOfProduction"):
                        page_year = prod.get("yearOfProduction")
                if not synopsis:
                    for v in ap.values():
                        if isinstance(v, dict) and v.get("synopsis"):
                            synopsis = v["synopsis"]
                            if not page_year and v.get("yearOfProduction"):
                                page_year = v.get("yearOfProduction")
                            break
                if not synopsis and isinstance(prod, dict):
                    seen_refs = set()
                    review_refs = []
                    for pk, pv in prod.items():
                        if pk.startswith("reviews(") and isinstance(pv, dict):
                            for ref_obj in (pv.get("items") or []):
                                ref = ref_obj.get("__ref") if isinstance(ref_obj, dict) else None
                                if ref and ref not in seen_refs:
                                    seen_refs.add(ref)
                                    review_refs.append(ref)
                            top_r = pv.get("topReviews") or {}
                            if isinstance(top_r, dict):
                                for tk in ("positive", "negative"):
                                    ref_obj = top_r.get(tk)
                                    ref = ref_obj.get("__ref") if isinstance(ref_obj, dict) else None
                                    if ref and ref not in seen_refs:
                                        seen_refs.add(ref)
                                        review_refs.append(ref)
                    for ref in review_refs:
                        rv = ap.get(ref)
                        if not isinstance(rv, dict):
                            continue
                        body = (rv.get("bodyShort") or "").strip()
                        if not body:
                            continue
                        u_ref = (rv.get("author") or {}).get("__ref") if isinstance(rv.get("author"), dict) else None
                        u_obj = ap.get(u_ref, {}) if u_ref else {}
                        author_name = (u_obj.get("name") or u_obj.get("username") or "").strip()
                        reviews.append({
                            "author": author_name,
                            "rating": rv.get("rating"),
                            "likes": int(rv.get("likePositiveCount") or rv.get("likeCount") or 0),
                            "title": (rv.get("title") or "").strip(),
                            "body": body,
                            "url": ("https://www.senscritique.com" + rv["url"]) if rv.get("url") else "",
                        })
                    reviews.sort(key=lambda x: x["likes"], reverse=True)
                    reviews = reviews[:4]
        except Exception:
            pass

    sc_title = best_item.get("title") or parsed["clean_title"]
    # Extraire éventuel ", tome X" depuis le titre SensCritique
    sc_series = sc_title
    sc_tome = parsed["tome"]
    tm = re.search(r"^(.+?),\s*(?:tome|vol(?:ume|\.)?|t\.?)\s*(\d+)\s*$", sc_title, re.IGNORECASE)
    if tm:
        left = tm.group(1).strip()
        if sc_tome is None:
            sc_tome = int(tm.group(2))
        if " - " in left:
            part1, part2 = [p.strip() for p in left.rsplit(" - ", 1)]
            # Convention SensCritique : "<Titre album> - <Série>, tome N"
            sc_series, sc_title = part2, part1
        else:
            sc_series = left
            sc_title = ""

    return {
        "series": sc_series,
        "title": sc_title,
        "tome": sc_tome,
        "writer": ", ".join(writers) if writers else ", ".join(parsed["authors"]),
        "penciller": ", ".join(pencillers),
        "publisher": publisher,
        "year": str(page_year) if page_year else (str(parsed["year"]) if parsed["year"] else ""),
        "summary": synopsis,
        "reviews": reviews,
        "source_url": sc_url,
        "source_name": "SensCritique",
    }


def _clean_bnf_person(raw: str) -> str:
    # Ex: "Giudicelli, Anne (1964-....). Auteur du texte" -> "Anne Giudicelli"
    s = re.sub(r"\([^)]*\).*$", "", raw).strip(" .")
    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        if len(parts) == 2 and parts[1]:
            return f"{parts[1]} {parts[0]}".strip()
    return s


def _query_bnf_sru(query_text: str) -> dict | None:
    """Interroge le catalogue officiel de la BNF (SRU DublinCore) pour trouver une BD française."""
    clean_q = re.sub(r'[\\/:*?"<>|]+', " ", query_text).strip()
    words = [w for w in clean_q.split() if len(w) >= 3 and not w.isdigit()]
    if not words:
        words = [w for w in clean_q.split() if len(w) >= 2]
    if not words:
        return None

    # Essayer d'abord les mots significatifs (jusqu'à 5)
    search_variants = [" ".join(words[:5])]
    if len(words) > 2:
        search_variants.append(" ".join(words[:3]))

    for sw in search_variants:
        try:
            r = requests.get(
                "https://catalogue.bnf.fr/api/SRU",
                params={
                    "version": "1.2",
                    "operation": "searchRetrieve",
                    "query": f'bib.title all "{sw}"',
                    "recordSchema": "dublincore",
                    "maximumRecords": 3,
                },
                timeout=8,
            )
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            records = root.findall(".//{http://www.openarchives.org/OAI/2.0/oai_dc/}dc")
            if not records:
                continue
            dc = records[0]
            ns = "{http://purl.org/dc/elements/1.1/}"

            def _vals(tag):
                return [el.text.strip() for el in dc.findall(f"{ns}{tag}") if el.text and el.text.strip()]

            raw_titles = _vals("title")
            full_title = raw_titles[0] if raw_titles else ""
            short_title = full_title.split(" / ")[0].strip()

            creators = _vals("creator")
            contribs = _vals("contributor")
            writers = []
            pencillers = []
            for p in creators + contribs:
                p_low = p.lower()
                name = _clean_bnf_person(p)
                if not name:
                    continue
                if "illustrat" in p_low or "dessin" in p_low:
                    if name not in pencillers:
                        pencillers.append(name)
                else:
                    if name not in writers:
                        writers.append(name)

            publishers = _vals("publisher")
            pub = re.sub(r"\([^)]*\)", "", publishers[0]).strip() if publishers else ""
            dates = _vals("date")
            year = ""
            if dates:
                ym = re.search(r"(19\d{2}|20\d{2})", dates[0])
                if ym:
                    year = ym.group(1)
            descs = _vals("description")
            subjects = _vals("subject")
            summary = "\n".join(descs) if descs else (", ".join(subjects[:3]) if subjects else "")
            ids = _vals("identifier")

            return {
                "series": short_title.split(":")[0].strip() if ":" in short_title else short_title,
                "title": short_title,
                "writer": ", ".join(writers),
                "penciller": ", ".join(pencillers),
                "publisher": pub,
                "year": year,
                "summary": summary,
                "source_url": ids[0] if ids else "",
                "source_name": "Catalogue BNF",
            }
        except Exception:
            continue
    return None


def scrape_bedetheque(query: str, filename: str = "", config: dict = None) -> dict:
    """
    Recherche des métadonnées sur Bedetheque (avec détection du blocage Cloudflare)
    et fallback sur Groq (nettoyage requête) + SensCritique (résumé + auteurs) + BNF.
    """
    parsed = parse_bd_metadata(filename or query)
    groq_info = _groq_clean_filename(filename or query, config)
    search_term = (
        (groq_info.get("search_query") if groq_info else None)
        or query
        or parsed["series"]
        or parsed["clean_title"]
    ).strip()
    search_term_clean = re.sub(r"@\S+", "", search_term).strip()
    if groq_info:
        if groq_info.get("series"):
            parsed["series"] = groq_info["series"]
        if groq_info.get("tome") is not None:
            parsed["tome"] = groq_info["tome"]
        if groq_info.get("title"):
            parsed["clean_title"] = groq_info["title"]
        if groq_info.get("authors"):
            parsed["authors"] = groq_info["authors"]

    candidates = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "fr-FR,fr;q=0.9",
    }
    search_url = f"https://www.bedetheque.com/search/albums?RechWhere=1&RechText={quote_plus(search_term_clean)}"
    bedetheque_blocked = False
    error_msg = ""

    try:
        r = requests.get(search_url, headers=headers, timeout=6)
        if r.status_code in (403, 503) or "challenges.cloudflare.com" in r.text or "<title>Just a moment...</title>" in r.text:
            bedetheque_blocked = True
            error_msg = "Bedetheque protégé par Cloudflare (anti-bot)."
        elif r.status_code == 200:
            album_links = re.findall(
                r'<a[^>]+href="(https://www\.bedetheque\.com/BD-[^"]+\.html)"[^>]*>(.*?)</a>',
                r.text,
                flags=re.IGNORECASE | re.DOTALL,
            )
            seen_urls = set()
            for url, title_html in album_links:
                if url in seen_urls:
                    continue
                title_txt = _clean_html(title_html)
                if not title_txt or len(title_txt) < 2:
                    continue
                seen_urls.add(url)
                candidates.append({"title": title_txt, "url": url})
                if len(candidates) >= 8:
                    break
    except Exception as e:
        error_msg = f"Erreur réseau Bedetheque : {e}"

    details = {}
    if candidates:
        target_url = candidates[0]["url"]
        if parsed["tome"] is not None:
            t_str = str(parsed["tome"])
            for c in candidates:
                if re.search(rf"\b0*{t_str}\b", c["title"]):
                    target_url = c["url"]
                    break
        try:
            r_alb = requests.get(target_url, headers=headers, timeout=8)
            if r_alb.status_code == 200 and "challenges.cloudflare.com" not in r_alb.text:
                page = r_alb.text
                m_ser = re.search(r'<h1[^>]*>.*?<a[^>]*>(.*?)</a>', page, flags=re.IGNORECASE | re.DOTALL)
                m_tit = re.search(r'<h2[^>]*>(.*?)</h2>', page, flags=re.IGNORECASE | re.DOTALL)
                m_sc = re.search(r'Sc[ée]nario\s*:?\s*</label>\s*<span[^>]*>(.*?)</span>', page, flags=re.IGNORECASE | re.DOTALL)
                m_de = re.search(r'Dessin\s*:?\s*</label>\s*<span[^>]*>(.*?)</span>', page, flags=re.IGNORECASE | re.DOTALL)
                m_ed = re.search(r'Editeur\s*:?\s*</label>\s*<span[^>]*>(.*?)</span>', page, flags=re.IGNORECASE | re.DOTALL)
                m_dt = re.search(r'D[ée]p[ôo]t l[ée]gal\s*:?\s*</label>\s*<span[^>]*>(.*?)</span>', page, flags=re.IGNORECASE | re.DOTALL)
                m_res = re.search(r'<p[^>]+class="[^"]*resume[^"]*"[^>]*>(.*?)</p>', page, flags=re.IGNORECASE | re.DOTALL)
                if not m_res:
                    m_res = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]+)"', page, flags=re.IGNORECASE)

                year_found = ""
                if m_dt:
                    ym = re.search(r"(19\d{2}|20\d{2})", _clean_html(m_dt.group(1)))
                    if ym:
                        year_found = ym.group(1)

                details = {
                    "series": _clean_html(m_ser.group(1)) if m_ser else parsed["series"],
                    "title": _clean_html(m_tit.group(1)) if m_tit else parsed["clean_title"],
                    "writer": _clean_html(m_sc.group(1)) if m_sc else (", ".join(parsed["authors"])),
                    "penciller": _clean_html(m_de.group(1)) if m_de else "",
                    "publisher": _clean_html(m_ed.group(1)) if m_ed else "",
                    "year": year_found or (str(parsed["year"]) if parsed["year"] else ""),
                    "summary": _clean_html(m_res.group(1)) if m_res else "",
                    "source_url": target_url,
                    "source_name": "Bedetheque",
                }
        except Exception:
            pass

    # 2. Fallback prioritaire : SensCritique (vrais résumés + auteurs + BD récentes)
    if not details:
        sc = _query_senscritique(search_term_clean, filename)
        if sc:
            details = sc
            # Compléter éditeur / année depuis BNF si manquants
            if not details.get("publisher") or not details.get("year"):
                bnf_extra = _query_bnf_sru(details.get("title") or search_term_clean)
                if bnf_extra:
                    if not details.get("publisher") and bnf_extra.get("publisher"):
                        details["publisher"] = bnf_extra["publisher"]
                    if not details.get("year") and bnf_extra.get("year"):
                        details["year"] = bnf_extra["year"]

    # 3. Fallback secondaire : Catalogue officiel de la BNF (SRU)
    if not details:
        bnf = _query_bnf_sru(search_term_clean)
        if bnf:
            details = bnf

    # 3. Fallback secondaire : OpenLibrary (si la BNF n'a rien trouvé)
    if not details:
        ol_authors = []
        ol_year = ""
        ol_publisher = ""
        ol_title = ""
        q_api = parsed["series"] or search_term_clean
        try:
            r_ol = requests.get(
                "https://openlibrary.org/search.json",
                params={"q": q_api, "limit": 3},
                headers={"User-Agent": "BDTelegramTracker/1.0"},
                timeout=6,
            )
            if r_ol.status_code == 200:
                docs = r_ol.json().get("docs", [])
                if docs:
                    d0 = docs[0]
                    ol_title = d0.get("title") or ""
                    ol_authors = d0.get("author_name") or []
                    if d0.get("first_publish_year"):
                        ol_year = str(d0["first_publish_year"])
                    if d0.get("publisher"):
                        ol_publisher = d0["publisher"][0]
        except Exception:
            pass

        details = {
            "series": parsed["series"],
            "title": ol_title or parsed["clean_title"],
            "writer": ", ".join(ol_authors) if ol_authors else ", ".join(parsed["authors"]),
            "penciller": ol_authors[1] if len(ol_authors) > 1 else "",
            "publisher": ol_publisher,
            "year": ol_year or (str(parsed["year"]) if parsed["year"] else ""),
            "summary": "",
            "source_url": search_url,
            "source_name": "OpenLibrary" if ol_authors else "Nom de fichier",
        }

    details["tome"] = details.get("tome") if details.get("tome") is not None else parsed["tome"]
    details["is_oneshot"] = parsed["is_oneshot"]
    details["candidates"] = candidates
    details["bedetheque_blocked"] = bedetheque_blocked
    details["bedetheque_search_url"] = search_url
    details["error"] = error_msg
    return details


def _sanitize_win_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "-", name)
    return re.sub(r"\s+", " ", cleaned).strip(" .")


def _build_comicinfo_bytes(meta: dict) -> bytes:
    root = ET.Element("ComicInfo")
    mapping = [
        ("Series", meta.get("series", "")),
        ("Title", meta.get("title", "")),
        ("Number", str(meta.get("tome")) if meta.get("tome") not in (None, "") else ""),
        ("Writer", meta.get("writer", "")),
        ("Penciller", meta.get("penciller", "")),
        ("Publisher", meta.get("publisher", "")),
        ("Year", str(meta.get("year", ""))),
        ("Summary", meta.get("summary", "")),
    ]
    for tag, val in mapping:
        if val:
            el = ET.SubElement(root, tag)
            el.text = str(val)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _inject_comicinfo_cbz(cbz_path: str, xml_bytes: bytes):
    tmp_path = cbz_path + ".tmp_ci"
    with zipfile.ZipFile(cbz_path, "r") as zin, zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if os.path.basename(item.filename).lower() == "comicinfo.xml":
                continue
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("ComicInfo.xml", xml_bytes)
    os.replace(tmp_path, cbz_path)


def _convert_cbr_to_cbz(source_path: str, dest_cbz_path: str, xml_bytes: bytes = None):
    import tempfile
    seven_zip = find_7z_exe()
    if not seven_zip:
        raise RuntimeError("7z introuvable pour convertir le CBR en CBZ")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with tempfile.TemporaryDirectory() as tmpdir:
        proc = subprocess.run(
            [seven_zip, "x", "-sccUTF-8", "-y", source_path, f"-o{tmpdir}"],
            capture_output=True,
            timeout=120,
            creationflags=flags,
        )
        if proc.returncode != 0:
            raise RuntimeError("Échec extraction CBR avec 7z")
        tmp_cbz = dest_cbz_path + ".tmp_conv"
        all_files = []
        for root_dir, _, files in os.walk(tmpdir):
            for fn in files:
                if fn.lower() == "comicinfo.xml":
                    continue
                full = os.path.join(root_dir, fn)
                rel = os.path.relpath(full, tmpdir)
                all_files.append((rel, full))
        all_files.sort(key=lambda x: _natural_sort_key(x[0]))
        with zipfile.ZipFile(tmp_cbz, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for rel, full in all_files:
                zout.write(full, arcname=rel)
            if xml_bytes:
                zout.writestr("ComicInfo.xml", xml_bytes)
        os.replace(tmp_cbz, dest_cbz_path)


def organize_bd_to_library(
    source_path: str,
    dest_root: str,
    subfolder: str,
    metadata: dict,
    write_comicinfo: bool = True,
    custom_filename: str = "",
    convert_to_cbz: bool = True,
) -> dict:
    """
    Convertit en CBZ si CBR (lorsque convert_to_cbz=True), écrit ComicInfo.xml,
    renomme proprement et déplace la BD vers dest_root/subfolder/Série/.
    """
    if not os.path.isfile(source_path):
        raise FileNotFoundError(f"Fichier introuvable : {source_path}")

    src_ext = os.path.splitext(source_path)[1].lower()
    will_convert = convert_to_cbz and src_ext in (".cbr", ".rar")
    ext = ".cbz" if will_convert else src_ext

    series = _sanitize_win_name(metadata.get("series") or "Divers")
    title = _sanitize_win_name(metadata.get("title") or "")
    tome = metadata.get("tome")
    year = re.sub(r"[^\d]", "", str(metadata.get("year") or ""))[:4]

    if custom_filename.strip():
        final_name = _sanitize_win_name(custom_filename.strip())
        if not final_name.lower().endswith(ext):
            final_name += ext
    else:
        # Convention F:\BD\BDs2 (ComicRack) : "<Série> T04 - <Titre> (<Année>).cbz"
        name_head = series
        if tome not in (None, ""):
            try:
                name_head += f" T{int(tome):02d}"
            except Exception:
                name_head += f" T{tome}"
        title_no_tome = re.sub(r"[\s,\-]+(?:tome|vol(?:ume|\.)?|t\.?)\s*\d+\s*$", "", title, flags=re.IGNORECASE).strip()
        if title_no_tome and normalize(title_no_tome) != normalize(series):
            name_head += f" - {title_no_tome}"
        if year:
            name_head += f" ({year})"
        final_name = name_head + ext

    target_dir = os.path.join(dest_root, subfolder.strip("\\/ "), series) if subfolder else os.path.join(dest_root, series)
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, final_name)

    if os.path.abspath(source_path) != os.path.abspath(target_path) and os.path.exists(target_path):
        raise FileExistsError(f"Le fichier existe déjà : {target_path}")

    xml_bytes = _build_comicinfo_bytes(metadata) if write_comicinfo else None

    if will_convert:
        _convert_cbr_to_cbz(source_path, target_path, xml_bytes)
        if os.path.isfile(target_path) and os.path.getsize(target_path) > 0:
            os.remove(source_path)
    else:
        if write_comicinfo and ext in (".cbz", ".zip"):
            _inject_comicinfo_cbz(source_path, xml_bytes)
        shutil.move(source_path, target_path)

    return {"status": "ok", "target_path": target_path, "filename": final_name, "converted": will_convert}
