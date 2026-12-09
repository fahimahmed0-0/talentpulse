"""One-time taxonomy builder from O*NET 31.0 Software Skills + ESCO + modern tech aliases.

Downloads O*NET Software Skills CSV (CC BY 4.0) and ESCO digital skills, filters out
generic verb phrases and vendor duplicates, and merges modern AI/Data/Web tooling into
config/skills_taxonomy.json.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

ONET_SOFTWARE_SKILLS_URL = (
    "https://www.onetcenter.org/dl_files/database/db_31_0_csv/software_skills.csv"
)
ESCO_SEARCH_URL = "https://ec.europa.eu/esco/api/search"
DEFAULT_TAXONOMY_PATH = Path("config/skills_taxonomy.json")

CURATED_SKILLS: list[dict[str, Any]] = [
    # Languages
    {"canonical_skill": "Python", "category": "Languages", "aliases": ["python", "python3"]},
    {"canonical_skill": "TypeScript", "category": "Languages", "aliases": ["typescript"]},
    {
        "canonical_skill": "JavaScript",
        "category": "Languages",
        "aliases": ["javascript", "ecmascript", "es6"],
    },
    {"canonical_skill": "Java", "category": "Languages", "aliases": ["java", "oracle java"]},
    {
        "canonical_skill": "Go",
        "category": "Languages",
        "aliases": ["golang", "go"],
        "context_rule": "go",
    },
    {
        "canonical_skill": "Rust",
        "category": "Languages",
        "aliases": ["rust"],
        "context_rule": "rust",
    },
    {
        "canonical_skill": "C++",
        "category": "Languages",
        "aliases": ["c++", "cpp"],
        "context_rule": "cpp",
    },
    {"canonical_skill": "C", "category": "Languages", "aliases": ["c"], "context_rule": "c"},
    {"canonical_skill": "C#", "category": "Languages", "aliases": ["c#", "csharp"]},
    {
        "canonical_skill": ".NET",
        "category": "Languages",
        "aliases": [
            ".net",
            "dotnet",
            "asp.net",
            ".net core",
            "microsoft .net framework",
            "microsoft asp.net",
        ],
        "context_rule": "dotnet",
    },
    {
        "canonical_skill": "SQL",
        "category": "Languages",
        "aliases": ["sql", "t-sql", "pl/sql", "transact-sql"],
    },
    {"canonical_skill": "R", "category": "Languages", "aliases": ["r"], "context_rule": "r"},
    {"canonical_skill": "Scala", "category": "Languages", "aliases": ["scala"]},
    {"canonical_skill": "Kotlin", "category": "Languages", "aliases": ["kotlin"]},
    {"canonical_skill": "Swift", "category": "Languages", "aliases": ["swift", "swiftui"]},
    {"canonical_skill": "Ruby", "category": "Languages", "aliases": ["ruby"]},
    {
        "canonical_skill": "Ruby on Rails",
        "category": "Backend & APIs",
        "aliases": ["ruby on rails", "rails"],
    },
    {"canonical_skill": "PHP", "category": "Languages", "aliases": ["php", "laravel", "symfony"]},
    {
        "canonical_skill": "Bash",
        "category": "Languages",
        "aliases": ["bash", "shell scripting", "zsh"],
    },
    {
        "canonical_skill": "PowerShell",
        "category": "Languages",
        "aliases": ["powershell", "microsoft powershell"],
    },
    {"canonical_skill": "Elixir", "category": "Languages", "aliases": ["elixir", "phoenix"]},
    {"canonical_skill": "Dart", "category": "Languages", "aliases": ["dart"]},
    {"canonical_skill": "Haskell", "category": "Languages", "aliases": ["haskell"]},
    {"canonical_skill": "Erlang", "category": "Languages", "aliases": ["erlang"]},
    {"canonical_skill": "Perl", "category": "Languages", "aliases": ["perl"]},
    {
        "canonical_skill": "Clojure",
        "category": "Languages",
        "aliases": ["clojure", "clojurescript"],
    },
    {"canonical_skill": "Julia", "category": "Languages", "aliases": ["julia lang", "julialang"]},
    {"canonical_skill": "Lua", "category": "Languages", "aliases": ["lua", "luajit"]},
    {"canonical_skill": "Groovy", "category": "Languages", "aliases": ["groovy"]},
    {"canonical_skill": "Zig", "category": "Languages", "aliases": ["zig"]},
    {"canonical_skill": "Objective-C", "category": "Languages", "aliases": ["objective-c"]},
    {"canonical_skill": "Solidity", "category": "Languages", "aliases": ["solidity"]},
    {
        "canonical_skill": "MATLAB",
        "category": "Languages",
        "aliases": ["matlab", "the mathworks matlab"],
    },
    {
        "canonical_skill": "HTML/CSS",
        "category": "Languages",
        "aliases": ["html", "html5", "css", "css3", "scss", "sass"],
    },
    {
        "canonical_skill": "GraphQL",
        "category": "Backend & APIs",
        "aliases": ["graphql", "apollo graphql"],
    },
    # Frontend & Mobile
    {
        "canonical_skill": "React",
        "category": "Frontend & Mobile",
        "aliases": ["react", "reactjs", "react.js"],
    },
    {
        "canonical_skill": "Next.js",
        "category": "Frontend & Mobile",
        "aliases": ["next.js", "nextjs"],
    },
    {
        "canonical_skill": "Vue.js",
        "category": "Frontend & Mobile",
        "aliases": ["vue", "vue.js", "vuejs", "nuxt"],
    },
    {
        "canonical_skill": "Angular",
        "category": "Frontend & Mobile",
        "aliases": ["angular", "angularjs", "google angular"],
    },
    {
        "canonical_skill": "Svelte",
        "category": "Frontend & Mobile",
        "aliases": ["svelte", "sveltekit"],
    },
    {"canonical_skill": "Remix", "category": "Frontend & Mobile", "aliases": ["remix"]},
    {"canonical_skill": "Astro", "category": "Frontend & Mobile", "aliases": ["astro"]},
    {
        "canonical_skill": "Tailwind CSS",
        "category": "Frontend & Mobile",
        "aliases": ["tailwind", "tailwindcss", "tailwind css", "shadcn"],
    },
    {"canonical_skill": "Bootstrap", "category": "Frontend & Mobile", "aliases": ["bootstrap"]},
    {
        "canonical_skill": "Material UI",
        "category": "Frontend & Mobile",
        "aliases": ["material ui", "mui", "chakra ui", "ant design"],
    },
    {"canonical_skill": "jQuery", "category": "Frontend & Mobile", "aliases": ["jquery"]},
    {
        "canonical_skill": "React Native",
        "category": "Frontend & Mobile",
        "aliases": ["react native", "expo"],
    },
    {"canonical_skill": "Flutter", "category": "Frontend & Mobile", "aliases": ["flutter"]},
    {
        "canonical_skill": "Android SDK",
        "category": "Frontend & Mobile",
        "aliases": ["jetpack compose", "android studio", "android sdk"],
    },
    {
        "canonical_skill": "iOS / SwiftUI",
        "category": "Frontend & Mobile",
        "aliases": ["xcode", "uikit", "cocoa touch", "ios development"],
    },
    {
        "canonical_skill": "Redux",
        "category": "Frontend & Mobile",
        "aliases": ["redux", "zustand", "tanstack query", "react query"],
    },
    {
        "canonical_skill": "WebAssembly",
        "category": "Frontend & Mobile",
        "aliases": ["webassembly", "wasm"],
    },
    {
        "canonical_skill": "Electron",
        "category": "Frontend & Mobile",
        "aliases": ["electron", "electronjs"],
    },
    {"canonical_skill": "WebRTC", "category": "Frontend & Mobile", "aliases": ["webrtc"]},
    {"canonical_skill": "D3.js", "category": "Frontend & Mobile", "aliases": ["d3.js", "d3js"]},
    {
        "canonical_skill": "Apache ECharts",
        "category": "Frontend & Mobile",
        "aliases": ["echarts", "apache echarts"],
    },
    {"canonical_skill": "Vite", "category": "Frontend & Mobile", "aliases": ["vite"]},
    {
        "canonical_skill": "Webpack",
        "category": "Frontend & Mobile",
        "aliases": ["webpack", "turbopack", "esbuild"],
    },
    {
        "canonical_skill": "Three.js",
        "category": "Frontend & Mobile",
        "aliases": ["three.js", "threejs", "webgl"],
    },
    {"canonical_skill": "Storybook", "category": "Frontend & Mobile", "aliases": ["storybook"]},
    {"canonical_skill": "Figma", "category": "Frontend & Mobile", "aliases": ["figma"]},
    # Backend & APIs
    {"canonical_skill": "Node.js", "category": "Backend & APIs", "aliases": ["node.js", "nodejs"]},
    {"canonical_skill": "Bun / Deno", "category": "Backend & APIs", "aliases": ["bun", "deno"]},
    {
        "canonical_skill": "Express.js",
        "category": "Backend & APIs",
        "aliases": ["express.js", "expressjs"],
    },
    {"canonical_skill": "FastAPI", "category": "Backend & APIs", "aliases": ["fastapi"]},
    {
        "canonical_skill": "Django",
        "category": "Backend & APIs",
        "aliases": ["django", "django rest framework"],
    },
    {"canonical_skill": "Flask", "category": "Backend & APIs", "aliases": ["flask"]},
    {"canonical_skill": "Pydantic", "category": "Backend & APIs", "aliases": ["pydantic"]},
    {
        "canonical_skill": "Spring Boot",
        "category": "Backend & APIs",
        "aliases": ["spring boot", "spring framework"],
    },
    {"canonical_skill": "NestJS", "category": "Backend & APIs", "aliases": ["nestjs"]},
    {"canonical_skill": "tRPC", "category": "Backend & APIs", "aliases": ["trpc"]},
    {
        "canonical_skill": "Prisma / Drizzle",
        "category": "Backend & APIs",
        "aliases": ["prisma", "drizzle"],
    },
    {"canonical_skill": "SQLAlchemy", "category": "Backend & APIs", "aliases": ["sqlalchemy"]},
    {
        "canonical_skill": "gRPC",
        "category": "Backend & APIs",
        "aliases": ["grpc", "protobuf", "protocol buffers"],
    },
    {
        "canonical_skill": "REST APIs",
        "category": "Backend & APIs",
        "aliases": ["rest api", "rest apis", "restful", "restful api", "openapi", "swagger"],
    },
    {
        "canonical_skill": "Microservices",
        "category": "Backend & APIs",
        "aliases": ["microservices", "distributed systems"],
    },
    {
        "canonical_skill": "WebSockets",
        "category": "Backend & APIs",
        "aliases": ["websockets", "websocket", "socket.io", "server-sent events"],
    },
    {
        "canonical_skill": "RabbitMQ",
        "category": "Backend & APIs",
        "aliases": ["rabbitmq", "amqp", "nats"],
    },
    {
        "canonical_skill": "Amazon SQS / SNS",
        "category": "Backend & APIs",
        "aliases": ["sqs", "sns", "aws sqs", "aws sns"],
    },
    {
        "canonical_skill": "Apache Pulsar",
        "category": "Backend & APIs",
        "aliases": ["apache pulsar"],
    },
    {"canonical_skill": "Celery", "category": "Backend & APIs", "aliases": ["celery"]},
    {
        "canonical_skill": "Temporal",
        "category": "Backend & APIs",
        "aliases": ["temporal.io", "temporal workflow"],
    },
    {
        "canonical_skill": "Keycloak / Auth0",
        "category": "Backend & APIs",
        "aliases": ["keycloak", "auth0", "okta"],
    },
    {
        "canonical_skill": "PostHog / Mixpanel",
        "category": "Backend & APIs",
        "aliases": ["posthog", "mixpanel", "amplitude", "segment"],
    },
    {
        "canonical_skill": "Stripe / Billing APIs",
        "category": "Backend & APIs",
        "aliases": ["stripe api", "twilio"],
    },
    # AI / ML & LLM
    {"canonical_skill": "PyTorch", "category": "AI / ML & LLM", "aliases": ["pytorch"]},
    {"canonical_skill": "TensorFlow", "category": "AI / ML & LLM", "aliases": ["tensorflow"]},
    {"canonical_skill": "JAX", "category": "AI / ML & LLM", "aliases": ["jax", "flax"]},
    {
        "canonical_skill": "scikit-learn",
        "category": "AI / ML & LLM",
        "aliases": ["scikit-learn", "sklearn"],
    },
    {"canonical_skill": "XGBoost", "category": "AI / ML & LLM", "aliases": ["xgboost"]},
    {"canonical_skill": "LightGBM", "category": "AI / ML & LLM", "aliases": ["lightgbm"]},
    {
        "canonical_skill": "SHAP",
        "category": "AI / ML & LLM",
        "aliases": ["shap", "explainable ai", "xai"],
    },
    {
        "canonical_skill": "Hugging Face",
        "category": "AI / ML & LLM",
        "aliases": ["hugging face", "huggingface", "transformers"],
    },
    {
        "canonical_skill": "LLMs",
        "category": "AI / ML & LLM",
        "aliases": ["llm", "llms", "large language models", "large language model"],
    },
    {
        "canonical_skill": "RAG",
        "category": "AI / ML & LLM",
        "aliases": ["retrieval augmented generation", "retrieval-augmented generation", "rag"],
        "context_rule": "rag",
    },
    {
        "canonical_skill": "LangChain",
        "category": "AI / ML & LLM",
        "aliases": ["langchain", "langgraph"],
    },
    {"canonical_skill": "LlamaIndex", "category": "AI / ML & LLM", "aliases": ["llamaindex"]},
    {
        "canonical_skill": "Model Context Protocol (MCP)",
        "category": "AI / ML & LLM",
        "aliases": ["model context protocol"],
    },
    {
        "canonical_skill": "vLLM",
        "category": "AI / ML & LLM",
        "aliases": ["vllm", "tgi", "tensorrt-llm"],
    },
    {
        "canonical_skill": "CUDA",
        "category": "AI / ML & LLM",
        "aliases": ["cuda", "triton", "tensorrt", "nccl"],
    },
    {
        "canonical_skill": "NLP",
        "category": "AI / ML & LLM",
        "aliases": ["nlp", "natural language processing", "spacy", "nltk"],
    },
    {
        "canonical_skill": "Computer Vision",
        "category": "AI / ML & LLM",
        "aliases": ["computer vision", "opencv", "yolo"],
    },
    {
        "canonical_skill": "Reinforcement Learning",
        "category": "AI / ML & LLM",
        "aliases": ["reinforcement learning", "rlhf", "dpo"],
    },
    {
        "canonical_skill": "Fine-tuning",
        "category": "AI / ML & LLM",
        "aliases": ["fine-tuning", "finetuning", "lora", "qlora", "peft"],
    },
    {"canonical_skill": "MLflow", "category": "AI / ML & LLM", "aliases": ["mlflow"]},
    {"canonical_skill": "MLOps", "category": "AI / ML & LLM", "aliases": ["mlops", "llmops"]},
    {
        "canonical_skill": "Weights & Biases",
        "category": "AI / ML & LLM",
        "aliases": ["weights & biases", "wandb"],
    },
    {
        "canonical_skill": "ONNX",
        "category": "AI / ML & LLM",
        "aliases": ["onnx", "onnx runtime", "onnxruntime"],
    },
    {"canonical_skill": "FAISS", "category": "AI / ML & LLM", "aliases": ["faiss"]},
    {
        "canonical_skill": "Ollama / LiteLLM",
        "category": "AI / ML & LLM",
        "aliases": ["ollama", "litellm"],
    },
    {
        "canonical_skill": "Amazon Bedrock",
        "category": "AI / ML & LLM",
        "aliases": ["amazon bedrock", "aws bedrock"],
    },
    {"canonical_skill": "Azure OpenAI", "category": "AI / ML & LLM", "aliases": ["azure openai"]},
    {"canonical_skill": "Vertex AI", "category": "AI / ML & LLM", "aliases": ["vertex ai"]},
    {
        "canonical_skill": "Amazon SageMaker",
        "category": "AI / ML & LLM",
        "aliases": ["sagemaker", "amazon sagemaker"],
    },
    {
        "canonical_skill": "Streamlit / Gradio",
        "category": "AI / ML & LLM",
        "aliases": ["streamlit", "gradio"],
    },
    {
        "canonical_skill": "Ray",
        "category": "AI / ML & LLM",
        "aliases": ["ray serve", "ray cluster", "anyscale"],
    },
    {
        "canonical_skill": "AI Agents",
        "category": "AI / ML & LLM",
        "aliases": ["ai agents", "agentic", "tool calling"],
    },
    {
        "canonical_skill": "Generative AI",
        "category": "AI / ML & LLM",
        "aliases": ["generative ai", "genai", "gen ai"],
    },
    {
        "canonical_skill": "Prompt Engineering",
        "category": "AI / ML & LLM",
        "aliases": ["prompt engineering", "evals", "ragas"],
    },
    {
        "canonical_skill": "OpenAI API",
        "category": "AI / ML & LLM",
        "aliases": ["openai api", "gpt-4", "anthropic claude", "gemini api"],
    },
    {
        "canonical_skill": "AutoGen / CrewAI",
        "category": "AI / ML & LLM",
        "aliases": ["autogen", "crewai", "pydanticai"],
    },
    {
        "canonical_skill": "Optuna / Hyperopt",
        "category": "AI / ML & LLM",
        "aliases": ["optuna", "hyperopt"],
    },
    {
        "canonical_skill": "BentoML / KServe",
        "category": "AI / ML & LLM",
        "aliases": ["bentoml", "kserve", "triton inference server"],
    },
    {
        "canonical_skill": "DeepSpeed / Megatron",
        "category": "AI / ML & LLM",
        "aliases": ["deepspeed", "fsdp", "megatron"],
    },
    {"canonical_skill": "Kubeflow", "category": "AI / ML & LLM", "aliases": ["kubeflow", "feast"]},
    # Data Engineering & Analytics
    {
        "canonical_skill": "Apache Spark",
        "category": "Data Engineering & Analytics",
        "aliases": ["apache spark", "pyspark", "spark"],
        "context_rule": "spark",
    },
    {
        "canonical_skill": "Apache Kafka",
        "category": "Data Engineering & Analytics",
        "aliases": ["kafka", "apache kafka", "redpanda", "debezium"],
    },
    {
        "canonical_skill": "Apache Airflow",
        "category": "Data Engineering & Analytics",
        "aliases": ["airflow", "apache airflow"],
    },
    {
        "canonical_skill": "dbt",
        "category": "Data Engineering & Analytics",
        "aliases": ["dbt", "dbt-core", "dbt cloud"],
    },
    {
        "canonical_skill": "DuckDB",
        "category": "Data Engineering & Analytics",
        "aliases": ["duckdb", "motherduck"],
    },
    {
        "canonical_skill": "Snowflake",
        "category": "Data Engineering & Analytics",
        "aliases": ["snowflake"],
    },
    {
        "canonical_skill": "Databricks",
        "category": "Data Engineering & Analytics",
        "aliases": ["databricks"],
    },
    {
        "canonical_skill": "BigQuery",
        "category": "Data Engineering & Analytics",
        "aliases": ["bigquery", "google bigquery"],
    },
    {
        "canonical_skill": "Amazon Redshift",
        "category": "Data Engineering & Analytics",
        "aliases": ["redshift", "amazon redshift"],
    },
    {
        "canonical_skill": "Apache Flink",
        "category": "Data Engineering & Analytics",
        "aliases": ["flink", "apache flink"],
    },
    {
        "canonical_skill": "Apache Iceberg",
        "category": "Data Engineering & Analytics",
        "aliases": ["iceberg", "apache iceberg"],
    },
    {
        "canonical_skill": "Delta Lake",
        "category": "Data Engineering & Analytics",
        "aliases": ["delta lake", "apache hudi"],
    },
    {
        "canonical_skill": "AWS Glue / Athena",
        "category": "Data Engineering & Analytics",
        "aliases": ["aws glue", "amazon athena", "aws athena", "apache hive"],
    },
    {
        "canonical_skill": "AWS Kinesis / PubSub",
        "category": "Data Engineering & Analytics",
        "aliases": ["kinesis", "aws kinesis", "google pub/sub", "pubsub"],
    },
    {
        "canonical_skill": "Apache Beam",
        "category": "Data Engineering & Analytics",
        "aliases": ["apache beam", "google dataflow"],
    },
    {
        "canonical_skill": "Parquet",
        "category": "Data Engineering & Analytics",
        "aliases": ["parquet", "apache arrow", "pyarrow"],
    },
    {
        "canonical_skill": "Pandas",
        "category": "Data Engineering & Analytics",
        "aliases": ["pandas"],
    },
    {
        "canonical_skill": "Polars",
        "category": "Data Engineering & Analytics",
        "aliases": ["polars"],
    },
    {"canonical_skill": "NumPy", "category": "Data Engineering & Analytics", "aliases": ["numpy"]},
    {
        "canonical_skill": "SciPy",
        "category": "Data Engineering & Analytics",
        "aliases": ["scipy", "statsmodels"],
    },
    {
        "canonical_skill": "Jupyter",
        "category": "Data Engineering & Analytics",
        "aliases": ["jupyter", "jupyterlab"],
    },
    {
        "canonical_skill": "Dagster",
        "category": "Data Engineering & Analytics",
        "aliases": ["dagster"],
    },
    {
        "canonical_skill": "Prefect",
        "category": "Data Engineering & Analytics",
        "aliases": ["prefect"],
    },
    {
        "canonical_skill": "Tableau",
        "category": "Data Engineering & Analytics",
        "aliases": ["tableau"],
    },
    {
        "canonical_skill": "Power BI",
        "category": "Data Engineering & Analytics",
        "aliases": ["power bi", "powerbi", "microsoft power bi"],
    },
    {
        "canonical_skill": "Looker",
        "category": "Data Engineering & Analytics",
        "aliases": ["looker", "lookml", "google looker analytics"],
    },
    {
        "canonical_skill": "Apache Superset",
        "category": "Data Engineering & Analytics",
        "aliases": ["superset", "apache superset", "metabase"],
    },
    {
        "canonical_skill": "ETL/ELT",
        "category": "Data Engineering & Analytics",
        "aliases": ["etl", "elt", "data pipelines", "data warehousing", "data modeling"],
    },
    {
        "canonical_skill": "Fivetran",
        "category": "Data Engineering & Analytics",
        "aliases": ["fivetran"],
    },
    {
        "canonical_skill": "Airbyte / dlt",
        "category": "Data Engineering & Analytics",
        "aliases": ["airbyte", "dlthub"],
    },
    {
        "canonical_skill": "Great Expectations",
        "category": "Data Engineering & Analytics",
        "aliases": ["great expectations", "data quality"],
    },
    {
        "canonical_skill": "Trino",
        "category": "Data Engineering & Analytics",
        "aliases": ["trino", "presto"],
    },
    {
        "canonical_skill": "Alteryx",
        "category": "Data Engineering & Analytics",
        "aliases": ["alteryx", "alteryx software"],
    },
    # Databases & Storage
    {
        "canonical_skill": "PostgreSQL",
        "category": "Databases & Storage",
        "aliases": ["postgresql", "postgres", "pgvector"],
    },
    {
        "canonical_skill": "MySQL",
        "category": "Databases & Storage",
        "aliases": ["mysql", "mariadb"],
    },
    {
        "canonical_skill": "Microsoft SQL Server",
        "category": "Databases & Storage",
        "aliases": ["microsoft sql server", "mssql"],
    },
    {
        "canonical_skill": "Oracle Database",
        "category": "Databases & Storage",
        "aliases": ["oracle database", "oracle db"],
    },
    {
        "canonical_skill": "MongoDB",
        "category": "Databases & Storage",
        "aliases": ["mongodb", "nosql"],
    },
    {"canonical_skill": "Redis", "category": "Databases & Storage", "aliases": ["redis", "valkey"]},
    {
        "canonical_skill": "Elasticsearch",
        "category": "Databases & Storage",
        "aliases": ["elasticsearch", "opensearch"],
    },
    {"canonical_skill": "ClickHouse", "category": "Databases & Storage", "aliases": ["clickhouse"]},
    {
        "canonical_skill": "Apache Cassandra",
        "category": "Databases & Storage",
        "aliases": ["cassandra", "scylla", "scylladb"],
    },
    {"canonical_skill": "DynamoDB", "category": "Databases & Storage", "aliases": ["dynamodb"]},
    {
        "canonical_skill": "CockroachDB",
        "category": "Databases & Storage",
        "aliases": ["cockroachdb"],
    },
    {
        "canonical_skill": "TimescaleDB / InfluxDB",
        "category": "Databases & Storage",
        "aliases": ["timescaledb", "influxdb"],
    },
    {"canonical_skill": "Memcached", "category": "Databases & Storage", "aliases": ["memcached"]},
    {
        "canonical_skill": "SQLite",
        "category": "Databases & Storage",
        "aliases": ["sqlite", "libsql", "turso"],
    },
    {"canonical_skill": "Pinecone", "category": "Databases & Storage", "aliases": ["pinecone"]},
    {"canonical_skill": "Qdrant", "category": "Databases & Storage", "aliases": ["qdrant"]},
    {
        "canonical_skill": "Weaviate / Milvus",
        "category": "Databases & Storage",
        "aliases": ["weaviate", "milvus", "chromadb", "vector database"],
    },
    {
        "canonical_skill": "Neo4j",
        "category": "Databases & Storage",
        "aliases": ["neo4j", "graph database"],
    },
    {"canonical_skill": "Supabase", "category": "Databases & Storage", "aliases": ["supabase"]},
    {
        "canonical_skill": "Firebase",
        "category": "Databases & Storage",
        "aliases": ["firebase", "firestore"],
    },
    # Cloud & DevOps
    {
        "canonical_skill": "AWS",
        "category": "Cloud & DevOps",
        "aliases": ["aws", "amazon web services", "ec2", "s3", "ecs"],
    },
    {
        "canonical_skill": "AWS Lambda",
        "category": "Cloud & DevOps",
        "aliases": ["aws lambda", "serverless"],
    },
    {
        "canonical_skill": "GCP",
        "category": "Cloud & DevOps",
        "aliases": ["gcp", "google cloud", "google cloud platform", "gke"],
    },
    {
        "canonical_skill": "Azure",
        "category": "Cloud & DevOps",
        "aliases": ["azure", "microsoft azure", "aks"],
    },
    {
        "canonical_skill": "Docker",
        "category": "Cloud & DevOps",
        "aliases": ["docker", "containers", "containerization", "docker compose"],
    },
    {
        "canonical_skill": "Kubernetes",
        "category": "Cloud & DevOps",
        "aliases": ["kubernetes", "k8s"],
    },
    {"canonical_skill": "Helm", "category": "Cloud & DevOps", "aliases": ["helm"]},
    {
        "canonical_skill": "ArgoCD",
        "category": "Cloud & DevOps",
        "aliases": ["argo cd", "argocd", "gitops"],
    },
    {
        "canonical_skill": "Terraform",
        "category": "Cloud & DevOps",
        "aliases": ["terraform", "opentofu", "infrastructure as code", "iac", "ibm terraform"],
    },
    {
        "canonical_skill": "Pulumi / CDK",
        "category": "Cloud & DevOps",
        "aliases": ["pulumi", "aws cdk", "cloudformation"],
    },
    {
        "canonical_skill": "Linux",
        "category": "Cloud & DevOps",
        "aliases": ["linux", "ubuntu", "unix"],
    },
    {
        "canonical_skill": "Git",
        "category": "Cloud & DevOps",
        "aliases": ["git", "github", "gitlab"],
        "context_rule": "git",
    },
    {
        "canonical_skill": "GitHub Actions",
        "category": "Cloud & DevOps",
        "aliases": ["github actions"],
    },
    {
        "canonical_skill": "Jenkins / CircleCI",
        "category": "Cloud & DevOps",
        "aliases": ["jenkins", "jenkins ci", "circleci", "buildkite", "gitlab ci"],
    },
    {
        "canonical_skill": "CI/CD",
        "category": "Cloud & DevOps",
        "aliases": ["ci/cd", "continuous integration", "continuous delivery"],
    },
    {"canonical_skill": "Prometheus", "category": "Cloud & DevOps", "aliases": ["prometheus"]},
    {"canonical_skill": "Grafana", "category": "Cloud & DevOps", "aliases": ["grafana"]},
    {
        "canonical_skill": "OpenTelemetry",
        "category": "Cloud & DevOps",
        "aliases": ["opentelemetry", "otel", "jaeger"],
    },
    {
        "canonical_skill": "Datadog",
        "category": "Cloud & DevOps",
        "aliases": ["datadog", "sentry", "new relic"],
    },
    {
        "canonical_skill": "Splunk / ELK Stack",
        "category": "Cloud & DevOps",
        "aliases": ["splunk", "logstash", "kibana", "fluentd"],
    },
    {
        "canonical_skill": "Nginx",
        "category": "Cloud & DevOps",
        "aliases": ["nginx", "envoy", "traefik", "haproxy"],
    },
    {
        "canonical_skill": "Cloudflare",
        "category": "Cloud & DevOps",
        "aliases": ["cloudflare", "cloudflare workers"],
    },
    {"canonical_skill": "Vercel", "category": "Cloud & DevOps", "aliases": ["vercel"]},
    {"canonical_skill": "Ansible", "category": "Cloud & DevOps", "aliases": ["ansible", "packer"]},
    {
        "canonical_skill": "Istio",
        "category": "Cloud & DevOps",
        "aliases": ["istio", "service mesh"],
    },
    {
        "canonical_skill": "HashiCorp Vault",
        "category": "Cloud & DevOps",
        "aliases": ["hashicorp vault", "consul"],
    },
    # Testing & Security
    {
        "canonical_skill": "Pytest",
        "category": "Testing & Security",
        "aliases": ["pytest", "unittest"],
    },
    {
        "canonical_skill": "Playwright",
        "category": "Testing & Security",
        "aliases": ["playwright", "microsoft playwright"],
    },
    {"canonical_skill": "Cypress", "category": "Testing & Security", "aliases": ["cypress"]},
    {"canonical_skill": "Selenium", "category": "Testing & Security", "aliases": ["selenium"]},
    {
        "canonical_skill": "Jest / Vitest",
        "category": "Testing & Security",
        "aliases": ["jest", "vitest", "react testing library"],
    },
    {"canonical_skill": "JUnit", "category": "Testing & Security", "aliases": ["junit", "testng"]},
    {
        "canonical_skill": "k6 / Locust",
        "category": "Testing & Security",
        "aliases": ["k6", "locust", "jmeter", "apache jmeter"],
    },
    {
        "canonical_skill": "OAuth / OIDC",
        "category": "Testing & Security",
        "aliases": ["oauth", "oauth2", "oidc", "sso", "saml", "jwt"],
    },
    {
        "canonical_skill": "AppSec / IAM",
        "category": "Testing & Security",
        "aliases": [
            "owasp",
            "rbac",
            "iam",
            "cryptography",
            "penetration testing",
            "soc2",
            "snyk",
            "burp suite",
        ],
    },
    {
        "canonical_skill": "TLS / Zero Trust",
        "category": "Testing & Security",
        "aliases": ["zero trust", "mtls", "waf", "siem", "trivy", "sonarqube"],
    },
    {
        "canonical_skill": "TDD / Automated Testing",
        "category": "Testing & Security",
        "aliases": [
            "tdd",
            "test-driven development",
            "unit testing",
            "integration testing",
            "load testing",
        ],
    },
    {
        "canonical_skill": "A/B Testing",
        "category": "Testing & Security",
        "aliases": ["a/b testing", "experimentation", "causal inference"],
    },
    # Practices & Tooling
    {
        "canonical_skill": "System Design",
        "category": "Practices & Tooling",
        "aliases": ["system design", "high availability", "scalability"],
    },
    {
        "canonical_skill": "Event-Driven Architecture",
        "category": "Practices & Tooling",
        "aliases": ["event-driven architecture", "event driven", "domain-driven design"],
    },
    {
        "canonical_skill": "Observability / SRE",
        "category": "Practices & Tooling",
        "aliases": ["observability", "incident response", "slo", "sli"],
    },
    {
        "canonical_skill": "Ruff / Linting",
        "category": "Practices & Tooling",
        "aliases": ["ruff", "mypy", "eslint", "prettier"],
    },
    {
        "canonical_skill": "uv / Poetry",
        "category": "Practices & Tooling",
        "aliases": ["poetry", "uv"],
    },
    {
        "canonical_skill": "Accessibility (a11y)",
        "category": "Practices & Tooling",
        "aliases": ["accessibility", "a11y", "wcag"],
    },
    {"canonical_skill": "Jira", "category": "Practices & Tooling", "aliases": ["jira", "linear"]},
    {
        "canonical_skill": "Agile / Scrum",
        "category": "Practices & Tooling",
        "aliases": ["agile", "scrum"],
    },
]

_ONET_ELEMENT_CATEGORY_MAP = {
    "Object or component oriented development software": "Languages",
    "Web platform development software": "Frontend & Mobile",
    "Application server software": "Backend & APIs",
    "Database management system software": "Databases & Storage",
    "Data base user interface and query software": "Databases & Storage",
    "Analytical or scientific software": "AI / ML & LLM",
    "Business intelligence and data analysis software": "Data Engineering & Analytics",
    "Network monitoring software": "Cloud & DevOps",
    "Network security and virtual private network VPN equipment software": "Testing & Security",
    "Transaction security and virus protection software": "Testing & Security",
    "Cloud-based data access and sharing software": "Cloud & DevOps",
    "Program testing software": "Testing & Security",
    "Configuration management software": "Cloud & DevOps",
}

_EXCLUDE_EXTERNAL = re.compile(
    r"(microsoft (?:word|powerpoint|outlook|office|access|visio|project|teams|"
    r"windows|visual|active|azure|team foundation)|adobe|google docs|spreadsheet|"
    r"email|sap |oracle financials|erp |quickbooks|salesforce|workday|zoom|slack|"
    r"accounting|software$|tools$|framework$|\bchef\b|\bpuppet\b|\bstaf\b|"
    r"\belectronics\b|\bfirmware\b|\(computer programming\)|language$|programming$|"
    r"^analyse |^captioning |^develop |^execute |^install |^manage |^monitor |"
    r"^read |^sell |^teach |^use |^program |^object-oriented|structured query|"
    r"cascading style|hypertext markup|extensible markup|object notation|esri |"
    r"yardi|ibm spss|statacorp|sas jmp|elastic compute cloud|visual studio \.net|"
    r"portswigger|edmodo|engrade|grovo|^lams$|moodle|sakai|schoology|taleo|"
    r"wiziq|litmos|cad for footwear|legislation|heroengine|gamesalad|"
    r"parrot security|^sql server$|^db2$)",
    re.IGNORECASE,
)


def fetch_onet_tech_skills(*, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Download and filter clean O*NET 31.0 Software Skills for 15-xxxx tech roles."""
    owns = client is None
    active = client or httpx.Client(timeout=30.0, follow_redirects=True)
    try:
        resp = active.get(ONET_SOFTWARE_SKILLS_URL)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        seen: dict[str, dict[str, Any]] = {}
        for row in reader:
            soc = (row.get("O*NET-SOC Code") or "").strip()
            if not soc.startswith("15-"):
                continue
            hot = (row.get("Hot Technology") or "").strip().upper() == "Y"
            demand = (row.get("In Demand") or "").strip().upper() == "Y"
            if not (hot or demand):
                continue
            raw_name = (row.get("Workplace Example") or "").strip()
            elem_name = (row.get("Element Name") or "").strip()
            if not raw_name or len(raw_name) > 35 or _EXCLUDE_EXTERNAL.search(raw_name):
                continue
            category = _ONET_ELEMENT_CATEGORY_MAP.get(elem_name)
            if not category:
                continue
            key = raw_name.lower()
            if key not in seen:
                seen[key] = {
                    "canonical_skill": raw_name,
                    "category": category,
                    "aliases": [key],
                    "source": "onet_31.0",
                }
        return list(seen.values())
    finally:
        if owns:
            active.close()


def fetch_esco_ict_skills(
    *, client: httpx.Client | None = None, limit: int = 80
) -> list[dict[str, Any]]:
    """Fetch clean named tool entries from EU ESCO public REST API across ICT queries."""
    owns = client is None
    active = client or httpx.Client(timeout=15.0, follow_redirects=True)
    results: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    queries = (
        ("software programming", "Languages"),
        ("cloud computing", "Cloud & DevOps"),
        ("database management", "Databases & Storage"),
        ("machine learning", "AI / ML & LLM"),
        ("cybersecurity", "Testing & Security"),
    )
    try:
        for query_text, default_cat in queries:
            resp = active.get(
                ESCO_SEARCH_URL,
                params={"type": "skill", "language": "en", "text": query_text, "limit": limit},
            )
            if resp.status_code != 200:
                continue
            embedded = (resp.json().get("_embedded") or {}).get("results") or []
            for item in embedded:
                title = (item.get("title") or "").strip()
                if not (3 <= len(title) <= 24) or title[0].islower():
                    continue
                if _EXCLUDE_EXTERNAL.search(title) or title.lower() in seen_titles:
                    continue
                seen_titles.add(title.lower())
                cat = (
                    "Languages"
                    if title
                    in {
                        "COBOL",
                        "CoffeeScript",
                        "Common Lisp",
                        "Lisp",
                        "ABAP",
                        "VBScript",
                        "Groovy",
                    }
                    else default_cat
                )
                results.append(
                    {
                        "canonical_skill": title,
                        "category": cat,
                        "aliases": [title.lower()],
                        "source": "esco",
                    }
                )
        return results
    except Exception as exc:
        logger.warning("ESCO lookup skipped (%s)", exc)
        return results
    finally:
        if owns:
            active.close()


def build_taxonomy(
    output_path: Path = DEFAULT_TAXONOMY_PATH,
    *,
    include_remote_sources: bool = True,
    max_skills: int = 420,
) -> list[dict[str, Any]]:
    """Combine curated tech skills with clean O*NET 31.0 and ESCO entries."""
    by_lower: dict[str, dict[str, Any]] = {}
    alias_owner: dict[str, str] = {}

    for entry in CURATED_SKILLS:
        key = entry["canonical_skill"].lower()
        record: dict[str, Any] = {
            "canonical_skill": entry["canonical_skill"],
            "category": entry["category"],
            "aliases": list(dict.fromkeys(a.lower() for a in entry["aliases"])),
            "source": "curated_onet_esco",
        }
        if "context_rule" in entry:
            record["context_rule"] = entry["context_rule"]
        by_lower[key] = record
        for alias in record["aliases"]:
            alias_owner[alias] = key

    if include_remote_sources:
        for loader in (fetch_onet_tech_skills, fetch_esco_ict_skills):
            try:
                external_entries = loader()
            except Exception as exc:
                logger.warning("External taxonomy fetch failed (%s)", exc)
                continue
            for item in external_entries:
                if len(by_lower) >= max_skills:
                    break
                key = item["canonical_skill"].lower()
                if key in by_lower or key in alias_owner or len(key) <= 2:
                    continue
                by_lower[key] = item
                for alias in item["aliases"]:
                    alias_owner[alias] = key

    taxonomy = sorted(
        by_lower.values(),
        key=lambda row: (row["category"], row["canonical_skill"].lower()),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(taxonomy, indent=2), encoding="utf-8")
    return taxonomy


def main() -> None:
    """CLI entrypoint to generate config/skills_taxonomy.json."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    taxonomy = build_taxonomy()
    by_cat: dict[str, int] = {}
    for row in taxonomy:
        by_cat[row["category"]] = by_cat.get(row["category"], 0) + 1
    print(f"Built {len(taxonomy)} canonical skills -> {DEFAULT_TAXONOMY_PATH}")
    print("By category:", json.dumps(by_cat, indent=2))


if __name__ == "__main__":
    main()
