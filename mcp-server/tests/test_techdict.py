from jobs_mcp.techdict import CATEGORIES, TECHS, resolve


def test_dictionary_is_consistent():
    names = [t.name for t in TECHS]
    assert len(names) == len(set(names))
    for tech in TECHS:
        assert tech.category in CATEGORIES, tech.name
        assert tech.terms or tech.cs, tech.name
        for term in tech.terms:
            assert term == term.strip() or term.startswith(" "), (tech.name, term)


def test_resolve_names_and_aliases():
    assert TECHS[resolve("langchain")].name == "LangChain"
    assert TECHS[resolve("Azure OpenAI")].name == "Azure OpenAI"
    assert TECHS[resolve("pg vector")].name == "pgvector"
    assert TECHS[resolve("Claude")].name == "Anthropic Claude"
    assert TECHS[resolve("Milvus")].name == "Milvus / Zilliz"
    assert TECHS[resolve("k8s")].name == "Kubernetes"
    assert resolve("definitely-not-a-tech") is None
