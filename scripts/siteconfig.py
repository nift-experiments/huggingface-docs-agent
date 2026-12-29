from __future__ import annotations
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream"
GENERATED = ROOT / "generated"
CONTENT = ROOT / "content"
PUBLIC = ROOT / "public"
BASELINE = ROOT / "baseline"

VARIANT = os.environ.get("HF_VARIANT") or "agent"   # faithful | agent
PROJECT = "huggingface-docs" if VARIANT == "faithful" else "huggingface-docs-agent"
SITE_TITLE = "Hugging Face documentation"
SITE_SUBTITLE = "Nift migration experiment"
BASE = os.environ.get("HF_SITE_BASE", "")
SITE_ORIGIN = os.environ.get("HF_SITE_ORIGIN", "https://nift-experiments.github.io")
NIFT_VERSION = "4.24.0"
DOC_BUILDER_COMMIT = "6ab3f886aa385096cd89cb3a98c9ede7517c5c25"

SRC_ROOT = Path(os.environ.get("HF_SRC_ROOT", str(ROOT / ".upstream-src")))
ENV_ROOT = Path(os.environ.get("HF_ENV_ROOT", str(ROOT / ".venvs")))

COLLECTIONS = [
    {
        "key": "transformers", "title": "Transformers", "package": "transformers",
        "site_package": "transformers", "repo": "huggingface/transformers",
        "commit": "4c65d3e7283797846c02152f6fcec1d8bc86823c",
        "license": "Apache-2.0", "docs_rel": "docs/source/{lang}",
        "src_repo": "transformers", "src_paths": ["docs", "src", "notebooks", "examples"],
        "env_key": "transformers", "version": "main", "languages": ["en"],
        "is_python": True, "doc_builder_args": [], "version_tag_suffix": "src/",
    },
    {
        "key": "hub", "title": "Hub", "package": "hub-docs",
        "site_package": "hub", "repo": "huggingface/hub-docs",
        "commit": "1744f025bba0fbeb4eaba5670e0e9abc509549de",
        "license": "Apache-2.0", "docs_rel": "docs/hub",
        "src_repo": "hub-docs", "src_paths": ["docs", "scripts"],
        "env_key": "hub", "version": "main", "languages": ["en"],
        "is_python": False, "doc_builder_args": ["--not_python_module"], "version_tag_suffix": "",
    },
    {
        "key": "huggingface_hub", "title": "Hub Python Library", "package": "huggingface_hub",
        "site_package": "huggingface_hub", "repo": "huggingface/huggingface_hub",
        "commit": "21e0940db65eda4594eda18b59b173a8408042be",
        "license": "Apache-2.0", "docs_rel": "docs/source/en",
        "src_repo": "huggingface_hub", "src_paths": ["docs", "src"],
        "env_key": "hfhub", "version": "main", "languages": ["en"],
        "is_python": True, "doc_builder_args": [], "version_tag_suffix": "src/",
    },
    {
        "key": "diffusers", "title": "Diffusers", "package": "diffusers",
        "site_package": "diffusers", "repo": "huggingface/diffusers",
        "commit": "c15a6b0ebf732d8e2aa43784943769f1b8b14670",
        "license": "Apache-2.0", "docs_rel": "docs/source/{lang}",
        "src_repo": "diffusers", "src_paths": ["docs", "src"],
        "env_key": "diffusers", "version": "main", "languages": ["en", "ja", "ko", "pt", "zh"],
        "is_python": True, "doc_builder_args": [], "version_tag_suffix": "src/",
    },
    {
        "key": "datasets", "title": "Datasets", "package": "datasets",
        "site_package": "datasets", "repo": "huggingface/datasets",
        "commit": "adb6f8cb62607f6f13440a474a4b02877f81fc72",
        "license": "Apache-2.0", "docs_rel": "docs/source",
        "src_repo": "datasets", "src_paths": ["docs", "src"],
        "env_key": "datasets", "version": "main", "languages": ["en"],
        "is_python": True, "doc_builder_args": [], "version_tag_suffix": "src/",
    },
]
COLLECTION_BY_KEY = {c["key"]: c for c in COLLECTIONS}

LANG_LABELS = {"en": "English", "ja": "日本語", "ko": "한국어", "pt": "Português", "zh": "中文"}
LANG_CODES = {"en": "en", "ja": "ja", "ko": "ko", "pt": "pt", "zh": "zh"}

UI = {
    "en": {
        "search": "Search", "search_placeholder": "Search documentation…", "search_empty": "No matching pages.",
        "theme": "Theme", "menu": "Menu", "on_this_page": "On this page", "previous": "Previous", "next": "Next",
        "copy": "Copy", "copied": "Copied", "skip": "Skip to content", "source": "Source",
        "disclaimer": "Unofficial Nift migration experiment. Not affiliated with or endorsed by Hugging Face.",
        "api": "API reference", "docs": "Documentation", "language": "Language", "collection": "Collection",
        "all_collections": "All collections", "all_languages": "All languages", "search_filter": "Filter",
    },
    "ja": {
        "search": "検索", "search_placeholder": "ドキュメントを検索…", "search_empty": "該当するページはありません。",
        "theme": "テーマ", "menu": "メニュー", "on_this_page": "このページの内容", "previous": "前へ", "next": "次へ",
        "copy": "コピー", "copied": "コピーしました", "skip": "本文へスキップ", "source": "ソース",
        "disclaimer": "本サイトは Nift 移行の非公式な実験です。Hugging Face とは提携しておらず、承認も受けていません。",
        "api": "API リファレンス", "docs": "ドキュメント", "language": "言語", "collection": "コレクション",
        "all_collections": "すべてのコレクション", "all_languages": "すべての言語", "search_filter": "フィルター",
    },
    "ko": {
        "search": "검색", "search_placeholder": "문서 검색…", "search_empty": "일치하는 페이지가 없습니다.",
        "theme": "테마", "menu": "메뉴", "on_this_page": "이 페이지의 내용", "previous": "이전", "next": "다음",
        "copy": "복사", "copied": "복사됨", "skip": "본문으로 건너뛰기", "source": "소스",
        "disclaimer": "이 사이트는 비공식 Nift 마이그레이션 실험입니다. Hugging Face와 제휴하거나 Hugging Face의 승인을 받지 않았습니다.",
        "api": "API 레퍼런스", "docs": "문서", "language": "언어", "collection": "컬렉션",
        "all_collections": "모든 컬렉션", "all_languages": "모든 언어", "search_filter": "필터",
    },
    "pt": {
        "search": "Pesquisar", "search_placeholder": "Pesquisar documentação…", "search_empty": "Nenhuma página correspondente.",
        "theme": "Tema", "menu": "Menu", "on_this_page": "Nesta página", "previous": "Anterior", "next": "Próximo",
        "copy": "Copiar", "copied": "Copiado", "skip": "Pular para o conteúdo", "source": "Fonte",
        "disclaimer": "Experimento não oficial de migração para Nift. Sem afiliação ou endosso da Hugging Face.",
        "api": "Referência da API", "docs": "Documentação", "language": "Idioma", "collection": "Coleção",
        "all_collections": "Todas as coleções", "all_languages": "Todos os idiomas", "search_filter": "Filtrar",
    },
    "zh": {
        "search": "搜索", "search_placeholder": "搜索文档…", "search_empty": "没有匹配的页面。",
        "theme": "主题", "menu": "菜单", "on_this_page": "本页内容", "previous": "上一页", "next": "下一页",
        "copy": "复制", "copied": "已复制", "skip": "跳到正文", "source": "源代码",
        "disclaimer": "本项目是独立的 Nift 迁移实验，与 Hugging Face 无关，也不受 Hugging Face 认可或背书。",
        "api": "API 参考", "docs": "文档", "language": "语言", "collection": "集合",
        "all_collections": "所有集合", "all_languages": "所有语言", "search_filter": "筛选",
    },
}

PAGE_TEMPLATE = "templates/page.html"
HOME_TEMPLATE = "templates/home.html"


def docs_dir(coll, lang):
    """Repository-local source docs directory for a collection/language."""
    if "{lang}" in coll["docs_rel"]:
        rel = coll["docs_rel"].format(lang=lang)
    else:
        rel = coll["docs_rel"]
    return UPSTREAM / coll["key"] / rel


def src_workspace(coll):
    return SRC_ROOT / coll["src_repo"]


def env_python(coll):
    return ENV_ROOT / coll["env_key"] / "bin" / "python"


def doc_builder_bin(coll):
    return ENV_ROOT / coll["env_key"] / "bin" / "doc-builder"


def route_for_page(coll, lang, rel: str) -> str:
    base = f"/docs/{coll['site_package']}/{coll['version']}/{lang}"
    if rel == "index":
        return base + "/"
    if rel.endswith("/index"):
        return base + "/" + rel[:-len("/index")] + "/"
    return base + "/" + rel


def tracked_name(coll, lang, rel: str) -> str:
    return f"docs/{coll['site_package']}/{coll['version']}/{lang}/{rel}"
