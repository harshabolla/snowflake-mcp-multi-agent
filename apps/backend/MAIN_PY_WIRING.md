# Wiring `documents.py` into the FastAPI app

In `apps/backend/app/main.py`, find where the other routers are included
(alongside `chat.py`, `health.py`, `memory.py`, `providers.py`) and add:

```python
from app.api import documents

app.include_router(documents.router)
```

That's it — no other backend changes needed. The new endpoints:

- `POST   /api/documents/upload` — multipart upload (file + domain + product + version form fields)
- `GET    /api/documents` — list all ingested documents
- `DELETE /api/documents/{document_id}` — remove a document

## requirements.txt addition (only if you want PDF upload support)
```
pypdf>=4.0.0
```
`.md` and `.txt` uploads work with zero new dependencies beyond what the
RAG ingestion patch already added (`chromadb`).
