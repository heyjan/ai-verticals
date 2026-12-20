from jobs_mcp.matcher import TechMatcher
from jobs_mcp.techdict import TECHS, resolve

M = TechMatcher()


def names(text: str) -> set[str]:
    return {TECHS[i].name for i in M.detect(text)}


def test_word_boundaries():
    assert "Java" not in names("Erfahrung mit JavaScript und TypeScript")
    assert "JavaScript" in names("Erfahrung mit JavaScript und TypeScript")
    assert "SQL" not in names("Wir nutzen PostgreSQL")
    assert "PostgreSQL" in names("Wir nutzen PostgreSQL")
    assert "Python" in names("Python-Kenntnisse erforderlich")
    assert "Meta Llama" not in names("Frameworks wie LlamaIndex und Ollama")


def test_punctuation_terms():
    assert "C++" in names("Embedded development in C++17")
    assert "C#" in names("Backend in C# and .NET Core")
    assert ".NET" in names("Backend in C# and .NET Core")
    assert ".NET" not in names("Bewerbung an jobs@firma.net senden")


def test_list_context_languages():
    assert "R" in names("Sehr gute Kenntnisse in Python, R, SQL")
    assert "R" not in names("Microsoft(R) Office und R&D Abteilung")
    assert "Go" in names("Backend services in Python, Go, Rust")
    assert "Go" not in names("Go/No-Go Entscheidungen und Go-Live Begleitung")


def test_case_sensitive_terms():
    assert "Fine-tuning" in names("Fine-tune models with LoRA adapters")
    assert "Fine-tuning" not in names("Sensorik mit LoRa und LoRaWAN")
    assert "RAG" in names("Aufbau von RAG Pipelines")
    assert "Microsoft 365 Copilot" not in names("Arbeiten mit GitHub Copilot")
    assert "GitHub Copilot" in names("Arbeiten mit GitHub Copilot")


def test_ai_stack_example():
    text = ("Senior AI Engineer: build agentic RAG with LangGraph, Azure OpenAI and pgvector on AKS; "
            "evaluate with Langfuse.")
    found = names(text)
    for expected in ("LangGraph", "Azure OpenAI", "OpenAI / GPT", "pgvector", "Kubernetes", "Langfuse",
                     "AI Agents", "RAG", "Microsoft Azure"):
        assert expected in found, expected


def test_html_entities_and_umlauts():
    assert "Power BI" in names("Reporting mit Power&nbsp;BI".replace("&nbsp;", " "))
    assert "Generative AI" in names("Einsatz generativer KI im Unternehmen")


def test_evidence_snippets():
    text = "Wir suchen jemanden mit LangChain Erfahrung. " + "x " * 200 + "Auch LangChain Agents."
    snippets = M.evidence(text, resolve("langchain"))
    assert len(snippets) == 2 and all("LangChain" in s for s in snippets)
