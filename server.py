from __future__ import annotations

import warnings
warnings.simplefilter("ignore", DeprecationWarning)

import cgi
import html
import io
import json
import math
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from docx import Document
    from docx.enum.text import WD_COLOR_INDEX
except Exception:  # pragma: no cover
    Document = None
    WD_COLOR_INDEX = None

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover
    PdfReader = None


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
MAX_UPLOAD_MB = 250
WEB_TIMEOUT = 8
BLOCK_WORDS = 120
BLOCK_STEP = 90
DEFAULT_WEB_QUERIES = 12
MAX_WEB_QUERIES = 30


STOPWORDS = {
    "a", "al", "algo", "ante", "antes", "como", "con", "contra", "cuando", "de",
    "del", "desde", "donde", "durante", "e", "el", "ella", "ellas", "ellos", "en",
    "entre", "era", "eran", "es", "esa", "ese", "eso", "esta", "este", "esto",
    "fue", "fueron", "ha", "han", "hasta", "hay", "la", "las", "le", "les",
    "lo", "los", "mas", "me", "mi", "mientras", "muy", "no", "o", "para",
    "pero", "por", "porque", "que", "se", "sin", "sobre", "su", "sus", "tambien",
    "te", "tiene", "tienen", "un", "una", "uno", "y", "ya",
    "the", "and", "of", "to", "in", "is", "it", "that", "for", "on", "with",
}

AI_CLICHES = {
    "en conclusion", "cabe destacar", "es importante mencionar", "por otro lado",
    "en este sentido", "de manera significativa", "en la actualidad",
    "en resumen", "es fundamental", "vale la pena mencionar", "asimismo",
    "furthermore", "moreover", "in conclusion", "it is important to note",
}


@dataclass
class SourceDoc:
    name: str
    text: str
    tokens: list[str]
    shingles: set[tuple[str, ...]]


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize(text: str) -> str:
    lowered = text.lower()
    lowered = lowered.translate(str.maketrans("\u00e1\u00e9\u00ed\u00f3\u00fa\u00fc\u00f1", "aeiouun"))
    return re.sub(r"[^a-z0-9]+", " ", lowered).strip()


def tokenize(text: str) -> list[str]:
    return [t for t in normalize(text).split() if len(t) > 1]


def split_sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[.!?;:])\s+|\n+", text)
    return [c.strip() for c in chunks if len(c.strip()) >= 35]


def shingles(tokens: list[str], size: int = 5) -> set[tuple[str, ...]]:
    if len(tokens) < size:
        return set()
    return {tuple(tokens[i:i + size]) for i in range(len(tokens) - size + 1)}


def text_blocks(text: str, words_per_block: int = BLOCK_WORDS, step: int = BLOCK_STEP) -> list[dict]:
    raw_words = re.findall(r"\S+", text)
    if not raw_words:
        return []
    blocks = []
    for start in range(0, len(raw_words), step):
        chunk = raw_words[start:start + words_per_block]
        if len(chunk) < 28 and blocks:
            break
        blocks.append({
            "index": len(blocks) + 1,
            "startWord": start + 1,
            "endWord": min(start + len(chunk), len(raw_words)),
            "text": " ".join(chunk),
            "tokens": tokenize(" ".join(chunk)),
        })
        if start + words_per_block >= len(raw_words):
            break
    return blocks


def keyword_weight(sentence: str) -> float:
    words = [w for w in tokenize(sentence) if w not in STOPWORDS]
    if not words:
        return 0
    unique = len(set(words))
    avg_len = sum(len(w) for w in words) / len(words)
    return unique * 1.5 + avg_len + min(len(words), 22) * 0.3


def extract_upload(field) -> tuple[str, str]:
    filename = Path(field.filename or "texto.txt").name
    raw = field.file.read()
    suffix = Path(filename).suffix.lower()

    if suffix == ".docx":
        return filename, extract_docx(raw)
    if suffix == ".pdf":
        return filename, extract_pdf(raw)
    if suffix not in {".txt", ".md", ".rtf", ""}:
        raise RuntimeError("Formato no soportado. Usa PDF, DOCX, TXT, MD o RTF.")
    return filename, raw.decode("utf-8", errors="ignore")


def extract_docx(raw: bytes) -> str:
    if Document is None:
        raise RuntimeError("python-docx no esta disponible.")
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        doc = Document(tmp_path)
        return clean_text("\n".join(p.text for p in doc.paragraphs))
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def extract_pdf(raw: bytes) -> str:
    if PdfReader is None:
        raise RuntimeError("pypdf no esta disponible.")
    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return clean_text("\n".join(pages))


def build_source_docs(fields) -> list[SourceDoc]:
    docs = []
    for field in fields:
        if not getattr(field, "filename", None):
            continue
        name, text = extract_upload(field)
        tokens = tokenize(text)
        docs.append(SourceDoc(name=name, text=text, tokens=tokens, shingles=shingles(tokens)))
    return docs


def local_similarity(target: str, sources: list[SourceDoc]) -> dict:
    target_tokens = tokenize(target)
    target_shingles = shingles(target_tokens)
    sentences = split_sentences(target)
    blocks = text_blocks(target)
    source_rows = []
    matches = []
    block_matches = []
    total_weight = 0.0
    matched_weight = 0.0

    for source in sources:
        overlap = target_shingles & source.shingles
        possible = max(len(target_shingles), 1)
        coverage = len(overlap) / possible
        source_rows.append({
            "name": source.name,
            "score": round(coverage * 100, 2),
            "sharedPhrases": len(overlap),
            "words": len(source.tokens),
        })

    for block in blocks:
        block_tokens = block["tokens"]
        block_shingles = shingles(block_tokens, 5)
        if not block_shingles:
            continue
        best = None
        best_score = 0.0
        for source in sources:
            shared = len(block_shingles & source.shingles)
            exact = shared / max(len(block_shingles), 1)
            coverage_source = shared / max(len(source.shingles), 1)
            score = max(exact, min(coverage_source * 1.3, 1))
            if score > best_score:
                best_score = score
                best = source.name
        if best and best_score >= 0.18:
            block_matches.append({
                "block": block["index"],
                "range": f'{block["startWord"]}-{block["endWord"]}',
                "source": best,
                "similarity": round(best_score * 100, 1),
                "excerpt": block["text"][:520],
                "level": "alta" if best_score >= 0.55 else "media",
            })

    for sentence in sentences:
        weight = max(len(tokenize(sentence)), 1)
        total_weight += weight
        best = None
        best_score = 0.0
        sentence_norm = normalize(sentence)
        sentence_shingles = shingles(tokenize(sentence), 4)
        for source in sources:
            if not source.text:
                continue
            exact = 0.0
            if sentence_shingles:
                exact = len(sentence_shingles & shingles(source.tokens, 4)) / max(len(sentence_shingles), 1)
            candidate_windows = find_candidate_windows(sentence_norm, source.text)
            fuzzy = max((SequenceMatcher(None, sentence_norm, c).ratio() for c in candidate_windows), default=0)
            score = max(exact, fuzzy)
            if score > best_score:
                best_score = score
                best = source.name
        if best and best_score >= 0.42:
            matched_weight += weight * min(best_score, 1)
            matches.append({
                "sentence": sentence,
                "source": best,
                "similarity": round(best_score * 100, 1),
                "level": "alta" if best_score >= 0.75 else "media",
            })

    sentence_overall = (matched_weight / total_weight * 100) if total_weight else 0
    block_overall = sum(m["similarity"] for m in block_matches) / max(len(blocks), 1)
    overall = max(sentence_overall, min(block_overall, 100))
    return {
        "overall": round(overall, 2),
        "sentenceOverall": round(sentence_overall, 2),
        "blockOverall": round(block_overall, 2),
        "analyzedBlocks": len(blocks),
        "sources": sorted(source_rows, key=lambda x: x["score"], reverse=True),
        "matches": sorted(matches, key=lambda x: x["similarity"], reverse=True)[:80],
        "blockMatches": sorted(block_matches, key=lambda x: x["similarity"], reverse=True)[:80],
    }


def find_candidate_windows(sentence_norm: str, source_text: str) -> list[str]:
    words = [w for w in sentence_norm.split() if w not in STOPWORDS]
    anchors = sorted(set(words), key=len, reverse=True)[:5]
    source_norm = normalize(source_text)
    windows = []
    for anchor in anchors:
        start = 0
        while True:
            idx = source_norm.find(anchor, start)
            if idx == -1:
                break
            windows.append(source_norm[max(0, idx - 180): idx + 360])
            start = idx + len(anchor)
            if len(windows) >= 12:
                return windows
    return windows[:12]


def ai_signal_report(text: str) -> dict:
    sentences = split_sentences(text)
    tokens = tokenize(text)
    if not tokens:
        return {"score": 0, "level": "sin datos", "signals": [], "warnings": ["No hay suficiente texto."]}

    counts = Counter(tokens)
    unique_ratio = len(counts) / len(tokens)
    top_ratio = sum(v for _, v in counts.most_common(12)) / len(tokens)
    lengths = [len(tokenize(s)) for s in sentences if tokenize(s)]
    avg_len = sum(lengths) / len(lengths) if lengths else 0
    variance = sum((l - avg_len) ** 2 for l in lengths) / len(lengths) if lengths else 0
    stddev = math.sqrt(variance)
    normalized = normalize(text)
    cliche_hits = sorted([c for c in AI_CLICHES if c in normalized])
    long_uniform = 1 if len(lengths) >= 6 and stddev < 5 and 14 <= avg_len <= 28 else 0
    repetition = min(top_ratio * 2.4, 1)
    low_diversity = max(0, (0.48 - unique_ratio) * 2.2)
    cliche_score = min(len(cliche_hits) / 6, 1)
    paragraph_count = max(text.count("\n\n") + 1, 1)
    sentence_density = len(sentences) / paragraph_count
    dense_score = 0.25 if sentence_density > 8 else 0

    raw_score = (long_uniform * 24) + (repetition * 25) + (low_diversity * 24) + (cliche_score * 20) + (dense_score * 7)
    score = round(min(raw_score, 100), 1)
    level = "alto" if score >= 65 else "medio" if score >= 38 else "bajo"

    signals = [
        {"label": "Variedad de vocabulario", "value": round(unique_ratio, 3), "note": "Mas alto suele indicar escritura mas natural o tecnica."},
        {"label": "Repeticion de terminos frecuentes", "value": round(top_ratio, 3), "note": "Si sube demasiado, el texto puede sentirse mecanico."},
        {"label": "Longitud promedio de oracion", "value": round(avg_len, 1), "note": "Oraciones muy parejas son una senal, no una prueba."},
        {"label": "Variacion entre oraciones", "value": round(stddev, 1), "note": "Menor variacion aumenta sospecha de uniformidad."},
        {"label": "Frases genericas detectadas", "value": len(cliche_hits), "note": ", ".join(cliche_hits[:8]) or "No se detectaron frases comunes."},
    ]
    warnings = [
        "La deteccion de IA es probabilistica y puede fallar con textos humanos muy pulidos o textos IA editados.",
        "Usa este resultado como orientacion para revisar, no como acusacion definitiva.",
    ]
    return {"score": score, "level": level, "signals": signals, "segments": ai_segments(text), "warnings": warnings}


def ai_segments(text: str) -> list[dict]:
    segments = []
    for sentence in split_sentences(text):
        norm = normalize(sentence)
        tokens = tokenize(sentence)
        if len(tokens) < 10:
            continue
        unique_ratio = len(set(tokens)) / max(len(tokens), 1)
        cliches = [c for c in AI_CLICHES if c in norm]
        score = 0
        reasons = []
        if cliches:
            score += min(35, len(cliches) * 16)
            reasons.append("frases genericas")
        if 16 <= len(tokens) <= 32:
            score += 18
            reasons.append("longitud academica uniforme")
        if unique_ratio < 0.72:
            score += 22
            reasons.append("baja variedad de vocabulario")
        if re.search(r"\b(asimismo|ademas|por otro lado|en conclusion|en resumen|cabe destacar)\b", norm):
            score += 15
            reasons.append("transicion comun de texto IA")
        if score >= 30:
            segments.append({
                "sentence": sentence,
                "score": min(score, 100),
                "level": "alta" if score >= 65 else "media",
                "reason": ", ".join(reasons),
            })
    return sorted(segments, key=lambda item: item["score"], reverse=True)[:80]


def choose_web_queries(text: str, limit: int) -> list[str]:
    sentences = split_sentences(text)
    ranked = sorted(sentences, key=keyword_weight, reverse=True)
    queries = []
    seen = set()
    for sentence in ranked:
        compact = " ".join(sentence.split())
        if len(compact) < 55:
            continue
        query = compact[:180]
        key = normalize(query[:90])
        if key not in seen:
            seen.add(key)
            queries.append(query)
        if len(queries) >= limit:
            break
    return queries


def web_review(text: str, enabled: bool, limit: int = DEFAULT_WEB_QUERIES) -> dict:
    if not enabled:
        return {"enabled": False, "queries": [], "results": [], "score": 0, "note": "Revision web desactivada."}

    queries = choose_web_queries(text, limit)
    results = []
    matched = 0
    for query in queries:
        found = search_duckduckgo(query, exact=True)
        if not found or (len(found) == 1 and found[0].get("url") == ""):
            found = search_duckduckgo(query, exact=False)
        best_score = 0.0
        best_item = None
        for item in found[:5]:
            haystack = normalize((item.get("title", "") + " " + item.get("snippet", ""))[:1500])
            score = SequenceMatcher(None, normalize(query), haystack).ratio()
            if score > best_score:
                best_score = score
                best_item = item
        if best_item and best_score >= 0.36:
            matched += 1
            results.append({
                "query": query,
                "title": best_item.get("title"),
                "url": best_item.get("url"),
                "snippet": best_item.get("snippet"),
                "similarity": round(best_score * 100, 1),
            })
        else:
            results.append({"query": query, "title": None, "url": None, "snippet": "Sin coincidencia fuerte en resultados publicos.", "similarity": 0})
    score = round((matched / max(len(queries), 1)) * 100, 2)
    return {
        "enabled": True,
        "queries": queries,
        "results": results,
        "score": score,
        "note": "Compara frases contra resultados publicos. No incluye bases privadas academicas.",
    }


def search_duckduckgo(query: str, exact: bool = True) -> list[dict]:
    query_text = f'"{query}"' if exact else query
    params = urllib.parse.urlencode({"q": query_text})
    url = f"https://duckduckgo.com/html/?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 IronNova Integrity"})
    try:
        with urllib.request.urlopen(req, timeout=WEB_TIMEOUT) as response:
            body = response.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        return [{"title": "No se pudo consultar internet", "url": "", "snippet": str(exc)}]

    blocks = re.findall(r'<a rel="nofollow" class="result__a" href="(.*?)".*?>(.*?)</a>.*?<a class="result__snippet".*?>(.*?)</a>', body, re.S)
    results = []
    for href, title, snippet in blocks:
        clean_url = html.unescape(re.sub(r"<.*?>", "", href))
        if "uddg=" in clean_url:
            parsed = urllib.parse.parse_qs(urllib.parse.urlparse(clean_url).query)
            clean_url = parsed.get("uddg", [clean_url])[0]
        results.append({
            "title": html.unescape(re.sub(r"<.*?>", "", title)).strip(),
            "url": clean_url,
            "snippet": html.unescape(re.sub(r"<.*?>", " ", snippet)).strip(),
        })
    return results[:8]


def recommendations(local_score: float, ai_score: float, web_score: float, matches: list[dict]) -> list[str]:
    notes = []
    if local_score >= 30:
        notes.append("Reescribir o citar las secciones con coincidencias altas contra documentos cargados.")
    elif local_score >= 12:
        notes.append("Revisar las coincidencias medias: pueden ser definiciones, metodologia o texto sin cita.")
    else:
        notes.append("La similitud local es baja; aun asi revisa frases tecnicas largas sin cita.")
    if web_score >= 35:
        notes.append("Hay senales web: abre las fuentes encontradas y confirma si necesitas cita textual o parafrasis.")
    if ai_score >= 65:
        notes.append("El texto tiene senales altas de escritura IA; agrega analisis propio, ejemplos concretos y variacion de estilo.")
    elif ai_score >= 38:
        notes.append("Hay algunas senales de IA; conviene humanizar transiciones, variar oraciones y precisar argumentos.")
    if matches:
        notes.append("Prioriza las coincidencias mayores al 75%, porque son las mas riesgosas en una revision academica.")
    return notes


def analyze(form) -> dict:
    target_text = form.getfirst("text", "").strip()
    target_file = form["target"] if "target" in form and getattr(form["target"], "filename", None) else None
    if target_file is not None:
        _, file_text = extract_upload(target_file)
        target_text = f"{target_text}\n\n{file_text}".strip()
    target_text = clean_text(target_text)
    if len(tokenize(target_text)) < 20:
        raise ValueError("Necesito al menos 20 palabras para una revision util.")

    corpus_fields = []
    if "corpus" in form:
        raw = form["corpus"]
        corpus_fields = raw if isinstance(raw, list) else [raw]
    sources = build_source_docs(corpus_fields)
    empty_local = {
        "overall": 0,
        "sentenceOverall": 0,
        "blockOverall": 0,
        "analyzedBlocks": len(text_blocks(target_text)),
        "sources": [],
        "matches": [],
        "blockMatches": [],
    }
    local = local_similarity(target_text, sources) if sources else empty_local
    ai = ai_signal_report(target_text)
    web_enabled = form.getfirst("web", "false") == "true"
    web_limit = int(form.getfirst("webLimit", str(DEFAULT_WEB_QUERIES)) or DEFAULT_WEB_QUERIES)
    web = web_review(target_text, web_enabled, max(1, min(web_limit, MAX_WEB_QUERIES)))
    recs = recommendations(local["overall"], ai["score"], web["score"], local["matches"])
    risk = round(min(100, local["overall"] * 0.62 + web["score"] * 0.23 + ai["score"] * 0.15), 2)
    report_id = time.strftime("%Y%m%d_%H%M%S")
    result = {
        "id": report_id,
        "createdAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "wordCount": len(tokenize(target_text)),
        "sentenceCount": len(split_sentences(target_text)),
        "blockCount": local["analyzedBlocks"],
        "maxUploadMb": MAX_UPLOAD_MB,
        "risk": risk,
        "local": local,
        "ai": ai,
        "web": web,
        "recommendations": recs,
        "downloads": {
            "markedDocx": f"/reports/{report_id}/documento-senalado.docx",
            "certificateDocx": f"/reports/{report_id}/certificado-antiplagio.docx",
            "json": f"/reports/{report_id}/reporte.json",
        },
        "disclaimer": "Herramienta de apoyo. No equivale a Turnitin ni a un dictamen definitivo de IA.",
    }
    save_report(result, target_text)
    return result


def save_report(result: dict, target_text: str) -> None:
    REPORTS.mkdir(exist_ok=True)
    folder = REPORTS / result["id"]
    folder.mkdir(exist_ok=True)
    (folder / "reporte.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    create_marked_docx(folder / "documento-senalado.docx", result, target_text)
    create_certificate_docx(folder / "certificado-antiplagio.docx", result)


def create_marked_docx(path: Path, result: dict, target_text: str) -> None:
    if Document is None or WD_COLOR_INDEX is None:
        return
    doc = Document()
    doc.add_heading("IronNova Antiplagio - Documento señalado", 0)
    doc.add_paragraph(f"Fecha: {result['createdAt']}")
    doc.add_paragraph(f"Palabras revisadas: {result['wordCount']}")
    doc.add_paragraph(f"Riesgo general: {result['risk']}%")
    doc.add_paragraph("Colores: amarillo = posible plagio/similitud; turquesa = posible escritura IA.")

    doc.add_heading("Resumen", level=1)
    for item in result["recommendations"]:
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("Partes señaladas por similitud", level=1)
    local_items = result["local"].get("blockMatches", []) or result["local"].get("matches", [])
    if local_items:
        for item in local_items[:60]:
            p = doc.add_paragraph()
            p.add_run(f"Coincidencia {item.get('similarity', 0)}% - Fuente: {item.get('source', 'documento fuente')}").bold = True
            p = doc.add_paragraph()
            excerpt = item.get("excerpt") or item.get("sentence") or ""
            run = p.add_run(excerpt)
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    else:
        doc.add_paragraph("No se encontraron coincidencias relevantes en las fuentes cargadas.")

    doc.add_heading("Partes señaladas por posible IA", level=1)
    ai_items = result["ai"].get("segments", [])
    if ai_items:
        for item in ai_items[:60]:
            p = doc.add_paragraph()
            p.add_run(f"Señal {item['score']}% - {item['reason']}").bold = True
            p = doc.add_paragraph()
            run = p.add_run(item["sentence"])
            run.font.highlight_color = WD_COLOR_INDEX.TURQUOISE
    else:
        doc.add_paragraph("No se detectaron fragmentos fuertes de posible IA.")

    doc.add_heading("Texto completo revisado", level=1)
    for paragraph in target_text.split("\n\n"):
        if paragraph.strip():
            doc.add_paragraph(paragraph.strip())
    doc.save(path)


def create_certificate_docx(path: Path, result: dict) -> None:
    if Document is None:
        return
    doc = Document()
    doc.add_heading("Certificado de revisión antiplagio", 0)
    doc.add_paragraph("IronNova Antiplagio")
    doc.add_paragraph(f"Codigo de certificado: {result['id']}")
    doc.add_paragraph(f"Fecha de revision: {result['createdAt']}")
    doc.add_paragraph(f"Palabras revisadas: {result['wordCount']}")
    doc.add_paragraph(f"Riesgo general: {result['risk']}%")
    doc.add_paragraph(f"Similitud contra documentos propios: {result['local']['overall']}%")
    doc.add_paragraph(f"Coincidencia web publica: {result['web']['score']}%")
    doc.add_paragraph(f"Senales de IA: {result['ai']['score']}% ({result['ai']['level']})")
    doc.add_paragraph("Este certificado corresponde a una revision automatizada local. No reemplaza Turnitin ni bases privadas academicas.")
    doc.add_paragraph("Firma: IronNova Antiplagio")
    doc.save(path)


class Handler(BaseHTTPRequestHandler):
    server_version = "IronNovaIntegrity/1.0"

    def log_message(self, format, *args):
        return

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in {"/", "/index.html", "/ironnova-antiplagio", "/irinnova-antiplagio"}:
            return self.send_file(STATIC / "index.html", "text/html; charset=utf-8")
        if parsed.path.startswith("/reports/"):
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3:
                report_id, filename = parts[1], parts[2]
                if filename.endswith(".docx"):
                    return self.send_file(REPORTS / report_id / filename, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                if filename.endswith(".json"):
                    return self.send_file(REPORTS / report_id / filename, "application/json; charset=utf-8")
            return self.send_error(404)
        if parsed.path.startswith("/static/"):
            file_path = STATIC / parsed.path.removeprefix("/static/")
            ctype = {
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".ico": "image/x-icon",
            }.get(file_path.suffix, "application/octet-stream")
            return self.send_file(file_path, ctype)
        self.send_error(404)

    def do_POST(self):
        if self.path != "/api/analyze":
            return self.send_error(404)
        length = int(self.headers.get("content-length", "0"))
        if length > MAX_UPLOAD_MB * 1024 * 1024:
            return self.json_response({"error": f"Maximo {MAX_UPLOAD_MB} MB por revision."}, 413)
        try:
            form = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("content-type"),
            })
            result = analyze(form)
            self.json_response(result)
        except Exception as exc:
            self.json_response({"error": str(exc)}, 400)

    def send_file(self, path: Path, content_type: str):
        if not path.exists() or not path.is_file():
            return self.send_error(404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def json_response(self, payload: dict, status: int = 200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    DATA.mkdir(exist_ok=True)
    STATIC.mkdir(exist_ok=True)
    REPORTS.mkdir(exist_ok=True)
    port = int(os.environ.get("PORT", "8765"))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
