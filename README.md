# EMR-RAG-Medical-Document-Intelligence
An AI-powered Electronic Medical Records (EMR) intelligence system using RAG, medical document processing, OCR, and MedGemma to summarize patient records, retrieve clinical information, extract structured data, and identify inconsistencies with source-grounded citations.

## Commands
pip install -r requirements.txt





## Folder structure

emr-intelligence/
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── layouts/
│   │   ├── hooks/
│   │   ├── services/
│   │   ├── context/
│   │   └── types/
│   └── package.json
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   └── dependencies/
│   │   │
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   └── logging.py
│   │   │
│   │   ├── database/
│   │   │   ├── connection.py
│   │   │   ├── base.py
│   │   │   └── migrations/
│   │   │
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   │
│   │   ├── modules/
│   │   │   ├── patients/
│   │   │   ├── staff/
│   │   │   ├── encounters/
│   │   │   ├── prescriptions/
│   │   │   ├── laboratory/
│   │   │   ├── documents/
│   │   │   └── audit/
│   │   │
│   │   ├── processing/
│   │   │   ├── pdf/
│   │   │   ├── ocr/
│   │   │   ├── classification/
│   │   │   ├── extraction/
│   │   │   └── chunking/
│   │   │
│   │   ├── rag/
│   │   │   ├── embeddings/
│   │   │   ├── retrieval/
│   │   │   ├── reranking/
│   │   │   ├── context/
│   │   │   ├── generation/
│   │   │   └── validation/
│   │   │
│   │   ├── ai/
│   │   │   ├── gateway/
│   │   │   ├── providers/
│   │   │   ├── prompts/
│   │   │   └── evaluation/
│   │   │
│   │   └── workers/
│   │
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
│
├── infrastructure/
│   ├── docker-compose.yml
│   ├── nginx/
│   ├── postgres/
│   ├── redis/
│   ├── minio/
│   └── monitoring/
│
├── docs/
│   ├── requirements.md
│   ├── architecture.md
│   ├── database-design.md
│   ├── api-specification.md
│   ├── rag-pipeline.md
│   ├── security.md
│   ├── implementation-plan.md
│   └── testing-strategy.md
│
├── .env.example
├── .gitignore
└── README.md

