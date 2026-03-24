#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    from qdrant_client import QdrantClient
    from qdrant_client import models as qdrant_models
except ImportError:  # pragma: no cover - optional until dependencies are installed
    QdrantClient = None
    qdrant_models = None


DEFAULT_ROOT = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SKILL_VAULT_ROOT", str(DEFAULT_ROOT))).expanduser().resolve()
CACHE_DIR = ROOT / ".skills-cache"
MANIFEST_PATH = ROOT / "skills-manifest.json"
INDEX_PATH = CACHE_DIR / "skills-index.json"
QUALITY_REPORT_PATH = CACHE_DIR / "quality-report.json"
LEARNED_DIR = ROOT / "learned"
VECTOR_DB_DIR = CACHE_DIR / "qdrant"
VECTOR_COLLECTION_NAME = "skill_vault_sections"
QDRANT_URL_ENV = "SKILL_VAULT_QDRANT_URL"
QDRANT_API_KEY_ENV = "SKILL_VAULT_QDRANT_API_KEY"
SCRIPT_NAME = Path(__file__).name


PROFILE_PRESETS = {
    "quality": {
        "embedding_model": "qwen3-embedding:8b-q8_0",
        "judge_models": [
            "sjo/deepseek-r1-8b-llama-distill-abliterated-q8_0:latest",
            "huihui_ai/glm-4.7-flash-abliterated:latest",
        ],
        "assessment_models": [
            "sjo/deepseek-r1-8b-llama-distill-abliterated-q8_0:latest",
            "llama3.2:3b",
            "huihui_ai/glm-4.7-flash-abliterated:latest",
        ],
        "candidate_count": 14,
        "result_count": 5,
        "embed_batch_size": 8,
    },
    "fast": {
        "embedding_model": "bge-m3:latest",
        "judge_models": [
            "llama3.2:3b",
            "huihui_ai/glm-4.7-flash-abliterated:latest",
        ],
        "assessment_models": [
            "llama3.2:3b",
        ],
        "candidate_count": 10,
        "result_count": 5,
        "embed_batch_size": 16,
    },
}


FAMILY_META = {
    "apple-hig": {
        "label": "Apple HIG",
        "priority": 0.98,
        "platforms": ["ios", "ipados", "macos", "visionos", "watchos", "tvos"],
        "source": "Apple Human Interface Guidelines",
    },
    "expo": {
        "label": "Expo",
        "priority": 0.93,
        "platforms": ["expo", "react-native", "ios", "android"],
        "source": "expo/skills",
    },
    "stitch": {
        "label": "Stitch",
        "priority": 0.85,
        "platforms": ["web", "design-system", "prompting"],
        "source": "google-labs-code/stitch-skills",
    },
    "vercel": {
        "label": "Vercel",
        "priority": 0.8,
        "platforms": ["web", "frontend", "accessibility"],
        "source": "vercel-labs",
    },
    "learned": {
        "label": "Learned",
        "priority": 0.76,
        "platforms": ["web", "frontend", "design-system"],
        "source": "local-memory",
    },
    "misc": {
        "label": "Misc",
        "priority": 0.6,
        "platforms": [],
        "source": "local",
    },
}


TOPIC_RULES = {
    "color": ["color", "colors", "palette", "contrast", "tint", "tinted", "vibrant"],
    "typography": ["typography", "type", "font", "fonts", "dynamic", "label", "labels", "text"],
    "iconography": ["icon", "icons", "symbol", "symbols", "sf", "glyph", "app-icon"],
    "layout": ["layout", "spacing", "grid", "scroll", "sidebar", "split", "list", "table"],
    "navigation": ["navigation", "tab", "tabs", "toolbar", "toolbars", "header", "headers", "sidebar"],
    "forms": ["form", "forms", "input", "inputs", "text-field", "text-fields", "search-field", "button", "buttons", "menu", "menus"],
    "search": ["search", "filter", "filters", "query", "discover", "discovery"],
    "motion": ["motion", "animation", "animations", "transition", "transitions", "reanimated"],
    "accessibility": ["accessibility", "aria", "voiceover", "focus", "contrast", "keyboard", "rtl", "right-to-left"],
    "theming": ["dark-mode", "theme", "themes", "materials", "liquid", "glass"],
    "prompting": ["prompt", "prompts", "mapping", "design-system", "stitch"],
    "native-ui": ["native", "expo", "ios", "android", "react-native"],
    "app-branding": ["app-icon", "branding", "brand"],
}


KIND_RULES = [
    ("foundation", ["color", "typography", "layout", "dark-mode", "materials", "accessibility", "right-to-left"]),
    ("component", ["buttons", "toolbars", "tab-bars", "sidebars", "search-fields", "text-fields", "labels", "menus", "lists-and-tables", "scroll-views", "segmented-controls", "app-icons", "icons", "controls", "tabs"]),
    ("implementation", ["expo", "native", "gradients", "visual-effects", "animations", "search", "building-native-ui"]),
    ("review", ["guidelines", "rules"]),
    ("design-system", ["design-md", "design-expert", "design-mappings", "prompt-keywords"]),
]


QUERY_ALIASES = {
    "fonts": ["font", "typography"],
    "font": ["fonts", "typography"],
    "icons": ["icon", "iconography", "symbols", "sf"],
    "icon": ["icons", "symbols", "sf"],
    "symbol": ["symbols", "iconography", "sf"],
    "symbols": ["symbol", "sf", "icons"],
    "colors": ["color", "palette", "contrast"],
    "color": ["colors", "palette", "contrast"],
    "palette": ["color", "colors", "theme"],
    "theme": ["theming", "dark", "dark-mode", "materials"],
    "theming": ["theme", "dark-mode", "materials"],
    "motion": ["animation", "animations", "transition"],
    "animation": ["motion", "animations", "transition"],
    "tabs": ["tab", "tab-bars", "navigation"],
    "tab": ["tabs", "tab-bars", "navigation"],
    "forms": ["form", "inputs", "text-fields"],
    "form": ["forms", "inputs", "text-fields"],
    "rtl": ["right", "left", "right-to-left", "localization"],
}


QUALITY_WEIGHTS = {
    "signal_to_noise": 0.22,
    "specificity": 0.2,
    "actionability": 0.2,
    "design_judgment": 0.18,
    "implementation_utility": 0.2,
}


SKILL_DOC_IGNORE_NAMES = {
    "README.md",
    "MCP_SERVER.md",
}


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return value or "item"


def short_text(text: str, limit: int = 260) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def strip_markdown_links(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", text)
    return text


def clean_display_title(text: str) -> str:
    text = strip_markdown_links(text).strip().strip('"')
    for suffix in [
        " | Apple Developer Documentation",
        " | Apple Human Interface Guidelines",
    ]:
        if text.endswith(suffix):
            text = text[: -len(suffix)].rstrip()
    return text


def keep_label_from_score(score: int) -> str:
    if score >= 75:
        return "core"
    if score >= 60:
        return "supporting"
    if score >= 45:
        return "optional"
    return "skip"


def is_valid_quality_result(result: dict[str, Any]) -> bool:
    allowed_keep = {"core", "supporting", "optional", "skip"}
    if result.get("keep") not in allowed_keep:
        return False
    note = str(result.get("note", "")).strip().lower()
    if not note or note in {"one sentence", "one-sentence", "placeholder", "todo"}:
        return False
    score_keys = [
        "signal_to_noise",
        "specificity",
        "actionability",
        "design_judgment",
        "implementation_utility",
        "overall",
    ]
    values = []
    for key in score_keys:
        value = result.get(key)
        if not isinstance(value, (int, float)):
            return False
        values.append(float(value))
    if all(value <= 0 for value in values):
        return False
    if max(values) <= 5:
        return False
    return True


def cos_sim(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] += 1.0 / (k + rank)
    return scores


def safe_json_dumps(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end_index = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_index = idx
            break
    if end_index is None:
        for idx in range(1, len(lines)):
            line = lines[idx]
            if not line.strip():
                end_index = idx
                break
            if not re.match(r"^[A-Za-z0-9_-]+\s*:", line):
                end_index = 0
                break
    if end_index is None:
        return {}, text
    if end_index == 0:
        return {}, text
    raw = lines[1:end_index]
    body = "\n".join(lines[end_index + 1 :])
    data: dict[str, Any] = {}
    current_key: str | None = None
    for line in raw:
        if not line.strip():
            continue
        if re.match(r"^[A-Za-z0-9_-]+\s*:", line):
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip().strip('"')
            if value:
                data[key] = value
                current_key = key
            else:
                data[key] = []
                current_key = key
        elif current_key and line.lstrip().startswith("- ") and isinstance(data.get(current_key), list):
            data[current_key].append(line.lstrip()[2:].strip().strip('"'))
    return data, body


def parse_headings(text: str) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    in_code = False
    stack: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", stripped)
        if not match:
            continue
        level = len(match.group(1))
        title = re.sub(r"\s+#*$", "", match.group(2)).strip()
        title = clean_display_title(title)
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        path = [item["title"] for item in stack] + [title]
        record = {
            "level": level,
            "title": title,
            "line": line_no,
            "path": path,
        }
        headings.append(record)
        stack.append({"level": level, "title": title})
    return headings


def first_paragraph(text: str) -> str:
    for chunk in re.split(r"\n\s*\n", text):
        line = chunk.strip()
        if not line:
            continue
        if line.startswith("#") or line.startswith("![") or line.startswith("|") or line.startswith(">"):
            continue
        if line.startswith("```"):
            continue
        line = strip_markdown_links(line)
        return short_text(line, 400)
    return ""


def count_code_blocks(text: str) -> int:
    return text.count("```") // 2


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def iso_utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def infer_keep_label(doc: dict[str, Any], quality_by_doc: dict[str, dict[str, Any]] | None = None) -> str:
    if quality_by_doc and doc["id"] in quality_by_doc:
        return str(quality_by_doc[doc["id"]].get("keep", "unknown"))
    return keep_label_from_score(doc.get("heuristic_quality", {}).get("overall", 0))


def is_meta_heading(title: str) -> bool:
    lowered = clean_display_title(title).lower()
    meta_markers = [
        "resources",
        "related",
        "developer documentation",
        "videos",
        "change log",
        "changelog",
        "output format",
    ]
    return any(marker in lowered for marker in meta_markers)


def is_support_heading(title: str) -> bool:
    lowered = clean_display_title(title).lower()
    support_markers = [
        "platform considerations",
        "specifications",
        "usage example",
        "tips for success",
        "common pitfalls",
    ]
    return any(marker in lowered for marker in support_markers)


def is_best_practice_heading(title: str) -> bool:
    lowered = clean_display_title(title).lower()
    markers = [
        "best practices",
        "general styling rules",
        "text styling",
        "prompt enhancement pipeline",
        "workflows",
        "rules",
    ]
    return any(marker in lowered for marker in markers)


def looks_like_audit_query(query: str) -> bool:
    lowered = query.lower()
    audit_markers = [
        "aria",
        "focus-visible",
        "focus visible",
        "autocomplete",
        "inputmode",
        "htmlfor",
        "anti-pattern",
        "antipattern",
        "a11y",
        "keyboard",
        "lint",
        "audit",
        "review",
        "checklist",
    ]
    return any(marker in lowered for marker in audit_markers)


def looks_like_visual_design_query(query: str) -> bool:
    lowered = query.lower()
    markers = [
        "color",
        "palette",
        "typography",
        "font",
        "layout",
        "grid",
        "spacing",
        "icon",
        "symbol",
        "sf symbols",
        "motion",
        "animation",
        "glass",
        "material",
        "tabs",
        "toolbar",
        "sidebar",
        "ios",
        "native",
    ]
    return any(marker in lowered for marker in markers)


def detect_family(path: Path) -> str:
    stem = path.stem
    for prefix in ("apple-hig", "expo", "stitch", "vercel"):
        if stem.startswith(prefix):
            return prefix
    if path.parent.name == "learned":
        return "learned"
    return "misc"


def infer_kind(path: Path, title: str) -> str:
    target = f"{path.stem} {title}".lower()
    for kind, needles in KIND_RULES:
        if any(needle in target for needle in needles):
            return kind
    return "guide"


def infer_topics(path: Path, title: str, summary: str, headings: list[dict[str, Any]]) -> list[str]:
    source = " ".join([
        path.stem.replace("_", "-").lower(),
        title.lower(),
        summary.lower(),
        " ".join(h["title"].lower() for h in headings[:12]),
    ])
    found = []
    for topic, needles in TOPIC_RULES.items():
        if any(needle in source for needle in needles):
            found.append(topic)
    return found or ["design"]


def infer_platforms(family: str, text: str) -> list[str]:
    base = list(FAMILY_META.get(family, FAMILY_META["misc"])["platforms"])
    lowered = text.lower()
    for token in ["ios", "ipados", "macos", "visionos", "watchos", "tvos", "android", "web"]:
        if token in lowered and token not in base:
            base.append(token)
    return base


def heuristic_quality(doc: dict[str, Any]) -> dict[str, int]:
    headings = doc["heading_count"]
    code_blocks = doc["code_block_count"]
    lines = doc["line_count"]
    summary = doc["summary"]
    source_present = 1 if doc.get("source") else 0
    topic_count = len(doc.get("topics", []))
    action_words = len(re.findall(r"\b(use|avoid|prefer|consider|always|never|ensure|support|include|display|provide)\b", doc["search_text"]))
    signal = 40 + min(20, headings * 3) + min(18, code_blocks * 5) + min(8, topic_count * 2) + (8 if source_present else 0)
    specificity = 38 + min(20, headings * 2) + min(16, code_blocks * 4) + min(12, action_words // 4) + (10 if summary else 0)
    actionability = 35 + min(25, code_blocks * 6) + min(18, action_words // 3) + min(8, headings * 2)
    design_judgment = 42 + min(16, topic_count * 3) + min(12, headings * 2) + (10 if doc["family"] == "apple-hig" else 0)
    implementation_utility = 32 + min(25, code_blocks * 6) + min(15, headings * 2) + (12 if doc["family"] == "expo" else 0)
    penalties = 0
    if lines < 40:
        penalties += 8
    if not summary:
        penalties += 4
    if doc["kind"] == "review":
        penalties += 4
    scores = {
        "signal_to_noise": max(0, min(100, signal - penalties)),
        "specificity": max(0, min(100, specificity - penalties)),
        "actionability": max(0, min(100, actionability - penalties)),
        "design_judgment": max(0, min(100, design_judgment - penalties)),
        "implementation_utility": max(0, min(100, implementation_utility - penalties)),
    }
    overall = 0.0
    for key, weight in QUALITY_WEIGHTS.items():
        overall += scores[key] * weight
    scores["overall"] = round(overall)
    return scores


def extract_json_fragment(text: str) -> Any:
    decoder = json.JSONDecoder()
    candidates: list[Any] = []
    for idx, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[idx:])
        except Exception:
            continue
        candidates.append(obj)
    if not candidates:
        raise ValueError(f"No JSON object found in response: {text[:400]}")
    return candidates[-1]


def markdown_lines(text: str) -> list[str]:
    return text.splitlines()


def build_sections(doc: dict[str, Any], text: str) -> list[dict[str, Any]]:
    lines = markdown_lines(text)
    headings = parse_headings(text)
    sections: list[dict[str, Any]] = []
    if not headings:
        excerpt = first_paragraph(text)
        sections.append(
            {
                "section_id": f"{doc['id']}::root",
                "doc_id": doc["id"],
                "path": doc["path"],
                "title": doc["title"],
                "heading": doc["title"],
                "heading_path": [doc["title"]],
                "line_start": 1,
                "line_end": len(lines),
                "text": text,
                "excerpt": excerpt,
                "token_count": len(tokenize(text)),
            }
        )
        return sections

    for idx, heading in enumerate(headings):
        start_line = heading["line"]
        end_line = headings[idx + 1]["line"] - 1 if idx + 1 < len(headings) else len(lines)
        body = "\n".join(lines[start_line - 1 : end_line]).strip()
        excerpt = first_paragraph(body)
        section_slug = slugify("--".join(heading["path"]))
        sections.append(
            {
                "section_id": f"{doc['id']}::{section_slug}",
                "doc_id": doc["id"],
                "path": doc["path"],
                "title": doc["title"],
                "heading": heading["title"],
                "heading_path": heading["path"],
                "line_start": start_line,
                "line_end": end_line,
                "text": body,
                "excerpt": excerpt,
                "token_count": len(tokenize(body)),
            }
        )
    return sections


def build_search_text(doc: dict[str, Any], section: dict[str, Any] | None = None) -> str:
    parts = [
        doc["id"],
        doc["title"],
        doc["family"],
        doc["kind"],
        " ".join(doc.get("topics", [])),
        doc.get("summary", ""),
    ]
    if section is not None:
        parts.extend(
            [
                " ".join(section.get("heading_path", [])),
                section.get("excerpt", ""),
                short_text(section.get("text", ""), 1600),
            ]
        )
    return "\n".join(part for part in parts if part)


def iter_markdown_paths() -> list[Path]:
    paths = [
        path for path in sorted(ROOT.glob("*.md")) if path.name not in SKILL_DOC_IGNORE_NAMES
    ]
    if LEARNED_DIR.exists():
        paths.extend(
            path
            for path in sorted(LEARNED_DIR.rglob("*.md"))
            if path.is_file() and path.name not in SKILL_DOC_IGNORE_NAMES
        )
    return paths


def load_quality_by_doc() -> dict[str, dict[str, Any]]:
    if not QUALITY_REPORT_PATH.exists():
        return {}
    payload = json.loads(QUALITY_REPORT_PATH.read_text(encoding="utf-8"))
    return {
        item["doc_id"]: item
        for item in payload.get("documents", [])
        if isinstance(item, dict) and item.get("doc_id")
    }


def require_qdrant() -> None:
    if QdrantClient is None or qdrant_models is None:
        raise RuntimeError(
            "qdrant-client is not installed. Install project dependencies in the local venv or container."
        )


def get_qdrant_client() -> "QdrantClient":
    require_qdrant()
    qdrant_url = os.environ.get(QDRANT_URL_ENV)
    if qdrant_url:
        return QdrantClient(url=qdrant_url, api_key=os.environ.get(QDRANT_API_KEY_ENV), timeout=30)
    VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(VECTOR_DB_DIR))


def qdrant_point_payload(doc: dict[str, Any], section: dict[str, Any]) -> dict[str, Any]:
    quality = doc.get("quality") or {}
    return {
        "section_id": section["section_id"],
        "doc_id": doc["id"],
        "path": doc["path"],
        "title": doc["title"],
        "family": doc["family"],
        "kind": doc["kind"],
        "topics": doc["topics"],
        "platforms": doc["platforms"],
        "root": doc.get("root", "vault"),
        "keep": doc.get("keep", infer_keep_label(doc)),
        "quality_overall": quality.get("overall", doc.get("heuristic_quality", {}).get("overall", 0)),
        "heading": section["heading"],
        "heading_path": section["heading_path"],
        "excerpt": section["excerpt"],
        "line_start": section["line_start"],
        "line_end": section["line_end"],
        "token_count": section["token_count"],
    }


def qdrant_point_id(section_id: str) -> str:
    digest = hashlib.sha1(section_id.encode("utf-8")).hexdigest()
    return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def rebuild_qdrant_collection(index: dict[str, Any], vectors: list[list[float]]) -> dict[str, Any]:
    if not vectors:
        return {"backend": "qdrant-local", "collection": VECTOR_COLLECTION_NAME, "size": 0, "points": 0}
    client = get_qdrant_client()
    if client.collection_exists(VECTOR_COLLECTION_NAME):
        client.delete_collection(VECTOR_COLLECTION_NAME)
    client.create_collection(
        collection_name=VECTOR_COLLECTION_NAME,
        vectors_config=qdrant_models.VectorParams(
            size=len(vectors[0]),
            distance=qdrant_models.Distance.COSINE,
        ),
    )
    docs_by_id = {doc["id"]: doc for doc in index["documents"]}
    batch: list[Any] = []
    for section, vector in zip(index["sections"], vectors, strict=True):
        doc = docs_by_id[section["doc_id"]]
        batch.append(
            qdrant_models.PointStruct(
                id=qdrant_point_id(section["section_id"]),
                vector=vector,
                payload=qdrant_point_payload(doc, section),
            )
        )
        if len(batch) >= 128:
            client.upsert(collection_name=VECTOR_COLLECTION_NAME, points=batch, wait=True)
            batch = []
    if batch:
        client.upsert(collection_name=VECTOR_COLLECTION_NAME, points=batch, wait=True)
    backend = "qdrant-remote" if os.environ.get(QDRANT_URL_ENV) else "qdrant-local"
    details = {
        "backend": backend,
        "collection": VECTOR_COLLECTION_NAME,
        "size": len(vectors[0]),
        "points": len(vectors),
    }
    if backend == "qdrant-local":
        details["path"] = str(VECTOR_DB_DIR)
    else:
        details["url"] = os.environ.get(QDRANT_URL_ENV)
    return details


def semantic_section_hits(query_vector: list[float], limit: int = 20) -> dict[str, float]:
    try:
        client = get_qdrant_client()
        response = client.query_points(
            collection_name=VECTOR_COLLECTION_NAME,
            query=query_vector,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
    except Exception:
        return {}
    points = getattr(response, "points", response)
    scores: dict[str, float] = {}
    for point in points:
        payload = getattr(point, "payload", None) or {}
        point_id = str(payload.get("section_id", ""))
        if point_id:
            scores[point_id] = float(getattr(point, "score", 0.0) or 0.0)
    return scores


def generate_manifest() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    docs: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    quality_by_doc = load_quality_by_doc()
    for path in iter_markdown_paths():
        text = path.read_text(encoding="utf-8", errors="ignore")
        frontmatter, body = split_frontmatter(text)
        headings = parse_headings(body)
        title = frontmatter.get("title") or frontmatter.get("name") or (headings[0]["title"] if headings else path.stem)
        title = clean_display_title(str(title))
        family = detect_family(path)
        summary = first_paragraph(body)
        kind = infer_kind(path, title)
        topics = infer_topics(path, title, summary, headings)
        source = frontmatter.get("source") or FAMILY_META[family]["source"]
        platforms = infer_platforms(family, body)
        doc_id = slugify(path.stem)
        doc = {
            "id": doc_id,
            "path": str(path.relative_to(ROOT)),
            "title": title,
            "family": family,
            "family_label": FAMILY_META[family]["label"],
            "kind": kind,
            "topics": topics,
            "platforms": platforms,
            "source": source,
            "summary": summary,
            "priority": FAMILY_META[family]["priority"],
            "root": "learned" if path.is_relative_to(LEARNED_DIR) else "vault",
            "sha256": file_sha256(path),
            "heading_count": len(headings),
            "headings": [{"level": h["level"], "title": h["title"], "line": h["line"]} for h in headings],
            "line_count": len(markdown_lines(text)),
            "code_block_count": count_code_blocks(text),
        }
        doc["search_text"] = build_search_text(doc)
        doc["heuristic_quality"] = heuristic_quality(doc)
        doc["keep"] = infer_keep_label(doc, quality_by_doc)
        if doc_id in quality_by_doc:
            doc["quality"] = quality_by_doc[doc_id]
        docs.append(doc)
        doc_sections = build_sections(doc, body)
        for section in doc_sections:
            section["search_text"] = build_search_text(doc, section)
            section["search_tokens"] = tokenize(section["search_text"])
            sections.append(section)
    docs.sort(key=lambda item: (item["family"], item["path"]))
    sections.sort(key=lambda item: (item["doc_id"], item["line_start"], item["section_id"]))
    return docs, sections


def build_bm25_stats(sections: list[dict[str, Any]]) -> dict[str, Any]:
    doc_freq: Counter[str] = Counter()
    token_freqs: dict[str, dict[str, int]] = {}
    lengths: dict[str, int] = {}
    for section in sections:
        freq = Counter(section["search_tokens"])
        token_freqs[section["section_id"]] = dict(freq)
        lengths[section["section_id"]] = len(section["search_tokens"])
        for token in freq:
            doc_freq[token] += 1
    corpus_size = max(len(sections), 1)
    avg_len = sum(lengths.values()) / corpus_size
    return {
        "corpus_size": corpus_size,
        "avg_len": avg_len,
        "doc_freq": dict(doc_freq),
        "token_freqs": token_freqs,
        "lengths": lengths,
    }


def bm25_score(query_tokens: list[str], section_id: str, bm25: dict[str, Any], k1: float = 1.5, b: float = 0.75) -> float:
    freq_map = bm25["token_freqs"].get(section_id, {})
    doc_len = bm25["lengths"].get(section_id, 0) or 1
    avg_len = bm25["avg_len"] or 1
    corpus_size = bm25["corpus_size"] or 1
    score = 0.0
    for token in query_tokens:
        tf = freq_map.get(token)
        if not tf:
            continue
        df = bm25["doc_freq"].get(token, 0) or 0
        idf = math.log(1 + ((corpus_size - df + 0.5) / (df + 0.5)))
        denom = tf + k1 * (1 - b + b * (doc_len / avg_len))
        score += idf * ((tf * (k1 + 1)) / denom)
    return score


def default_gateway_candidates() -> list[str]:
    candidates: list[str] = []
    try:
        output = subprocess.check_output(["ip", "route"], text=True, stderr=subprocess.DEVNULL)
        for line in output.splitlines():
            if line.startswith("default via "):
                parts = line.split()
                if len(parts) >= 3:
                    candidates.append(parts[2])
    except Exception:
        pass
    try:
        resolv = Path("/etc/resolv.conf")
        if resolv.exists():
            for line in resolv.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("nameserver "):
                    candidates.append(line.split()[1])
    except Exception:
        pass
    candidates.extend(["127.0.0.1", "localhost", "host.docker.internal", "172.23.112.1"])
    deduped: list[str] = []
    for candidate in candidates:
        if candidate not in deduped:
            deduped.append(candidate)
    return deduped


@dataclass
class OllamaConnection:
    base_url: str
    models: list[str]


class OllamaClient:
    def __init__(self, connection: OllamaConnection):
        self.connection = connection
        self.base_url = connection.base_url.rstrip("/")

    @staticmethod
    def discover() -> "OllamaClient":
        env_url = os.environ.get("OLLAMA_BASE_URL")
        hosts = []
        if env_url:
            hosts.append(env_url.rstrip("/"))
        for host in default_gateway_candidates():
            if host.startswith("http://") or host.startswith("https://"):
                hosts.append(host.rstrip("/"))
            else:
                hosts.append(f"http://{host}:11434")
        tried = []
        for base_url in hosts:
            if base_url in tried:
                continue
            tried.append(base_url)
            try:
                req = urllib.request.Request(base_url + "/api/tags")
                with urllib.request.urlopen(req, timeout=4) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                models = [item.get("name", "") for item in payload.get("models", []) if item.get("name")]
                return OllamaClient(OllamaConnection(base_url=base_url, models=models))
            except Exception:
                continue
        raise RuntimeError(
            "Could not find an Ollama instance. Set OLLAMA_BASE_URL or expose Ollama to WSL."
        )

    def post_json(self, path: str, payload: dict[str, Any], timeout: int = 120) -> Any:
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def embed(self, model: str, inputs: list[str], batch_size: int = 8) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(inputs), batch_size):
            chunk = inputs[start : start + batch_size]
            payload = {"model": model, "input": chunk}
            data = self.post_json("/api/embed", payload, timeout=240)
            vectors.extend(data.get("embeddings", []))
        return vectors

    def chat_json(self, models: list[str], system: str, user: str, timeout: int = 240) -> tuple[Any, str]:
        last_error: Exception | None = None
        for model in models:
            try:
                payload = {
                    "model": model,
                    "stream": False,
                    "options": {"temperature": 0},
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                }
                data = self.post_json("/api/chat", payload, timeout=timeout)
                content = data.get("message", {}).get("content", "")
                return extract_json_fragment(content), model
            except Exception as exc:
                last_error = exc
                continue
        raise RuntimeError(f"All chat models failed: {last_error}")


def write_manifest(docs: list[dict[str, Any]]) -> None:
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "document_count": len(docs),
        "documents": docs,
    }
    MANIFEST_PATH.write_text(safe_json_dumps(payload) + "\n", encoding="utf-8")


def write_index(index: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(safe_json_dumps(index) + "\n", encoding="utf-8")


def load_index() -> dict[str, Any]:
    if not INDEX_PATH.exists():
        raise RuntimeError("Index missing. Run `python3 skill_vault.py build --profile quality` first.")
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def load_or_build_index(profile: str = "quality") -> dict[str, Any]:
    if INDEX_PATH.exists():
        return load_index()
    build(profile)
    return load_index()


def update_manifest_quality(quality_entries: list[dict[str, Any]]) -> None:
    if not MANIFEST_PATH.exists():
        return
    payload = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {item["doc_id"]: item for item in quality_entries}
    for doc in payload.get("documents", []):
        if doc["id"] in by_id:
            doc["quality"] = by_id[doc["id"]]
    MANIFEST_PATH.write_text(safe_json_dumps(payload) + "\n", encoding="utf-8")


def build(profile_name: str) -> dict[str, Any]:
    profile = PROFILE_PRESETS[profile_name]
    client = OllamaClient.discover()
    docs, sections = generate_manifest()
    write_manifest(docs)

    section_inputs = [section["search_text"] for section in sections]
    vectors = client.embed(
        model=profile["embedding_model"],
        inputs=section_inputs,
        batch_size=profile["embed_batch_size"],
    )
    for section, vector in zip(sections, vectors, strict=True):
        section["embedding"] = vector
        section.pop("search_tokens", None)

    bm25 = build_bm25_stats(
        [
            {
                **section,
                "search_tokens": tokenize(section["search_text"]),
            }
            for section in sections
        ]
    )

    index = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "profile": profile_name,
        "ollama_base_url": client.base_url,
        "embedding_model": profile["embedding_model"],
        "judge_models": profile["judge_models"],
        "document_count": len(docs),
        "section_count": len(sections),
        "documents": docs,
        "sections": sections,
        "bm25": bm25,
    }
    index["vector_store"] = rebuild_qdrant_collection(index, vectors)
    write_index(index)
    return {
        "ollama_base_url": client.base_url,
        "embedding_model": profile["embedding_model"],
        "document_count": len(docs),
        "section_count": len(sections),
        "manifest_path": str(MANIFEST_PATH),
        "index_path": str(INDEX_PATH),
        "vector_store": index["vector_store"],
    }


def reindex(profile_name: str = "quality", assess_after: bool = False, assess_limit: int | None = None) -> dict[str, Any]:
    result = {"build": build(profile_name)}
    if assess_after:
        index = load_index()
        result["assessment"] = assess_documents(index, limit=assess_limit)
    return result


def expand_query_tokens(query: str) -> list[str]:
    tokens = tokenize(query)
    expanded = list(tokens)
    for token in tokens:
        expanded.extend(QUERY_ALIASES.get(token, []))
    deduped: list[str] = []
    for token in expanded:
        if token not in deduped:
            deduped.append(token)
    return deduped


def initial_candidates(index: dict[str, Any], query: str, top_n: int) -> list[dict[str, Any]]:
    client = OllamaClient.discover()
    query_tokens = expand_query_tokens(query)
    query_vector = client.embed(index["embedding_model"], [query], batch_size=1)[0]
    audit_query = looks_like_audit_query(query)
    visual_query = looks_like_visual_design_query(query)

    lexical_scores = {}
    semantic_scores = {}
    phrase_scores = {}
    qdrant_scores = semantic_section_hits(query_vector, limit=max(top_n * 4, 40))
    sections = index["sections"]
    docs_by_id = {doc["id"]: doc for doc in index["documents"]}
    lowered_query = query.lower()
    for section in sections:
        section_id = section["section_id"]
        doc = docs_by_id[section["doc_id"]]
        lexical_scores[section_id] = bm25_score(query_tokens, section_id, index["bm25"])
        semantic_scores[section_id] = qdrant_scores.get(section_id, cos_sim(query_vector, section["embedding"]))
        phrase = 0.0
        title_blob = " ".join([section["title"], " ".join(section["heading_path"])]).lower()
        if lowered_query in title_blob:
            phrase += 0.3
        if any(token in title_blob for token in query_tokens):
            phrase += 0.05
        if is_best_practice_heading(section["heading"]):
            phrase += 0.08
        if is_support_heading(section["heading"]):
            phrase -= 0.02
        if is_meta_heading(section["heading"]):
            phrase -= 0.2
        if section["path"].startswith("vercel-") and any(
            keyword in section["heading"].lower()
            for keyword in ["accessibility", "focus", "animation", "anti-patterns", "forms"]
        ):
            phrase += 0.12
        if doc["family"] == "vercel":
            if audit_query:
                phrase += 0.18
            elif visual_query:
                phrase -= 0.2
            else:
                phrase -= 0.08
        elif doc["family"] in {"apple-hig", "expo"} and visual_query:
            phrase += 0.08
        if not section.get("excerpt"):
            phrase -= 0.06
        phrase_scores[section_id] = phrase

    lexical_ranking = [item for item, _ in sorted(lexical_scores.items(), key=lambda pair: pair[1], reverse=True)]
    semantic_ranking = [item for item, _ in sorted(semantic_scores.items(), key=lambda pair: pair[1], reverse=True)]
    fused = reciprocal_rank_fusion([lexical_ranking, semantic_ranking])
    ranked_sections = []
    for section in sections:
        doc = docs_by_id[section["doc_id"]]
        score = fused.get(section["section_id"], 0.0)
        score += phrase_scores.get(section["section_id"], 0.0)
        score += doc["priority"] * 0.02
        ranked_sections.append(
            {
                "section_id": section["section_id"],
                "doc_id": section["doc_id"],
                "path": section["path"],
                "title": section["title"],
                "heading": section["heading"],
                "heading_path": section["heading_path"],
                "excerpt": section["excerpt"],
                "family": doc["family"],
                "kind": doc["kind"],
                "topics": doc["topics"],
                "lexical_score": lexical_scores[section["section_id"]],
                "semantic_score": semantic_scores[section["section_id"]],
                "initial_score": score,
            }
        )

    ranked_sections.sort(key=lambda item: item["initial_score"], reverse=True)
    diversified: list[dict[str, Any]] = []
    per_doc = Counter()
    for item in ranked_sections:
        if per_doc[item["doc_id"]] >= 2:
            continue
        diversified.append(item)
        per_doc[item["doc_id"]] += 1
        if len(diversified) >= top_n:
            break
    return diversified


def rerank_candidates(index: dict[str, Any], query: str, candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    profile = PROFILE_PRESETS[index["profile"]]
    client = OllamaClient.discover()
    prompt_payload = {
        "query": query,
        "instructions": [
            "Be strict and prioritize relevance to the query.",
            "Reward concrete design/frontend guidance over generic boilerplate.",
            "Prefer exact component or foundation matches when present.",
            "Return at most the best 5 results.",
        ],
        "candidates": [
            {
                "id": candidate["section_id"],
                "path": candidate["path"],
                "title": candidate["title"],
                "section": " > ".join(candidate["heading_path"]),
                "family": candidate["family"],
                "kind": candidate["kind"],
                "topics": candidate["topics"],
                "excerpt": short_text(candidate["excerpt"], 220),
            }
            for candidate in candidates
        ],
        "response_format": {
            "results": [
                {"id": "candidate id", "score": 0.0, "reason": "why this is useful"}
            ]
        },
    }
    system = (
        "You rerank frontend/design knowledge snippets. Return JSON only. "
        "Do not use markdown. Pick the best candidates for answering the query."
    )
    user = safe_json_dumps(prompt_payload)
    data, model = client.chat_json(profile["judge_models"], system, user, timeout=300)
    chosen = {item["id"]: item for item in data.get("results", []) if isinstance(item, dict) and item.get("id")}
    reranked = []
    for candidate in candidates:
        result = chosen.get(candidate["section_id"])
        if not result:
            continue
        merged = dict(candidate)
        merged["rerank_score"] = result.get("score", 0)
        merged["reason"] = result.get("reason", "")
        reranked.append(merged)
    reranked.sort(key=lambda item: (item.get("rerank_score", 0), item["initial_score"]), reverse=True)
    if not reranked:
        reranked = candidates[: profile["result_count"]]
    deduped: list[dict[str, Any]] = []
    seen_docs: set[str] = set()
    for item in reranked:
        if item["doc_id"] in seen_docs:
            continue
        seen_docs.add(item["doc_id"])
        deduped.append(item)
        if len(deduped) >= profile["result_count"]:
            break
    return deduped[: profile["result_count"]], model


def search(index: dict[str, Any], query: str, top: int | None = None, rerank: bool = True) -> dict[str, Any]:
    top = top or PROFILE_PRESETS[index["profile"]]["result_count"]
    candidates = initial_candidates(index, query, top_n=PROFILE_PRESETS[index["profile"]]["candidate_count"])
    if rerank:
        results, model = rerank_candidates(index, query, candidates)
    else:
        results, model = candidates[:top], "none"
    if len(results) > top:
        results = results[:top]
    return {
        "query": query,
        "profile": index["profile"],
        "reranker_model": model,
        "results": results,
    }


def search_compact(index: dict[str, Any], query: str, top: int | None = None, rerank: bool = True) -> dict[str, Any]:
    full = search(index, query, top=top, rerank=rerank)
    compact_results = []
    for item in full.get("results", []):
        section = " > ".join(item.get("heading_path", []))
        summary = short_text(item.get("excerpt", ""), 120)
        why = short_text(item.get("reason", ""), 90)
        compact_results.append(
            {
                "target": item["section_id"],
                "doc_id": item["doc_id"],
                "title": item["title"],
                "path": item["path"],
                "section": section,
                "summary": summary,
                "why": why,
            }
        )
    return {
        "query": full["query"],
        "profile": full["profile"],
        "reranker_model": full["reranker_model"],
        "results": compact_results,
        "usage_hint": "Pick one target, then call fetch.",
    }


def list_documents(
    index: dict[str, Any],
    family: str | None = None,
    topic: str | None = None,
    kind: str | None = None,
    keep: str | None = None,
    platform: str | None = None,
    root: str | None = None,
    min_quality: int | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    docs = index["documents"]
    quality_by_doc = load_quality_by_doc()
    results = []
    for doc in docs:
        if family and doc["family"] != family:
            continue
        if kind and doc["kind"] != kind:
            continue
        if keep and infer_keep_label(doc, quality_by_doc) != keep:
            continue
        if root and doc.get("root") != root:
            continue
        if topic and topic not in doc.get("topics", []):
            continue
        if platform and platform not in doc.get("platforms", []):
            continue
        quality = doc.get("quality") or quality_by_doc.get(doc["id"], {})
        overall = quality.get("overall", doc.get("heuristic_quality", {}).get("overall", 0))
        if min_quality is not None and overall < min_quality:
            continue
        results.append(
            {
                "id": doc["id"],
                "path": doc["path"],
                "title": doc["title"],
                "family": doc["family"],
                "kind": doc["kind"],
                "topics": doc["topics"],
                "platforms": doc["platforms"],
                "root": doc.get("root", "vault"),
                "keep": infer_keep_label(doc, quality_by_doc),
                "quality_overall": overall,
                "summary": doc.get("summary", ""),
            }
        )
    results.sort(key=lambda item: (item["quality_overall"], item["family"], item["title"]), reverse=True)
    return {
        "count": len(results),
        "filters": {
            "family": family,
            "topic": topic,
            "kind": kind,
            "keep": keep,
            "platform": platform,
            "root": root,
            "min_quality": min_quality,
        },
        "results": results[:limit],
    }


def learn_document(
    title: str,
    summary: str,
    content: str,
    topics: list[str] | None = None,
    family: str = "learned",
    source: str = "local-memory",
    kind: str = "guide",
    platforms: list[str] | None = None,
    tags: list[str] | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    LEARNED_DIR.mkdir(parents=True, exist_ok=True)
    topics = [slugify(item).replace("-", "_") for item in (topics or []) if item]
    tags = [slugify(item).replace("-", "_") for item in (tags or []) if item]
    platforms = [slugify(item) for item in (platforms or []) if item]
    slug = slugify(filename or title)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = LEARNED_DIR / f"{slug}-{timestamp}.md"
    frontmatter_lines = [
        "---",
        f'title: "{title.replace("\"", "\\\"")}"',
        f'source: "{source.replace("\"", "\\\"")}"',
        f'family: "{family}"',
        f'kind: "{kind}"',
    ]
    if topics:
        frontmatter_lines.append("topics:")
        frontmatter_lines.extend(f"- {item}" for item in topics)
    if platforms:
        frontmatter_lines.append("platforms:")
        frontmatter_lines.extend(f"- {item}" for item in platforms)
    if tags:
        frontmatter_lines.append("tags:")
        frontmatter_lines.extend(f"- {item}" for item in tags)
    frontmatter_lines.extend(["---", "", f"# {title}", "", summary.strip(), "", content.rstrip(), ""])
    path.write_text("\n".join(frontmatter_lines), encoding="utf-8")
    return {
        "status": "created",
        "path": str(path.relative_to(ROOT)),
        "title": title,
        "topics": topics,
        "platforms": platforms,
        "tags": tags,
    }


def fetch(index: dict[str, Any], target_id: str) -> dict[str, Any]:
    for section in index["sections"]:
        if section["section_id"] == target_id:
            doc = next(doc for doc in index["documents"] if doc["id"] == section["doc_id"])
            return {
                "type": "section",
                "doc": {"id": doc["id"], "path": doc["path"], "title": doc["title"]},
                "section": {
                    "section_id": section["section_id"],
                    "heading_path": section["heading_path"],
                    "line_start": section["line_start"],
                    "line_end": section["line_end"],
                    "text": section["text"],
                },
            }
    for doc in index["documents"]:
        if doc["id"] == target_id or doc["path"] == target_id:
            path = ROOT / doc["path"]
            return {
                "type": "document",
                "doc": doc,
                "text": path.read_text(encoding="utf-8", errors="ignore"),
            }
    raise RuntimeError(f"No document or section found for `{target_id}`")


def assess_documents(index: dict[str, Any], limit: int | None = None) -> dict[str, Any]:
    profile = PROFILE_PRESETS[index["profile"]]
    client = OllamaClient.discover()
    docs = index["documents"][:limit] if limit else index["documents"]
    assessments: list[dict[str, Any]] = []
    chosen_model = ""
    used_models: Counter[str] = Counter()
    for doc in docs:
        path = ROOT / doc["path"]
        raw_text = path.read_text(encoding="utf-8", errors="ignore")
        body = split_frontmatter(raw_text)[1]
        excerpt = short_text(body, 1800)
        prompt = {
            "task": "Score the usefulness of this markdown doc inside a frontend/design skill vault.",
            "rubric": {
                "signal_to_noise": "How little generic fluff the doc contains.",
                "specificity": "How concrete and non-generic the guidance is.",
                "actionability": "How easy it is to directly apply the advice.",
                "design_judgment": "How strong the design sense is.",
                "implementation_utility": "How useful it is when building UI/frontend work.",
                "overall": "Overall keep value in this vault.",
            },
            "labels": ["core", "supporting", "optional", "skip"],
            "important": [
                "Replace every placeholder value.",
                "Scores must be realistic integers from 0 to 100.",
                "Do not return zeros for everything.",
                "The note must be a concrete sentence, not a placeholder.",
            ],
            "document": {
                "id": doc["id"],
                "path": doc["path"],
                "title": doc["title"],
                "family": doc["family"],
                "kind": doc["kind"],
                "topics": doc["topics"],
                "line_count": doc["line_count"],
                "code_block_count": doc["code_block_count"],
                "headings": [item["title"] for item in doc["headings"][:16]],
                "summary": doc["summary"],
                "excerpt": excerpt,
                "heuristic_quality": doc["heuristic_quality"],
            },
            "response_format": {
                "signal_to_noise": 0,
                "specificity": 0,
                "actionability": 0,
                "design_judgment": 0,
                "implementation_utility": 0,
                "overall": 0,
                "keep": "core",
                "note": "one sentence",
            },
        }
        system = (
            "You are a strict frontend/design documentation evaluator. Return JSON only. "
            "Reward specificity, platform correctness, and concrete implementation detail. "
            "Penalize boilerplate, generic advice, and low-signal filler. "
            "Never echo placeholder values from the schema."
        )
        result = None
        model = ""
        assessment_models = profile.get("assessment_models") or profile["judge_models"]
        for candidate_model in assessment_models:
            try:
                response, used_model = client.chat_json([candidate_model], system, safe_json_dumps(prompt), timeout=300)
                if is_valid_quality_result(response):
                    result = response
                    model = used_model
                    break
            except Exception:
                continue
        if result is None:
            heuristic_keep = keep_label_from_score(doc["heuristic_quality"]["overall"])
            result = {
                "signal_to_noise": doc["heuristic_quality"]["signal_to_noise"],
                "specificity": doc["heuristic_quality"]["specificity"],
                "actionability": doc["heuristic_quality"]["actionability"],
                "design_judgment": doc["heuristic_quality"]["design_judgment"],
                "implementation_utility": doc["heuristic_quality"]["implementation_utility"],
                "overall": doc["heuristic_quality"]["overall"],
                "keep": heuristic_keep,
                "note": "Fallback to heuristic scoring because model output was invalid.",
            }
            model = "heuristic-fallback"
        chosen_model = chosen_model or model
        used_models[model] += 1
        heuristic = doc["heuristic_quality"]
        llm_scores = {
            key: int(result.get(key, heuristic[key]))
            for key in [
                "signal_to_noise",
                "specificity",
                "actionability",
                "design_judgment",
                "implementation_utility",
                "overall",
            ]
        }
        blended_axes = {}
        for key in [
            "signal_to_noise",
            "specificity",
            "actionability",
            "design_judgment",
            "implementation_utility",
        ]:
            blended_axes[key] = round((heuristic[key] * 0.35) + (llm_scores[key] * 0.65))
        blended_overall = 0.0
        for key, weight in QUALITY_WEIGHTS.items():
            blended_overall += blended_axes[key] * weight
        blended_overall = round((blended_overall * 0.7) + (llm_scores["overall"] * 0.3))
        entry = {
            "doc_id": doc["id"],
            "path": doc["path"],
            "title": doc["title"],
            "family": doc["family"],
            "keep": result.get("keep", "optional"),
            "note": result.get("note", ""),
            "judge_model": model,
            **blended_axes,
            "overall": blended_overall,
            "heuristic_overall": heuristic["overall"],
            "llm_overall": llm_scores["overall"],
        }
        assessments.append(entry)
    assessments.sort(key=lambda item: item["overall"], reverse=True)
    family_stats: dict[str, dict[str, Any]] = {}
    for item in assessments:
        stats = family_stats.setdefault(item["family"], {"count": 0, "total": 0, "keeps": Counter()})
        stats["count"] += 1
        stats["total"] += item["overall"]
        stats["keeps"][item["keep"]] += 1
    family_report = []
    for family, stats in sorted(family_stats.items()):
        family_report.append(
            {
                "family": family,
                "count": stats["count"],
                "avg_overall": round(stats["total"] / max(stats["count"], 1), 1),
                "keeps": dict(stats["keeps"]),
            }
        )
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "profile": index["profile"],
        "judge_model": chosen_model if len(used_models) <= 1 else "mixed",
        "assessment_strategy": "deepseek-first-fallbacks",
        "assessment_models": profile.get("assessment_models") or profile["judge_models"],
        "judge_models_used": dict(used_models),
        "count": len(assessments),
        "top_documents": assessments[:10],
        "family_summary": family_report,
        "documents": assessments,
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    QUALITY_REPORT_PATH.write_text(safe_json_dumps(payload) + "\n", encoding="utf-8")
    update_manifest_quality(assessments)
    return payload


def verify(index: dict[str, Any]) -> dict[str, Any]:
    checks = [
        {
            "query": "typography hierarchy readable labels dynamic type",
            "expect_any": ["apple-hig-typography.md", "apple-hig-labels.md"],
        },
        {
            "query": "sf symbols icon weights bounce animation native iconography",
            "expect_any": ["apple-hig-sf-symbols.md", "expo-icons-sf-symbols.md"],
        },
        {
            "query": "native tabs search role liquid glass tab bar",
            "expect_any": ["expo-native-tabs.md", "apple-hig-tab-bars.md"],
        },
        {
            "query": "icon-only buttons aria-label focus-visible transition all",
            "expect_any": ["vercel-web-interface-rules.md", "vercel-web-design-guidelines.md"],
        },
    ]
    results = []
    passes = 0
    for item in checks:
        response = search(index, item["query"], top=5, rerank=True)
        paths = [result["path"] for result in response["results"]]
        passed = any(path in item["expect_any"] for path in paths[:3])
        if passed:
            passes += 1
        results.append(
            {
                "query": item["query"],
                "passed": passed,
                "expected_any": item["expect_any"],
                "top_paths": paths[:5],
            }
        )
    return {"passed": passes, "total": len(checks), "checks": results}


def doctor() -> dict[str, Any]:
    client = OllamaClient.discover()
    return {
        "ollama_base_url": client.base_url,
        "models": client.connection.models,
        "manifest_exists": MANIFEST_PATH.exists(),
        "index_exists": INDEX_PATH.exists(),
        "quality_report_exists": QUALITY_REPORT_PATH.exists(),
    }


def print_json(data: Any) -> None:
    print(safe_json_dumps(data))


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build and query a small design/frontend skill vault.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    build_parser = subparsers.add_parser("build", help="Generate manifest and search index.")
    build_parser.add_argument("--profile", choices=sorted(PROFILE_PRESETS), default="quality")

    search_parser = subparsers.add_parser("search", help="Search the indexed vault.")
    search_parser.add_argument("query")
    search_parser.add_argument("--top", type=int, default=5)
    search_parser.add_argument("--no-rerank", action="store_true")

    fetch_parser = subparsers.add_parser("fetch", help="Fetch a document or section.")
    fetch_parser.add_argument("target")

    assess_parser = subparsers.add_parser("assess", help="Assess document quality.")
    assess_parser.add_argument("--limit", type=int)

    subparsers.add_parser("doctor", help="Check Ollama access and cache state.")
    subparsers.add_parser("verify", help="Run a small retrieval verification suite.")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.command == "build":
        print_json(build(args.profile))
        return 0
    if args.command == "doctor":
        print_json(doctor())
        return 0

    index = load_index()
    if args.command == "search":
        print_json(search(index, args.query, top=args.top, rerank=not args.no_rerank))
        return 0
    if args.command == "fetch":
        print_json(fetch(index, args.target))
        return 0
    if args.command == "assess":
        print_json(assess_documents(index, limit=args.limit))
        return 0
    if args.command == "verify":
        print_json(verify(index))
        return 0
    raise RuntimeError(f"Unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
