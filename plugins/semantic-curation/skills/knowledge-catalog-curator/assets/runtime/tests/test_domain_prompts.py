import asyncio

import pytest
from mcp.server.fastmcp import FastMCP

from knowledge_catalog.domain_prompts import register_domain_prompts


def test_catalog_prompts_are_discoverable_and_scoped():
    async def check():
        server = FastMCP("catalog")
        register_domain_prompts(server)
        assert {p.name for p in await server.list_prompts()} == {
            "catalog-open", "catalog-project", "catalog-view", "compare_domain_inventories", "improve_domain", "curate_topic_ontology"
        }
        assert "list_domains with {}" in (await server.get_prompt("catalog-open")).messages[0].content.text
        scoped = await server.get_prompt("catalog-project", {"project":"first-project","location":"us-west1"})
        assert '{"project": "first-project", "location": "us-west1"}' in scoped.messages[0].content.text
        with pytest.raises(ValueError, match="valid GCP project"):
            await server.get_prompt("catalog-project", {"project":"some instructions"})
        picker = (await server.get_prompt("catalog-project")).messages[0].content.text
        assert "navigate_curator_view" in picker and '"view": "projects"' in picker
        selected = (await server.get_prompt("catalog-view", {"view": "taxonomy"})).messages[0].content.text
        assert "inspect_curator_view" in selected and "explicit domain_id" in selected
        scoped_view = (await server.get_prompt("catalog-view", {"view": "glossary", "domain_id": "hijo"})).messages[0].content.text
        assert "open_domain" in scoped_view and '"domain_id": "hijo"' in scoped_view
        with pytest.raises(ValueError):
            await server.get_prompt("catalog-view", {"view": "delete"})
        workflow = await server.get_prompt("curate_topic_ontology", {"domain_id":"harnesses","topic_id":"agent-models"})
        text = workflow.messages[0].content.text
        for token in ("harnesses", "agent-models", "stage_source_ontology", "stage_ontology_alignment",
                      "ontology_source_manifest", "apply_domain_ontology", "explicit statement"):
            assert token in text
        result = await server.get_prompt(
            "compare_domain_inventories", {"domain_id": "raiz", "other_domain_id": "hijo"}
        )
        assert "raiz with hijo" in result.messages[0].content.text
        result = await server.get_prompt(
            "improve_domain", {"domain_id": "hijo", "objective": "Precisar el término"}
        )
        text = result.messages[0].content.text
        assert (
            "Improve domain hijo" in text and "Precisar el término" in text and "apply_semantic_changes" in text
        )
        with pytest.raises(ValueError, match="two different"):
            await server.get_prompt("compare_domain_inventories", {"domain_id": "raiz", "other_domain_id": "raiz"})

    asyncio.run(check())
