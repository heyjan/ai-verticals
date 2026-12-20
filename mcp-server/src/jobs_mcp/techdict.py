"""Curated technology dictionary used to detect a company's AI and tech stack in job text.

Each technology lists literal search terms. Matching (see matcher.py) is literal, not regex:

- ``terms`` match case-insensitively.
- ``cs`` match case-sensitively. They are for names that are also ordinary words in some
  casing (``Rust``, ``Helm``, ``React``, ``RAG``) or that only mean the technology in a list
  context (``, R,`` and ``Python/R`` for the R language).

A match must not continue an alphanumeric run on either side: ``java`` does not match inside
``JavaScript`` and ``sql`` does not match inside ``PostgreSQL``. A term that begins or ends with
punctuation (``c++``, `` .net``) carries its own boundary on that side.

Deliberately left out because they produce more noise than signal in German job ads:
``Julia`` (a common first name in recruiter contact blocks), bare ``Go``/``C`` outside list
context, ``Make`` (the automation tool), ``Hive``, ``Feast``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tech:
    name: str
    category: str
    terms: tuple[str, ...] = ()
    cs: tuple[str, ...] = ()


CATEGORIES: dict[str, str] = {
    "ai_technique": "AI techniques & concepts",
    "llm_provider": "LLM providers & models",
    "ai_platform": "Managed AI / ML cloud platforms",
    "llm_framework": "LLM & agent frameworks",
    "llmops": "LLMOps, evaluation & guardrails",
    "vector_search": "Vector databases & search",
    "model_serving": "Model serving & inference",
    "ml_framework": "ML / DL libraries",
    "mlops": "MLOps & experiment tracking",
    "ai_assistant": "AI assistants & coding copilots",
    "automation": "Workflow automation, RPA & low-code",
    "cloud": "Cloud providers",
    "data_platform": "Data warehouses & lakehouses",
    "data_engineering": "Data engineering & streaming",
    "bi": "BI & analytics",
    "database": "Databases",
    "language": "Programming languages",
    "web": "Web & API frameworks",
    "devops": "DevOps, infrastructure & observability",
    "enterprise": "Enterprise software",
    "robotics_edge": "Robotics, edge & GPU",
}


def _t(name: str, category: str, *terms: str, cs: tuple[str, ...] = ()) -> Tech:
    return Tech(name=name, category=category, terms=tuple(terms), cs=cs)


TECHS: tuple[Tech, ...] = (
    # --- AI techniques -----------------------------------------------------------------------
    _t("LLM", "ai_technique", "llm", "llms", "large language model", "large language models",
       "sprachmodell", "sprachmodelle", "sprachmodellen", "foundation model", "foundation models"),
    _t("Generative AI", "ai_technique", "generative ai", "genai", "gen ai", "gen-ai", "generative ki",
       "generativer ki", "generativen ki", "generative künstliche intelligenz"),
    _t("RAG", "ai_technique", "retrieval augmented generation", "retrieval-augmented generation",
       "retrieval-augmented-generation", cs=("RAG",)),
    _t("AI Agents", "ai_technique", "ai agent", "ai agents", "ai-agent", "ai-agents", "ki-agent",
       "ki-agenten", "agentic", "agentische", "agentischen", "multi-agent", "multi agent", "autonomous agents"),
    _t("MCP (Model Context Protocol)", "ai_technique", "model context protocol", "mcp server",
       "mcp-server", "mcp servers", "mcp-servern", "agent2agent", "agent-to-agent protocol", cs=("MCP",)),
    _t("Fine-tuning", "ai_technique", "fine-tuning", "fine tuning", "finetuning", "fine-tune",
       "feinabstimmung", "qlora", "peft", cs=("LoRA",)),
    _t("RLHF / Preference tuning", "ai_technique", "rlhf", "reinforcement learning from human feedback",
       "direct preference optimization", "rlaif"),
    _t("Prompt engineering", "ai_technique", "prompt engineering", "prompt-engineering", "prompt design"),
    _t("Knowledge graphs", "ai_technique", "knowledge graph", "knowledge graphs", "wissensgraph",
       "graphrag", "graph rag"),
    _t("Embeddings", "ai_technique", "embeddings", "embedding model", "embedding models", "vector embeddings"),
    _t("Computer vision", "ai_technique", "computer vision", "bildverarbeitung", "image recognition",
       "object detection", "objekterkennung"),
    _t("NLP", "ai_technique", "nlp", "natural language processing", "natürliche sprachverarbeitung",
       "named entity recognition"),
    _t("Speech / ASR / TTS", "ai_technique", "speech recognition", "spracherkennung", "speech-to-text",
       "text-to-speech", "asr", "tts", "whisper"),
    _t("Reinforcement learning", "ai_technique", "reinforcement learning", "bestärkendes lernen"),
    _t("Time-series forecasting", "ai_technique", "time series", "time-series", "zeitreihen",
       "zeitreihenanalyse", "time series forecasting"),

    # --- LLM providers & models --------------------------------------------------------------
    _t("OpenAI / GPT", "llm_provider", "openai", "open ai", "chatgpt", "chat gpt", "gpt-4", "gpt-4o",
       "gpt-5", "gpt4", "gpt-3.5", "gpt", "dall-e", "dall·e"),
    _t("Anthropic Claude", "llm_provider", "anthropic", "claude", "claude sonnet", "claude opus"),
    _t("Google Gemini", "llm_provider", "gemini", "palm 2"),
    _t("Meta Llama", "llm_provider", "llama", "llama 2", "llama 3", "llama2", "llama3", "meta llama"),
    _t("Mistral AI", "llm_provider", "mistral", "mixtral", "mistral ai"),
    _t("Aleph Alpha", "llm_provider", "aleph alpha", "luminous", "pharia"),
    _t("Cohere", "llm_provider", "cohere"),
    _t("DeepSeek", "llm_provider", "deepseek"),
    _t("Qwen", "llm_provider", "qwen"),
    _t("xAI Grok", "llm_provider", "grok", "x.ai"),
    _t("Hugging Face", "llm_provider", "hugging face", "huggingface", "hf hub"),
    _t("Stable Diffusion / Image gen", "llm_provider", "stable diffusion", "midjourney", "flux.1",
       "stability ai", "comfyui"),

    # --- Managed AI platforms ----------------------------------------------------------------
    _t("Azure OpenAI", "ai_platform", "azure openai", "azure open ai", "azure openai service"),
    _t("Azure AI Foundry / Azure ML", "ai_platform", "azure ai foundry", "ai foundry", "azure ai studio",
       "azure machine learning", "azure ml", "azure ai services", "azure cognitive services",
       "cognitive services"),
    _t("AWS Bedrock", "ai_platform", "amazon bedrock", "aws bedrock", cs=("Bedrock",)),
    _t("AWS SageMaker", "ai_platform", "sagemaker", "sage maker"),
    _t("Google Vertex AI", "ai_platform", "vertex ai", "vertexai", "vertex-ai"),
    _t("IBM watsonx", "ai_platform", "watsonx", "ibm watson"),
    _t("SAP AI Core / Joule", "ai_platform", "sap ai core", "sap ai launchpad", "sap business ai",
       "generative ai hub", cs=("Joule",)),
    _t("Databricks Mosaic AI", "ai_platform", "mosaic ai", "databricks genie"),
    _t("NVIDIA NIM / AI Enterprise", "ai_platform", "nvidia nim", "nim microservices", "nvidia ai enterprise",
       "nvidia nemo", "nemo framework"),

    # --- LLM & agent frameworks --------------------------------------------------------------
    _t("LangChain", "llm_framework", "langchain", "lang chain"),
    _t("LangGraph", "llm_framework", "langgraph", "lang graph"),
    _t("LlamaIndex", "llm_framework", "llamaindex", "llama index", "llama-index", "gpt index"),
    _t("Semantic Kernel", "llm_framework", "semantic kernel"),
    _t("AutoGen", "llm_framework", "autogen", "ag2"),
    _t("CrewAI", "llm_framework", "crewai", "crew ai"),
    _t("Haystack", "llm_framework", "haystack", "deepset"),
    _t("DSPy", "llm_framework", "dspy"),
    _t("Pydantic AI", "llm_framework", "pydantic ai", "pydanticai", "pydantic-ai"),
    _t("OpenAI Agents SDK / Assistants API", "llm_framework", "openai agents sdk", "agents sdk",
       "assistants api", "openai assistants"),
    _t("Google ADK", "llm_framework", "agent development kit", "google adk"),
    _t("Vercel AI SDK", "llm_framework", "vercel ai sdk"),
    _t("Microsoft Agent Framework / Copilot Studio", "llm_framework", "copilot studio",
       "microsoft agent framework", "azure ai agent service", "power virtual agents"),
    _t("Strands / AWS Agents", "llm_framework", "strands agents", "bedrock agents", "agentcore"),

    # --- LLMOps, evaluation & guardrails -----------------------------------------------------
    _t("Langfuse", "llmops", "langfuse"),
    _t("LangSmith", "llmops", "langsmith"),
    _t("Arize / Phoenix", "llmops", "arize", "arize phoenix"),
    _t("Ragas", "llmops", "ragas"),
    _t("DeepEval", "llmops", "deepeval"),
    _t("Promptfoo", "llmops", "promptfoo"),
    _t("Guardrails", "llmops", "guardrails ai", "nemo guardrails", "llm guard", "llama guard"),
    _t("Prompt flow", "llmops", "prompt flow", "promptflow"),
    _t("Helicone / LiteLLM", "llmops", "helicone", "litellm", "portkey"),

    # --- Vector databases & search -----------------------------------------------------------
    _t("Pinecone", "vector_search", "pinecone"),
    _t("Weaviate", "vector_search", "weaviate"),
    _t("Qdrant", "vector_search", "qdrant"),
    _t("Milvus / Zilliz", "vector_search", "milvus", "zilliz"),
    _t("Chroma", "vector_search", "chromadb", "chroma db", cs=("Chroma",)),
    _t("pgvector", "vector_search", "pgvector", "pg_vector", "pg vector"),
    _t("FAISS", "vector_search", "faiss"),
    _t("Elasticsearch", "vector_search", "elasticsearch", "elastic search", "elastic stack", "elk stack"),
    _t("OpenSearch", "vector_search", "opensearch"),
    _t("Azure AI Search", "vector_search", "azure ai search", "azure cognitive search", "azure search"),
    _t("Vespa", "vector_search", "vespa.ai", cs=("Vespa",)),
    _t("Solr / Lucene", "vector_search", "solr", "lucene"),

    # --- Model serving & inference -----------------------------------------------------------
    _t("vLLM", "model_serving", "vllm"),
    _t("Ollama", "model_serving", "ollama"),
    _t("llama.cpp / GGUF", "model_serving", "llama.cpp", "gguf"),
    _t("Text Generation Inference", "model_serving", "text generation inference", "hugging face tgi", "tgi"),
    _t("SGLang", "model_serving", "sglang"),
    _t("NVIDIA Triton / TensorRT", "model_serving", "triton inference server", "tensorrt", "tensorrt-llm",
       "triton server"),
    _t("ONNX", "model_serving", "onnx", "onnx runtime", "onnxruntime"),
    _t("KServe / Seldon", "model_serving", "kserve", "seldon", "kfserving"),
    _t("BentoML", "model_serving", "bentoml"),
    _t("Ray", "model_serving", "ray serve", "ray tune", "ray train", "ray cluster", "anyscale", "ray.io",
       cs=(", Ray,", "(Ray)", " Ray, ")),
    _t("OpenVINO", "model_serving", "openvino"),
    _t("Quantization", "model_serving", "quantization", "quantisierung", "gptq", "awq"),

    # --- ML / DL libraries -------------------------------------------------------------------
    _t("PyTorch", "ml_framework", "pytorch", "torch", "pytorch lightning"),
    _t("TensorFlow", "ml_framework", "tensorflow", "tf2", "tensorflow lite", "tflite"),
    _t("Keras", "ml_framework", "keras"),
    _t("JAX", "ml_framework", "jax", "flax"),
    _t("scikit-learn", "ml_framework", "scikit-learn", "scikit learn", "sklearn", "scikit"),
    _t("XGBoost / LightGBM / CatBoost", "ml_framework", "xgboost", "lightgbm", "catboost"),
    _t("Hugging Face Transformers", "ml_framework", "hugging face transformers", "transformers library",
       "sentence-transformers", "sentence transformers"),
    _t("spaCy / NLTK", "ml_framework", "spacy", "nltk"),
    _t("OpenCV", "ml_framework", "opencv", "open cv"),
    _t("YOLO / Detectron", "ml_framework", "yolo", "yolov5", "yolov8", "detectron", "detectron2",
       "mmdetection", "ultralytics"),
    _t("Pandas / NumPy", "ml_framework", "pandas", "numpy", "scipy"),
    _t("Polars", "ml_framework", "polars"),
    _t("Statsmodels / Prophet", "ml_framework", "statsmodels", "prophet"),
    _t("CUDA", "ml_framework", "cuda", "cudnn"),

    # --- MLOps -------------------------------------------------------------------------------
    _t("MLflow", "mlops", "mlflow"),
    _t("Kubeflow", "mlops", "kubeflow"),
    _t("Weights & Biases", "mlops", "weights & biases", "weights and biases", "wandb", "w&b"),
    _t("DVC", "mlops", "dvc", "data version control"),
    _t("ClearML / Comet / Neptune", "mlops", "clearml", "comet ml", "comet.ml", "neptune.ai"),
    _t("Feature stores", "mlops", "feature store", "feature stores", "feast feature store", "tecton"),
    _t("Evidently / model monitoring", "mlops", "evidently ai", "model monitoring",
       "whylabs", "nannyml"),
    _t("MLOps (practice)", "mlops", "mlops", "ml ops", "llmops", "llm ops", "aiops", "ml engineering"),

    # --- AI assistants & coding copilots -----------------------------------------------------
    _t("GitHub Copilot", "ai_assistant", "github copilot", "gh copilot"),
    _t("Microsoft 365 Copilot", "ai_assistant", "microsoft copilot", "m365 copilot",
       "microsoft 365 copilot", "ms copilot", "office copilot",
       "copilot for microsoft 365"),
    _t("Cursor / Windsurf", "ai_assistant", "cursor ai", "cursor ide", "windsurf", "codeium",
       cs=("Cursor,", ", Cursor")),
    _t("Claude Code / Codex", "ai_assistant", "claude code", "openai codex", "codex cli", "aider",
       "cline", "roo code"),
    _t("Salesforce Agentforce / Einstein", "ai_assistant", "agentforce", "einstein gpt",
       "salesforce einstein", "einstein ai"),
    _t("ServiceNow Now Assist", "ai_assistant", "now assist"),
    _t("Gemini for Workspace / NotebookLM", "ai_assistant", "notebooklm", "gemini for workspace"),
    _t("Perplexity", "ai_assistant", "perplexity ai", "perplexity pro"),
    _t("DeepL", "ai_assistant", "deepl"),

    # --- Workflow automation, RPA & low-code -------------------------------------------------
    _t("n8n", "automation", "n8n"),
    _t("Zapier", "automation", "zapier"),
    _t("Make.com", "automation", "make.com", "integromat"),
    _t("UiPath", "automation", "uipath", "ui path"),
    _t("Automation Anywhere / Blue Prism", "automation", "automation anywhere", "blue prism", "blueprism"),
    _t("Power Automate", "automation", "power automate", "microsoft flow"),
    _t("Power Apps / Power Platform", "automation", "power apps", "powerapps", "power platform"),
    _t("Celonis", "automation", "celonis"),
    _t("Camunda", "automation", "camunda"),
    _t("Mendix / OutSystems", "automation", "mendix", "outsystems"),
    _t("Langflow / Flowise / Dify", "automation", "langflow", "flowise", "dify"),
    _t("RPA (practice)", "automation", "rpa", "robotic process automation"),

    # --- Cloud providers ---------------------------------------------------------------------
    _t("AWS", "cloud", "aws", "amazon web services", "aws lambda", "amazon s3", "ec2"),
    _t("Microsoft Azure", "cloud", "azure", "microsoft azure", "ms azure"),
    _t("Google Cloud", "cloud", "google cloud", "gcp", "google cloud platform"),
    _t("IBM Cloud", "cloud", "ibm cloud"),
    _t("Oracle Cloud", "cloud", "oracle cloud", "oracle cloud infrastructure"),
    _t("STACKIT", "cloud", "stackit"),
    _t("IONOS Cloud", "cloud", "ionos"),
    _t("Open Telekom Cloud / T Cloud", "cloud", "open telekom cloud", "t cloud public", "otc cloud"),
    _t("OVHcloud", "cloud", "ovh", "ovhcloud"),
    _t("Hetzner", "cloud", "hetzner"),
    _t("SAP BTP", "cloud", "sap btp", "business technology platform", "sap business technology platform"),
    _t("Sovereign cloud (concept)", "cloud", "sovereign cloud", "souveräne cloud", "datensouveränität",
       "digitale souveränität"),
    _t("On-premise / private LLM", "cloud", "on-premise llm", "on-prem llm", "self-hosted llm",
       "lokale llm", "local llm", "private llm", "lokale llms", "local llms"),

    # --- Data warehouses & lakehouses --------------------------------------------------------
    _t("Databricks", "data_platform", "databricks", "unity catalog"),
    _t("Snowflake", "data_platform", "snowflake"),
    _t("BigQuery", "data_platform", "bigquery", "big query"),
    _t("Amazon Redshift", "data_platform", "redshift"),
    _t("Azure Synapse", "data_platform", "azure synapse", "synapse analytics"),
    _t("Microsoft Fabric", "data_platform", "microsoft fabric", "ms fabric", "onelake", "fabric lakehouse"),
    _t("Palantir Foundry", "data_platform", "palantir", "foundry ontology", "palantir foundry", "palantir aip"),
    _t("SAP Datasphere / BW / HANA", "data_platform", "sap datasphere", "sap bw", "bw/4hana", "sap hana",
       "hana cloud"),
    _t("Teradata / Exasol", "data_platform", "teradata", "exasol"),
    _t("Trino / Dremio / Starburst", "data_platform", "trino", "dremio", "starburst", "presto"),
    _t("Delta Lake / Iceberg", "data_platform", "delta lake", "apache iceberg", "iceberg tables", "lakehouse",
       "data lakehouse"),

    # --- Data engineering & streaming --------------------------------------------------------
    _t("Apache Spark", "data_engineering", "spark", "pyspark", "apache spark", "spark sql"),
    _t("Kafka", "data_engineering", "kafka", "apache kafka", "confluent"),
    _t("Flink", "data_engineering", "apache flink", cs=("Flink",)),
    _t("Airflow", "data_engineering", "airflow", "apache airflow", "mwaa"),
    _t("dbt", "data_engineering", "dbt", "data build tool"),
    _t("Dagster / Prefect", "data_engineering", "dagster", cs=("Prefect",)),
    _t("Azure Data Factory", "data_engineering", "azure data factory", "data factory", "adf pipelines"),
    _t("Hadoop", "data_engineering", "hadoop", "hdfs", "cloudera"),
    _t("Informatica / Talend", "data_engineering", "informatica", "talend"),
    _t("Fivetran / Airbyte", "data_engineering", "fivetran", "airbyte"),
    _t("NiFi", "data_engineering", "nifi", "apache nifi"),

    # --- BI & analytics ----------------------------------------------------------------------
    _t("Power BI", "bi", "power bi", "powerbi", "power-bi"),
    _t("Tableau", "bi", "tableau"),
    _t("Looker", "bi", "looker", "looker studio"),
    _t("Qlik", "bi", "qlik", "qlikview", "qlik sense"),
    _t("SAP Analytics Cloud", "bi", "sap analytics cloud", "sac"),
    _t("Superset / Metabase", "bi", "apache superset", "metabase"),
    _t("Streamlit / Gradio / Dash", "bi", "streamlit", "gradio", "plotly dash"),
    _t("Excel / VBA", "bi", "vba", "microsoft excel", "ms excel", cs=("Excel",)),

    # --- Databases ---------------------------------------------------------------------------
    _t("PostgreSQL", "database", "postgresql", "postgres"),
    _t("MySQL / MariaDB", "database", "mysql", "mariadb"),
    _t("MongoDB", "database", "mongodb", "mongo db"),
    _t("Redis", "database", "redis"),
    _t("Neo4j / graph DBs", "database", "neo4j", "graph database", "graphdatenbank", "graphdb", "neptune"),
    _t("Oracle Database", "database", "oracle database", "oracle db", "pl/sql", "plsql"),
    _t("SQL Server", "database", "sql server", "mssql", "ms sql", "t-sql", "tsql"),
    _t("Cassandra", "database", "cassandra", "scylladb"),
    _t("DynamoDB", "database", "dynamodb"),
    _t("Cosmos DB", "database", "cosmos db", "cosmosdb"),
    _t("ClickHouse", "database", "clickhouse"),
    _t("DuckDB", "database", "duckdb"),

    # --- Programming languages ---------------------------------------------------------------
    _t("Python", "language", "python", "python3"),
    _t("Java", "language", "java", "java ee", "jakarta ee"),
    _t("Scala", "language", "scala"),
    _t("Go", "language", "golang", "go-lang", cs=(", Go,", "(Go)", " Go, ", "Go (Golang)")),
    _t("JavaScript", "language", "javascript", "ecmascript"),
    _t("TypeScript", "language", "typescript"),
    _t("C++", "language", "c++", "cpp"),
    _t("C#", "language", "c#", "csharp"),
    _t("C", "language", cs=(", C,", "C/C++", " C, ", "Embedded C", "ANSI C")),
    _t("Rust", "language", "rustlang", cs=("Rust",)),
    _t("R", "language", "rstudio", "r studio", "tidyverse", "ggplot2", "r shiny",
       cs=(", R,", ", R ", "Python/R", "R/Python", " R, ", "R und Python", "R and Python",
           "Python und R", "Python and R", "Python or R", "Python oder R")),
    _t("Kotlin", "language", "kotlin"),
    _t("Swift", "language", "swiftui", cs=("Swift",)),
    _t("SQL", "language", "sql"),
    _t("MATLAB / Simulink", "language", "matlab", "simulink"),
    _t("Bash / Shell", "language", "bash", "shell scripting", "powershell"),
    _t("PHP", "language", "php", "laravel", "symfony"),
    _t("Ruby", "language", "ruby", "ruby on rails"),

    # --- Web & API frameworks ----------------------------------------------------------------
    _t("React", "web", "react.js", "reactjs", "react native", cs=("React",)),
    _t("Angular", "web", "angularjs", cs=("Angular",)),
    _t("Vue", "web", "vue.js", "vuejs", "nuxt", cs=("Vue",)),
    _t("Next.js", "web", "next.js", "nextjs"),
    _t("Node.js", "web", "node.js", "nodejs", "node js"),
    _t("FastAPI", "web", "fastapi", "fast api"),
    _t("Django / Flask", "web", "django", "flask"),
    _t("Spring Boot", "web", "spring boot", "springboot", "spring framework"),
    _t(".NET", "web", "asp.net", "vb.net", "dotnet", " .net", "(.net", "/.net", ".net core",
       ".net framework"),
    _t("GraphQL", "web", "graphql"),
    _t("REST APIs", "web", "restful", "rest api", "rest apis", "rest-api", "rest-apis", "rest-schnittstellen",
       "rest services", "openapi"),
    _t("gRPC", "web", "grpc"),

    # --- DevOps, infrastructure & observability ----------------------------------------------
    _t("Kubernetes", "devops", "kubernetes", "k8s", "aks", "eks", "gke"),
    _t("Docker", "devops", "docker", "containerization", "containerisierung", "podman"),
    _t("Terraform", "devops", "terraform", "opentofu"),
    _t("Helm", "devops", "helm chart", "helm charts", "helm-chart", "helm-charts", "kubernetes/helm",
       "kubernetes, helm", "helm, kubernetes", "kubernetes und helm", "kubernetes and helm", "helm/kustomize"),
    _t("Ansible", "devops", "ansible"),
    _t("OpenShift", "devops", "openshift"),
    _t("Argo CD / GitOps", "devops", "argocd", "argo cd", "gitops", "flux cd", "argo workflows"),
    _t("GitLab CI", "devops", "gitlab", "gitlab ci", "gitlab-ci"),
    _t("GitHub Actions", "devops", "github actions"),
    _t("Jenkins", "devops", "jenkins"),
    _t("Azure DevOps", "devops", "azure devops"),
    _t("Prometheus / Grafana", "devops", "prometheus", "grafana", "opentelemetry", "datadog"),
    _t("Linux", "devops", "linux", "ubuntu", "red hat", "rhel"),
    _t("Git", "devops", "git"),
    _t("OpenStack", "devops", "openstack"),
    _t("Slurm / HPC", "devops", "slurm", "hpc", "high performance computing", "high-performance computing"),

    # --- Enterprise software -----------------------------------------------------------------
    _t("SAP", "enterprise", "s/4hana", "s4hana", "sap erp", "sap s/4", cs=("SAP",)),
    _t("Salesforce", "enterprise", "salesforce"),
    _t("ServiceNow", "enterprise", "servicenow"),
    _t("Microsoft 365", "enterprise", "microsoft 365", "office 365", "m365", "o365", "sharepoint", "microsoft teams", "ms teams"),
    _t("Dynamics 365", "enterprise", "dynamics 365", "dynamics crm", "d365"),
    _t("Workday", "enterprise", "workday hcm", cs=("Workday",)),
    _t("Atlassian Jira / Confluence", "enterprise", "jira", "confluence"),
    _t("HubSpot", "enterprise", "hubspot"),
    _t("Siemens Teamcenter / MindSphere", "enterprise", "teamcenter", "mindsphere", "siemens xcelerator"),

    # --- Robotics, edge & GPU ----------------------------------------------------------------
    _t("ROS", "robotics_edge", "ros2", "ros 2", "robot operating system", cs=("ROS",)),
    _t("NVIDIA Isaac / Omniverse", "robotics_edge", "isaac sim", "nvidia isaac", "omniverse", "isaac lab"),
    _t("NVIDIA Jetson", "robotics_edge", "jetson"),
    _t("Edge AI / TinyML", "robotics_edge", "edge ai", "tinyml", "edge computing", "embedded ai"),
    _t("Simulation (Gazebo / MuJoCo)", "robotics_edge", "gazebo", "mujoco", "pybullet"),
    _t("GPU (NVIDIA)", "robotics_edge", "nvidia gpu", "gpus", "gpu", "h100", "a100", "dgx"),
    _t("PLC / Industrial automation", "robotics_edge", "plc", "sps", "simatic", "tia portal", "opc ua",
       "opc-ua"),
)


def _norm(value: str) -> str:
    return "".join(ch for ch in value.casefold() if ch.isalnum())


_BY_KEY: dict[str, int] = {}
for _idx, _tech in enumerate(TECHS):
    _BY_KEY.setdefault(_norm(_tech.name), _idx)
    # Every alias (and each part of a "A / B" name) also resolves to the technology.
    for _part in _tech.name.split("/"):
        _BY_KEY.setdefault(_norm(_part), _idx)
for _idx, _tech in enumerate(TECHS):
    for _term in (*_tech.terms, *_tech.cs):
        key = _norm(_term)
        if len(key) >= 2:
            _BY_KEY.setdefault(key, _idx)


def resolve(name: str) -> int | None:
    """Index into TECHS for a technology name or alias, or None when it is not in the dictionary."""
    return _BY_KEY.get(_norm(name))


def by_category(category: str) -> list[int]:
    return [i for i, tech in enumerate(TECHS) if tech.category == category]
