from pathlib import Path

# Automatically identify the directory containing this Python file
ROOT = Path(__file__).resolve().parent

# Complete project structure
STRUCTURE = [
    # Frontend
    "frontend/src/components",
    "frontend/src/pages",
    "frontend/src/layouts",
    "frontend/src/hooks",
    "frontend/src/services",
    "frontend/src/context",
    "frontend/src/types",
    "frontend/public",

    # Backend core
    "backend/app/api/routes",
    "backend/app/api/dependencies",
    "backend/app/core",
    "backend/app/database/migrations",
    "backend/app/models",
    "backend/app/schemas",
    "backend/app/repositories",
    "backend/app/services",

    # EMR modules
    "backend/app/modules/patients",
    "backend/app/modules/staff",
    "backend/app/modules/departments",
    "backend/app/modules/appointments",
    "backend/app/modules/encounters",
    "backend/app/modules/diagnoses",
    "backend/app/modules/prescriptions",
    "backend/app/modules/laboratory",
    "backend/app/modules/admissions",
    "backend/app/modules/documents",
    "backend/app/modules/summaries",
    "backend/app/modules/audit",

    # Document processing
    "backend/app/processing/pdf",
    "backend/app/processing/ocr",
    "backend/app/processing/classification",
    "backend/app/processing/extraction",
    "backend/app/processing/chunking",

    # RAG engine
    "backend/app/rag/embeddings",
    "backend/app/rag/retrieval",
    "backend/app/rag/reranking",
    "backend/app/rag/context",
    "backend/app/rag/generation",
    "backend/app/rag/validation",

    # AI infrastructure
    "backend/app/ai/gateway",
    "backend/app/ai/providers",
    "backend/app/ai/prompts",
    "backend/app/ai/evaluation",

    # Guardrails
    "backend/app/guardrails/input",
    "backend/app/guardrails/output",
    "backend/app/guardrails/document",

    # Background workers
    "backend/app/workers",

    # Backend tests
    "backend/tests/unit",
    "backend/tests/integration",
    "backend/tests/api",
    "backend/tests/security",
    "backend/tests/rag",
    "backend/tests/fixtures",

    # Infrastructure
    "infrastructure/nginx",
    "infrastructure/postgres",
    "infrastructure/redis",
    "infrastructure/minio",
    "infrastructure/monitoring/prometheus",
    "infrastructure/monitoring/grafana",

    # Documentation
    "docs/architecture",
    "docs/database",
    "docs/api",
    "docs/rag",
    "docs/security",
    "docs/implementation",

    # Development and evaluation data
    "data/synthetic_patients",
    "data/sample_documents",
    "data/evaluation",
    "scripts",
]

# Important files
FILES = [
    "README.md",
    ".gitignore",
    ".env.example",
    "docker-compose.yml",

    "frontend/package.json",
    "frontend/tsconfig.json",
    "frontend/vite.config.ts",

    "backend/requirements.txt",
    "backend/Dockerfile",
    "backend/app/__init__.py",
    "backend/app/main.py",
    "backend/app/core/__init__.py",
    "backend/app/core/config.py",
    "backend/app/core/security.py",
    "backend/app/core/logging.py",
    "backend/app/database/__init__.py",
    "backend/app/database/connection.py",
    "backend/app/database/base.py",
    "backend/app/workers/celery_app.py",

    "infrastructure/nginx/nginx.conf",
    "infrastructure/monitoring/prometheus/prometheus.yml",

    "docs/01_PROJECT_REQUIREMENTS.md",
    "docs/02_SYSTEM_ARCHITECTURE.md",
    "docs/03_DATABASE_DESIGN.md",
    "docs/04_API_SPECIFICATION.md",
    "docs/05_DOCUMENT_PROCESSING_PIPELINE.md",
    "docs/06_RAG_ENGINE_DESIGN.md",
    "docs/07_GUARDRAIL_ARCHITECTURE.md",
    "docs/08_SECURITY_ARCHITECTURE.md",
    "docs/09_FRONTEND_DESIGN.md",
    "docs/10_TESTING_AND_EVALUATION.md",
    "docs/11_DEPLOYMENT_AND_INFRASTRUCTURE.md",
    "docs/12_IMPLEMENTATION_ROADMAP.md",
    "docs/13_ANTIGRAVITY_TASK_PROMPTS.md",
]


def create_project_structure():
    ROOT.mkdir(parents=True, exist_ok=True)

    for directory in STRUCTURE:
        (ROOT / directory).mkdir(parents=True, exist_ok=True)

    for file in FILES:
        file_path = ROOT / file
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Do not overwrite existing files
        file_path.touch(exist_ok=True)

    print(f"\nProject structure created at: {ROOT.resolve()}")
    print("\nComplete directory tree:\n")

    print_tree(ROOT)


def print_tree(directory: Path, prefix: str = ""):
    entries = sorted(
        directory.iterdir(),
        key=lambda path: (path.is_file(), path.name.lower())
    )

    for index, entry in enumerate(entries):
        is_last = index == len(entries) - 1
        connector = "└── " if is_last else "├── "

        print(prefix + connector + entry.name)

        if entry.is_dir():
            extension = "    " if is_last else "│   "
            print_tree(entry, prefix + extension)


if __name__ == "__main__":
    create_project_structure()
