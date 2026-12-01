"""
fuzzy_matcher.py — Extraction de métadonnées et comparaison intelligente de BD
"""
import os
import re
import unicodedata
from difflib import SequenceMatcher

# Mots à ignorer pour la recherche (qualificatifs techniques, pas le titre)
STOP_WORDS = {
    'scan', 'hd', 'fr', 'vf', 'vo', 'int', 'complet', 'complete',
    'digital', 'retail', 'webrip', 'cbz', 'cbr', 'pdf', 'epub',
    'de', 'du', 'des', 'le', 'la', 'les', 'un', 'une', 'et', 'en',
    'the', 'a', 'an', 'of', 'and', 'in', 'to', 'comicx', 'french',
}

_PUBLISHERS = (
    'dargaud', 'dupuis', 'glénat', 'glenat', 'soleil', 'delcourt',
    'le lombard', 'lombard', 'casterman', 'bamboo', 'futuropolis',
    'ankama', 'paquet', 'urban', 'panini', 'fluide glacial', 'vent d ouest',
    'vents d ouest', 'humanoides', 'humanoïdes', 'dynamite', 'rue de sevres',
    'rue de sèvres', 'aire libre', 'gallimard', 'albin michel', 'akileos',
)


def _strip_accents(text: str) -> str:
    return ''.join(
        c for c in unicodedata.normalize('NFD', text)
        if unicodedata.category(c) != 'Mn'
    )


def normalize(filename):
    """Normalise un nom de fichier BD pour comparaison."""
    name = _strip_accents(filename.lower())
    name = re.sub(r'\.(cbr|cbz|pdf|epub|rar|zip)$', '', name, flags=re.IGNORECASE)
    name = re.sub(r'@\S+', ' ', name)
    name = re.sub(r'[\-_\.\[\]\(\)\{\}]+', ' ', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name


def parse_bd_metadata(filename: str) -> dict:
    """
    Extrait les métadonnées structurées depuis un nom de fichier BD :
    {series, tome, is_oneshot, is_integral, year, authors, clean_title}
    """
    base = re.sub(r'\.(cbr|cbz|pdf|epub|rar|zip)$', '', filename, flags=re.IGNORECASE)
    # Retirer les tags @canal
    base = re.sub(r'@\S+', '', base)
    # Extraire l'année éventuelle (1950-2039)
    year_match = re.search(r'\b(19[5-9]\d|20[0-3]\d)\b', base)
    year = int(year_match.group(1)) if year_match else None

    # Extraire les blocs entre parenthèses/crochets comme candidats auteurs/éditeurs
    paren_blocks = re.findall(r'[\(\[]([^\)\]]+)[\)\]]', base)
    authors = []
    for blk in paren_blocks:
        blk_clean = blk.strip()
        blk_low = _strip_accents(blk_clean.lower())
        if re.fullmatch(r'\d{4}', blk_clean):
            continue
        if any(pub in blk_low for pub in _PUBLISHERS):
            continue
        if blk_low in ('fr', 'vf', 'vo', 'digital', 'retail', 'hd', 'os', 'hs', 'int'):
            continue
        if len(blk_clean) >= 3:
            authors.append(blk_clean)

    # Retirer parenthèses/crochets pour analyser série + tome
    no_parens = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', base)
    no_parens = no_parens.replace('_', ' ')
    no_parens = re.sub(r'\s+', ' ', no_parens).strip()

    # Détecter intégrale / one-shot
    is_integral = bool(re.search(r'\b(int[eé]grale?|int|omnibus|complet|complete)\b', no_parens, re.IGNORECASE))
    is_oneshot = bool(re.search(r'\b(o\.?s\.?|one[\s\-]?shot|h\.?s\.?)\b', no_parens, re.IGNORECASE))

    # Détecter numéro de tome : T01, Tome 2, Vol. 3, #4, ou " - 02 - " ou " 02" après un vrai nom de série (>= 3 car.)
    tome = None
    tome_span = None
    tome_patterns = [
        (r'\b(?:tome|tom|vol\.?|volume|t)\.?\s*0*(\d{1,3})\b', False),
        (r'#\s*0*(\d{1,3})\b', False),
        (r'(?:^|\s)[-–—]\s*0*(\d{1,3})(?:\s*[-–—]|\s*$)', True),
        (r'\s0*(\d{1,3})(?:\s*[-–—]|\s*$)', True),
        (r'\s0*(\d{1,3})(?=\s+[A-Za-zÀ-ÖØ-öø-ÿ])', True),
    ]
    for pat, need_series_prefix in tome_patterns:
        m = re.search(pat, no_parens, re.IGNORECASE)
        if m:
            if need_series_prefix and m.start() < 3:
                continue
            val = int(m.group(1))
            if not (1950 <= val <= 2039):  # éviter de confondre une année avec un tome
                tome = val
                tome_span = m.span()
                break

    # Extraire la série (avant le marqueur de tome ou avant le premier " - ")
    series = no_parens
    if tome_span and tome_span[0] > 1:
        series = no_parens[:tome_span[0]]
    else:
        series = re.split(r'\s+[-–—]\s+', no_parens)[0]

    # Nettoyer les suffixes techniques/années résiduels dans la série
    series = re.sub(r'\b(19[5-9]\d|20[0-3]\d|o\.?s\.?|one[\s\-]?shot|int[eé]grale?|digital|retail|hd|fr|vf)\b.*$', '', series, flags=re.IGNORECASE)
    # Gérer "(L')" / "(Les)" / "(Le)" / "(La)" si restant dans le nom d'origine
    art_m = re.search(r'\((L\'|Le|La|Les|Un|Une|The)\)\s*$', base, re.IGNORECASE)
    series = series.strip(' -–—_,.;:')
    if art_m and not series.lower().startswith(art_m.group(1).lower()):
        art = art_m.group(1)
        series = f"{art}{'' if art.endswith(chr(39)) else ' '}{series}"

    return {
        'series': series.strip(),
        'tome': tome,
        'is_oneshot': is_oneshot,
        'is_integral': is_integral,
        'year': year,
        'authors': authors,
        'clean_title': no_parens.strip(),
    }


def get_search_keywords(filename, max_keywords=3):
    """Extrait les mots-clés les plus distinctifs de la série (sans numéros 09/T09 qui bloquent Everything)."""
    meta = parse_bd_metadata(filename)
    series_norm = normalize(meta['series'])
    words = [w for w in series_norm.split() if len(w) >= 2 and not w.isdigit() and w not in STOP_WORDS]
    if not words:
        name = normalize(filename)
        words = [w for w in name.split() if len(w) >= 2 and not w.isdigit() and w not in STOP_WORDS]
    if not words:
        words = [w for w in normalize(filename).split() if len(w) >= 2]
    return words[:max_keywords]


def fuzzy_score(telegram_filename, collection_filename):
    """
    Retourne un score de similarité 0-100 entre deux noms de fichiers BD
    en tenant compte des métadonnées structurées (série + tome + titre d'album).
    """
    m1 = parse_bd_metadata(telegram_filename)
    m2 = parse_bd_metadata(collection_filename)

    s1 = normalize(m1['series']) or normalize(telegram_filename)
    s2 = normalize(m2['series']) or normalize(collection_filename)
    series_ratio = SequenceMatcher(None, s1, s2).ratio()

    # Nettoyer les années et mentions techniques (N&B, Charyn, etc.) pour comparer le titre d'album
    def _clean_album(meta, raw_fn):
        t = normalize(meta['clean_title'] or raw_fn)
        t = re.sub(r'\b(19[5-9]\d|20[0-3]\d|n b|nb|vf|vo|fr|digital|retail|hd)\b', ' ', t)
        return re.sub(r'\s+', ' ', t).strip()

    a1 = _clean_album(m1, telegram_filename)
    a2 = _clean_album(m2, collection_filename)
    raw_ratio = SequenceMatcher(None, a1, a2).ratio()

    # Si les deux ont un numéro de tome explicite :
    if m1['tome'] is not None and m2['tome'] is not None:
        if m1['tome'] != m2['tome']:
            return min(45, int(series_ratio * 45))
        base_score = int(series_ratio * 92 + 8) if series_ratio >= 0.72 else int(series_ratio * 85)
        return min(100, max(base_score, int(raw_ratio * 100)))

    # Si l'un est une intégrale et l'autre un tome isolé
    if m1['is_integral'] != m2['is_integral'] and (m1['tome'] is not None or m2['tome'] is not None):
        return min(58, int(series_ratio * 60))

    # Si l'un a un tome et pas l'autre -> prudence
    if (m1['tome'] is not None) != (m2['tome'] is not None):
        return min(65, int(raw_ratio * 70))

    # Aucun tome explicite (ex: "Blutch - Peplum" vs "Blutch - Mitchum") :
    # Comparer la partie après le premier séparateur si les deux en ont un, sinon le titre complet
    sub1 = re.split(r'\s+[-–—]\s+', m1['clean_title'], maxsplit=1)
    sub2 = re.split(r'\s+[-–—]\s+', m2['clean_title'], maxsplit=1)
    if len(sub1) > 1 and len(sub2) > 1:
        sub_ratio = SequenceMatcher(None, normalize(sub1[1]), normalize(sub2[1])).ratio()
        if sub_ratio < 0.55:
            return min(45, int(sub_ratio * 65))
        return min(100, int((series_ratio * 0.35 + sub_ratio * 0.65) * 100))

    return min(100, int(raw_ratio * 100))


def rank_matches(telegram_filename, everything_results):
    """
    Score et classe les résultats Everything par rapport au fichier Telegram.
    Retourne une liste de dicts triée par score décroissant.
    """
    scored = []
    for result in everything_results:
        name = result.get('name', '')
        path = result.get('path', '')
        score = fuzzy_score(telegram_filename, name)
        scored.append({
            'filename': name,
            'path': path,
            'score': score,
            'size': result.get('size', 0),
            'full_path': os.path.join(path, name),
        })
    return sorted(scored, key=lambda x: x['score'], reverse=True)
