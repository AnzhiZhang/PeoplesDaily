# People's Daily

Follow `docs/architecture.md` and keep the implementation simple.

## Structure

- `backend/`: Python backend; API, database, services, channels, storage and tasks.
- `frontend/`: Web interface.
- `migrations/`: Alembic database migrations.
- `tests/`: Backend tests grouped by responsibility.
- `docs/`: Architecture, design and development documentation.

## Stack

- Backend: FastAPI, SQLAlchemy, Alembic, PostgreSQL and APScheduler.
- Frontend: React, TypeScript, Vite and Ant Design.
- Content and delivery: OpenAI-compatible APIs, Pillow, PyMuPDF, OSS, email,
  Telegram and X.
