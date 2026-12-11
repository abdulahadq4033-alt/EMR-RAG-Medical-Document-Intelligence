# Local Model Setup (LLM, Embeddings, Reranker & OCR)

This system runs all AI models locally without paid cloud inference APIs.

---

## 1. Local LLM Runtime (Ollama / MedGemma 2 E4B)

### Using Ollama (Default)
1. Install Ollama for your OS and start the server (`http://127.0.0.1:11434`):
   ```powershell
   ollama serve
   ```
2. Pull the model configured in `.env` (`.env.example` sets `LLM_MODEL_ID=medgemma2:e4b-q4_K_M`):
   ```powershell
   ollama pull medgemma2:e4b-q4_K_M
   ```
3. Verify the model is available via the backend health check (`GET /api/v1/ai/health`), which probes Ollama `/api/tags` and `/api/ps`.

### Hardware & 4 GB VRAM Tuning
- `LLM_NUM_CTX=4096` and `LLM_MAX_CONTEXT_CHARS=4500` in `.env.example` bound memory consumption on 16 GB RAM / 4 GB VRAM machines.
- If full GPU offload fails on 4 GB VRAM, set `LLM_NUM_GPU=10` (partial offload) or `LLM_NUM_GPU=0` (CPU-only) in `.env`.
- When `LLM_NUM_GPU` is unset, `OllamaModelGateway` automatically retries once with `num_gpu=0` if Ollama returns a CUDA/runner crash.
- Keep `LLM_MODEL_VERIFIED=false` until you complete independent runtime, license, and hardware validation.

### Using an OpenAI-Compatible Local Server (vLLM / llama.cpp)
Set in `.env`:
```env
LLM_PROVIDER=openai_compatible
LLM_RUNTIME=openai_compatible
LLM_BASE_URL=http://127.0.0.1:8080
LLM_MODEL_ID=your-local-model-id
# LLM_API_KEY=optional-local-key
```

---

## 2. Local Embedding Model (`sentence-transformers`)

Because `EMBEDDING_LOCAL_FILES_ONLY=true` prevents unexpected network downloads at query or worker time, cache the configured model locally once before running offline:

```powershell
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
```
*(Or `'BAAI/bge-small-en-v1.5'` if using the `config.py` default without overriding `EMBEDDING_MODEL_ID` in `.env`.)*

If you change `EMBEDDING_MODEL_ID` or `EMBEDDING_DIMENSION` after indexing documents, rebuild the ChromaDB collection:
```powershell
cd backend
..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --reset
```

---

## 3. Optional Cross-Encoder Reranker

`RERANKER_ENABLED` defaults to `false`. To enable it:
1. Pre-cache the model locally (`RERANKER_LOCAL_FILES_ONLY=true`):
   ```powershell
   .\.venv\Scripts\python.exe -c "from sentence_transformers import CrossEncoder; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"
   ```
2. Set `RERANKER_ENABLED=true` in `.env` (runs on CPU via `RERANKER_DEVICE=cpu`).

---

## 4. Tesseract OCR Binary (For Scanned PDFs)

`pytesseract` is only a Python wrapper and does not include the Tesseract engine:
1. Install Tesseract OCR (on Windows, default installer places it at `C:\Program Files\Tesseract-OCR\tesseract.exe`, which `resolve_tesseract_executable()` automatically checks alongside `PATH`).
2. Optionally set `TESSERACT_CMD` in `.env` if installed in a custom path.
3. Verify readiness in Python:
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -c "from app.processing.ocr.tesseract_ocr import check_tesseract_availability; print(check_tesseract_availability())"
   ```
