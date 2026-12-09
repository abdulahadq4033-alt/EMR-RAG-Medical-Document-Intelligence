# Development Setup

1. Install a supported Python version and create a virtual environment.
2. Install backend requirements from the repository's `requirements.txt`.
3. Install Node.js and frontend dependencies.
4. Install Docker Desktop/Compose if using containerized infrastructure.
5. Install the Tesseract executable separately if OCR is enabled; `pytesseract` alone is not Tesseract.
6. Copy `.env.example` to a local `.env` and fill local-only credentials.
7. Start PostgreSQL, Redis, MinIO and ChromaDB using the approved Compose file.
8. Apply Alembic migrations.
9. Run backend tests and start FastAPI.
10. Start the frontend.

Exact commands must be updated to match the actual repository and operating system. Never commit `.env`, model weights or uploaded documents.
