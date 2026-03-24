#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ResourceLink, TextContent
import skill_vault


SERVER_INSTRUCTIONS = (
    "Use this server to search, fetch, assess, and extend a curated frontend/design skill vault. "
    "Prefer `skillvault_search_only` first, then `skillvault_fetch` for full text. "
    "Use `skillvault_search` only when you need richer scoring detail. "
    "Use `learn` to store new local knowledge in the isolated learned layer."
)


mcp = FastMCP(
    name="Skill Vault",
    instructions=SERVER_INSTRUCTIONS,
    website_url="https://opencode.ai/docs/mcp-servers",
    dependencies=["mcp", "qdrant-client", "pydantic"],
    json_response=True,
    stateless_http=True,
)


def get_index(profile: str = "quality") -> dict[str, Any]:
    return skill_vault.load_or_build_index(profile)


def json_tool_result(data: dict[str, Any], resource_links: list[ResourceLink] | None = None) -> CallToolResult:
    content = [TextContent(type="text", text=json.dumps(data, indent=2, ensure_ascii=False))]
    if resource_links:
        content.extend(resource_links)
    return CallToolResult(content=content, structuredContent=data)


@mcp.tool(name="skillvault_search", title="Search Skill Vault")
def tool_search(
    query: str,
    top: int = 5,
    rerank: bool = True,
) -> CallToolResult:
    """Search the vector-backed frontend/design skill vault and return concise ranked matches."""
    index = get_index()
    data = skill_vault.search(index, query, top=top, rerank=rerank)
    links = [
        ResourceLink(
            type="resource_link",
            uri=f"skillvault://doc/{item['doc_id']}",
            name=item["title"],
            description=item["path"],
            mimeType="text/markdown",
        )
        for item in data.get("results", [])[:3]
    ]
    return json_tool_result(data, resource_links=links)


@mcp.tool(name="skillvault_search_only", title="Search Skill Vault Summaries")
def tool_search_only(
    query: str,
    top: int = 5,
    rerank: bool = True,
) -> CallToolResult:
    """Search the vault and return only compact top-k summaries; pick one target, then fetch it."""
    index = get_index()
    data = skill_vault.search_compact(index, query, top=top, rerank=rerank)
    data["usage_hint"] = "Pick one target, then call fetch."
    return json_tool_result(data)


@mcp.tool(name="skillvault_fetch", title="Fetch Skill or Section")
def tool_fetch(target: str) -> CallToolResult:
    """Fetch the full text of a document or a specific section returned by search/list."""
    index = get_index()
    data = skill_vault.fetch(index, target)
    links = []
    doc = data.get("doc")
    if isinstance(doc, dict) and doc.get("id"):
        links.append(
            ResourceLink(
                type="resource_link",
                uri=f"skillvault://doc/{doc['id']}",
                name=doc.get("title", doc["id"]),
                description=doc.get("path", ""),
                mimeType="text/markdown",
            )
        )
    return json_tool_result(data, resource_links=links)


@mcp.tool(name="skillvault_list", title="List Skill Vault Documents")
def tool_list(
    family: str | None = None,
    topic: str | None = None,
    kind: str | None = None,
    keep: str | None = None,
    platform: str | None = None,
    root: str | None = None,
    min_quality: int | None = None,
    limit: int = 20,
) -> CallToolResult:
    """Browse the vault by family, topic, quality, or source root without a semantic query."""
    index = get_index()
    data = skill_vault.list_documents(
        index=index,
        family=family,
        topic=topic,
        kind=kind,
        keep=keep,
        platform=platform,
        root=root,
        min_quality=min_quality,
        limit=limit,
    )
    links = [
        ResourceLink(
            type="resource_link",
            uri=f"skillvault://doc/{item['id']}",
            name=item["title"],
            description=item["path"],
            mimeType="text/markdown",
        )
        for item in data.get("results", [])[:5]
    ]
    return json_tool_result(data, resource_links=links)


@mcp.tool(name="skillvault_learn", title="Learn New Skill")
def tool_learn(
    title: str,
    summary: str,
    content: str,
    topics: list[str] | None = None,
    platforms: list[str] | None = None,
    tags: list[str] | None = None,
    source: str = "local-memory",
    kind: str = "guide",
    filename: str | None = None,
    reindex: bool = True,
) -> CallToolResult:
    """Store a new markdown skill in the isolated learned layer and optionally reindex the vault."""
    created = skill_vault.learn_document(
        title=title,
        summary=summary,
        content=content,
        topics=topics,
        platforms=platforms,
        tags=tags,
        source=source,
        kind=kind,
        filename=filename,
    )
    result: dict[str, Any] = {"learned": created}
    if reindex:
        result["reindex"] = skill_vault.reindex(profile_name="quality", assess_after=False)
    return json_tool_result(result)


@mcp.tool(name="skillvault_assess", title="Assess Vault Quality")
def tool_assess(limit: int | None = None) -> CallToolResult:
    """Run the quality-assessment pipeline against the current vault and learned layer."""
    index = get_index()
    data = skill_vault.assess_documents(index, limit=limit)
    links = [
        ResourceLink(
            type="resource_link",
            uri="skillvault://quality-report",
            name="Skill Vault Quality Report",
            description="Latest vault quality assessment",
            mimeType="application/json",
        )
    ]
    return json_tool_result(data, resource_links=links)


@mcp.tool(name="skillvault_reindex", title="Reindex Skill Vault")
def tool_reindex(
    profile: Literal["quality", "fast"] = "quality",
    assess_after: bool = False,
    assess_limit: int | None = None,
) -> CallToolResult:
    """Rebuild the manifest, vector index, and optional assessment data after content changes."""
    data = skill_vault.reindex(
        profile_name=profile,
        assess_after=assess_after,
        assess_limit=assess_limit,
    )
    links = [
        ResourceLink(
            type="resource_link",
            uri="skillvault://manifest",
            name="Skill Vault Manifest",
            description="Current manifest of all skill documents",
            mimeType="application/json",
        )
    ]
    return json_tool_result(data, resource_links=links)


@mcp.resource("skillvault://manifest", name="Skill Vault Manifest", mime_type="application/json")
def resource_manifest() -> str:
    """Read the current manifest for the curated and learned vault documents."""
    if not skill_vault.MANIFEST_PATH.exists():
        skill_vault.build("quality")
    return skill_vault.MANIFEST_PATH.read_text(encoding="utf-8")


@mcp.resource("skillvault://quality-report", name="Skill Vault Quality Report", mime_type="application/json")
def resource_quality_report() -> str:
    """Read the latest vault quality report."""
    if not skill_vault.QUALITY_REPORT_PATH.exists():
        index = get_index()
        skill_vault.assess_documents(index)
    return skill_vault.QUALITY_REPORT_PATH.read_text(encoding="utf-8")


@mcp.prompt(
    name="skillvault_meta_skill",
    title="Skill Vault Meta Skill",
    description="Tell the client model to use search-only, choose the best candidate, then fetch full content.",
)
def prompt_meta_skill(task: str) -> list[dict[str, Any]]:
    return [
        {
            "role": "user",
            "content": (
                "Use the Skill Vault as a choose-then-fetch system. "
                "First call `skillvault_search_only` with the task. "
                "Review the returned top-k summaries and pick the single best `target`. "
                "Then call `skillvault_fetch` for that `target`. "
                "Only fetch multiple full docs if the first one is clearly insufficient. "
                f"\n\nTask: {task}"
            ),
        }
    ]


@mcp.resource("skillvault://doc/{doc_id}", name="Skill Vault Document", mime_type="text/markdown")
def resource_document(doc_id: str) -> str:
    """Read a vault document by id through the MCP resources interface."""
    index = get_index()
    data = skill_vault.fetch(index, doc_id)
    if data.get("type") == "document":
        return data["text"]
    section = data.get("section", {})
    heading_path = " > ".join(section.get("heading_path", []))
    body = section.get("text", "")
    return f"# {heading_path}\n\n{body}".strip() + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Skill Vault MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport to use",
    )
    parser.add_argument("--host", default="0.0.0.0", help="HTTP host for streamable-http transport")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port for streamable-http transport")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if args.transport == "streamable-http":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.settings.streamable_http_path = "/mcp"
        mcp.run(transport="streamable-http")
        return 0
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
