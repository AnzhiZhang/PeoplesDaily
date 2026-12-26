import logging
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from backend.api import accounts, admin, auth, issues
from backend.api.dependencies import session
from backend.config import Config, load_environment
from backend.db.session import create_database
from backend.exceptions import AccountError

logger = logging.getLogger(__name__)


def create_app(database_url=None, cdn_url=None, public_url=None):
    load_environment()
    public_url = public_url or os.environ.get(
        'SITE_ORIGIN', 'http://localhost:8000'
    )
    site = urlsplit(public_url)
    if (
        site.scheme not in ('http', 'https')
        or not site.netloc
        or site.username
        or site.password
        or site.query
        or site.fragment
        or site.path not in ('', '/')
    ):
        raise ValueError('SITE_ORIGIN must be an HTTP(S) origin without a path')
    public_url = public_url.rstrip('/')
    if cdn_url and (
        urlsplit(cdn_url).scheme != 'https' or not urlsplit(cdn_url).netloc
    ):
        raise ValueError('Public file address must be an HTTPS URL')
    config = Config.load()
    engine, sessions = create_database(database_url)

    @asynccontextmanager
    async def lifespan(app):
        from backend.tasks.worker import Worker

        worker = Worker(engine, sessions)
        app.state.worker = worker
        try:
            worker.start()
            yield
        finally:
            worker.close()
            engine.dispose()

    attempts = {}
    app = FastAPI(title='人民日报数字存档', lifespan=lifespan)
    app.state.engine = engine
    app.state.sessions = sessions
    app.state.turnstile = config.turnstile

    @app.middleware('http')
    async def check_origin(request, call_next):
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('origin')
            if request.headers.get('x-archive-request') != '1' or (
                origin and origin != public_url.rstrip('/')
            ):
                return JSONResponse({'detail': 'Invalid request origin'}, 403)
        if request.url.path.startswith('/api/auth/'):
            now = time.monotonic()
            key = request.client.host if request.client else 'unknown'
            if key not in attempts and len(attempts) >= 4096:
                attempts.pop(next(iter(attempts)))
            recent = attempts.setdefault(key, deque())
            while recent and recent[0] < now - 600:
                recent.popleft()
            if len(recent) >= 20:
                return JSONResponse({'detail': '账号请求过多，请稍后重试'}, 429)
            recent.append(now)
        response = await call_next(request)
        if request.url.path.startswith(
            ('/api/auth/', '/api/me', '/api/admin/')
        ):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/api/health')
    def health(database=Depends(session)):
        database.execute(select(1))
        worker = getattr(app.state, 'worker', None)
        if worker is not None and hasattr(worker, 'lock_lost'):
            if (
                worker.stop.is_set()
                or worker.lock_lost.is_set()
                or worker.thread is None
                or not worker.thread.is_alive()
            ):
                return JSONResponse({'status': 'worker unavailable'}, 503)
        return {'status': 'ok'}

    app.state.public_url = public_url
    app.state.cdn_url = cdn_url
    for router in (auth.router, accounts.router, issues.router, admin.router):
        app.include_router(router)

    @app.exception_handler(AccountError)
    async def account_error(request, error):
        return JSONResponse({'detail': str(error)}, status_code=400)

    distribution = Path(__file__).resolve().parents[1] / 'frontend' / 'dist'
    if distribution.is_dir():
        app.mount(
            '/assets',
            StaticFiles(directory=distribution / 'assets'),
            name='assets',
        )

        @app.get('/{path:path}', include_in_schema=False)
        def frontend(path: str):
            if path == 'api' or path.startswith('api/'):
                raise HTTPException(404)
            return FileResponse(distribution / 'index.html')

    return app
