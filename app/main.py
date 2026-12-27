"""RecipeInk HTTP application factory. Importing this module never touches data."""
import hmac
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Path as PathParam, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app import __version__, auth
from app.api import models as m
from app import batch, offline
from app.api.routes import M13_OPERATIONS, catalogue
from app.api.spec import openapi
from app.db.library import Library
from app.db.keywords import Keywords
from app.db.schema import connect, migrate
from app.domain.catalog import Slot
from app.domain.recipe import Recipe, RecipeRef, Source
from app.errors import Problem
from app.display import http as display, pull
from app import maintenance
from app.search import http as search

WEB = Path(__file__).with_name("web")
ID = Annotated[int, PathParam(gt=0, le=9223372036854775807)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=9223372036854775807)]
KeyQuery = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


def failure(status, code, path=""):
    return JSONResponse(status_code=status, content=m.Error(
        code=code, message_key="errors." + code, path=path, retryable=status in (429, 503, 504)
    ).model_dump())


def create_app(directory: Path | None = None, *, search_transport=None):
    directory = Path(directory or os.environ.get("RECIPEINK_DATA", "data"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "recipeink.db"
    migrate(path)
    with closing(connect(path)) as conn:
        configured = conn.execute("SELECT credential_hash IS NOT NULL FROM settings").fetchone()[0]
    initial_token = auth.setup_digest(directory, configured)
    attempts = auth.Attempts()
    app = FastAPI(title=f"RecipeInk {__version__}", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    catalog = {op.name: op for op in catalogue()}
    enabled = []
    app.state.keywords = Keywords()

    @app.middleware("http")
    async def protect(request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if (request.headers.get("sec-fetch-site") == "cross-site"
                    or (origin and origin != str(request.base_url).rstrip("/"))
                    or (not origin and request.headers.get("x-recipeink") != "1")):
                return failure(403, "origin")
            length = request.headers.get("content-length", "0")
            upload = request.url.path == "/api/restore/preview"
            ceiling = maintenance.MAX_UPLOAD if upload else 1_048_576
            if ("transfer-encoding" in request.headers or not length.isdecimal()
                    or len(length) > 9 or int(length) > ceiling):
                return failure(422, "too_large")
            expected = "application/zip" if upload else "application/json"
            if int(length) and request.headers.get("content-type", "").split(";")[0] != expected:
                return failure(422, "json_required")
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(Problem)
    async def public_error(request, error):
        return failure(error.status, error.code, error.path)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        loc = error.errors()[0]["loc"]
        return failure(422, "invalid", ".".join(str(x) for x in loc)[:200])

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return failure(error.status_code, "not_found" if error.status_code == 404 else "invalid")

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, error):
        if isinstance(error, sqlite3.IntegrityError):
            return failure(409, "referenced")
        return failure(503, "database")

    @contextmanager
    def transaction(write):
        with closing(connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def library(request: Request):
        operation = catalog[request.scope["route"].operation_id]
        write = operation.method != "GET" and operation.name not in {
            "localize", "mergeDictionary", "previewPack", "buildPack"}
        with transaction(write or operation.name == "deleteImpact") as db:
            actor = auth.session_actor(db, request)
            if operation.access == "admin" and not actor:
                raise Problem(401, "login_required")
            yield Library(db, actor)

    DB = Annotated[Library, Depends(library, scope="function")]

    def bind(name):
        op = catalog[name]
        enabled.append(op)
        return app.api_route(op.path, methods=[op.method], operation_id=name,
                             status_code=201 if op.created else 200 if op.result else 204,
                             response_model_exclude_defaults=name in {"buildPack", "getPack"},
                             response_model=None if isinstance(op.result, str) else op.result)

    @bind("health")
    def health(response: Response):
        try:
            with closing(connect(path)) as db:
                ready = db.execute("SELECT count(*) FROM settings").fetchone()[0] == 1
        except sqlite3.Error:
            ready = False
        if not ready:
            response.status_code = 503
        return m.Health(ready=ready)

    def credential():
        with closing(connect(path)) as db:
            return db.execute("SELECT credential_hash FROM settings").fetchone()[0]

    @bind("setup")
    def setup(request: Request, response: Response, body: m.Login):
        nonlocal initial_token
        host = request.client.host
        attempts.check(host)
        expected = initial_token
        if expected is None or credential():
            raise Problem(409, "configured")
        supplied = auth.digest(request.headers.get("x-setup-token", ""))
        if not hmac.compare_digest(supplied, expected):
            raise Problem(403, "setup_token")
        hashed = auth.password_hash(body.password.get_secret_value())
        with transaction(True) as db:
            if not db.execute("UPDATE settings SET credential_hash=? WHERE credential_hash IS NULL",
                              (hashed,)).rowcount:
                raise Problem(409, "configured")
            auth.start_session(db, request, response)
        initial_token = None
        (directory / "setup-token").unlink(missing_ok=True)
        attempts.reset(host)
        return m.Identity(role="admin", initialized=True)

    @bind("login")
    def login(request: Request, response: Response, body: m.Login):
        host = request.client.host
        attempts.check(host)
        old = credential()
        auth.verify(body.password.get_secret_value(), old)
        with transaction(True) as db:
            if db.execute("SELECT credential_hash FROM settings").fetchone()[0] != old:
                raise Problem(401, "invalid_credentials")
            auth.start_session(db, request, response)
        attempts.reset(host)
        return m.Identity(role="admin", initialized=True)

    @bind("identity")
    def identity(lib: DB):
        return m.Identity(role="admin" if lib.actor else "guest",
                          initialized=bool(lib.scalar("SELECT credential_hash IS NOT NULL FROM settings")))

    @bind("logout")
    def logout(lib: DB, response: Response):
        lib.db.execute("DELETE FROM sessions WHERE token_digest=?", (lib.actor,))
        response.delete_cookie(auth.COOKIE)

    @bind("changePassword")
    def change_password(request: Request, response: Response, body: m.PasswordChange):
        with transaction(False) as db:
            if not auth.session_actor(db, request):
                raise Problem(401, "login_required")
        attempts.check(request.client.host)
        old = credential()
        auth.verify(body.current.get_secret_value(), old)
        new = auth.password_hash(body.new.get_secret_value())
        with transaction(True) as db:
            if not auth.session_actor(db, request) or not db.execute(
                    "UPDATE settings SET credential_hash=? WHERE credential_hash=?", (new, old)).rowcount:
                raise Problem(401, "login_required")
            db.execute("DELETE FROM sessions")
        attempts.reset(request.client.host)
        response.delete_cookie(auth.COOKIE)

    @bind("listRecipes")
    def recipes(lib: DB, offset: Offset = 0, limit: Limit = 25, q: Annotated[str, Query(max_length=200)] = "",
                category: KeyQuery = None, tag: KeyQuery = None,
                origin: Literal["manual", "import", "public_api", "llm", "builtin", "pack"] | None = None,
                favorite: bool | None = None):
        return lib.find(offset, limit, q, category, tag, origin, favorite, keywords=app.state.keywords)

    @bind("createRecipe")
    def create(lib: DB, body: Recipe):
        return lib.create(body.model_copy(update={"source": Source(origin="manual")}))

    @bind("importRecipe")
    def import_recipe(lib: DB, body: m.Share):
        return lib.import_share(body)

    @bind("getRecipe")
    def read(lib: DB, id: ID):
        return lib.current(id)

    @bind("editRecipe")
    def edit(lib: DB, id: ID, body: m.Edit):
        return lib.append(id, body.expected_version, doc=body.doc)

    @bind("deleteImpact")
    def impact(lib: DB, id: ID):
        return lib.deletion(id)

    @bind("deleteRecipe")
    def delete(lib: DB, id: ID, expected_version: Annotated[int, Query(gt=0, le=9223372036854775807)],
               preview_id: Annotated[str, Query(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]):
        lib.deletion(id, expected_version, preview_id)

    @bind("copyRecipe")
    def copy(lib: DB, id: ID, body: m.Copy):
        doc = lib.version(RecipeRef(recipe_id=id, version=body.version)).doc
        return lib.create(doc.model_copy(update={"name": body.name}))

    @bind("getPreferences")
    def preferences(lib: DB, id: ID):
        return lib.preferences(id)

    @bind("setPreferences")
    def save_preferences(lib: DB, id: ID, body: m.Preferences):
        lib.put_preferences(id, body)

    @bind("listHistory")
    def history(lib: DB, id: ID, offset: Offset = 0, limit: Limit = 25):
        return lib.history(id, offset, limit)

    @bind("historyDetail")
    def previous(lib: DB, id: ID, n: ID):
        return lib.version(RecipeRef(recipe_id=id, version=n))

    @bind("restoreRecipe")
    def restore(lib: DB, id: ID, n: ID, body: m.Expected):
        return lib.append(id, body.expected_version, restore=n)

    @bind("getLimit")
    def get_limit(lib: DB):
        return m.HistoryLimit(keep=lib.retention())

    @bind("setLimit")
    def put_limit(lib: DB, body: m.SetHistoryLimit):
        lib.change_limit(body)

    @bind("cleanupPreview")
    def preview(lib: DB, body: m.Cleanup):
        return lib.cleanup(body)

    @bind("cleanupOnce")
    def cleanup(lib: DB, body: m.CleanupConfirm):
        lib.cleanup(body, body.preview_id)

    @bind("listSlots")
    def slots(lib: DB, offset: Offset = 0, limit: Limit = 25):
        rows = lib.db.execute("SELECT definition FROM slot_defs ORDER BY rowid LIMIT ? OFFSET ?", (limit, offset))
        return dict(items=[Slot.model_validate_json(r[0]) for r in rows],
                    total=lib.scalar("SELECT count(*) FROM slot_defs"), offset=offset)

    @bind("tags")
    def tags(lib: DB):
        rules = {}
        for row in lib.db.execute("SELECT required_tags,slot_key FROM tag_slots ORDER BY priority"):
            rules.setdefault(row[0], []).append(row[1])
        return m.TagMap(tags=[json.loads(r[0]) for r in lib.db.execute("SELECT definition FROM tags ORDER BY rowid")],
                        rules=[dict(all_of=json.loads(k), suggest=v) for k, v in rules.items()])

    @bind("addSlot")
    def new_slot(lib: DB, body: Slot):
        lib.add_slot(body)
        return body

    @bind("setAlias")
    def alias(lib: DB, body: m.Alias):
        lib.db.execute("""INSERT INTO ingredient_aliases VALUES(?,?,?,?) ON CONFLICT(alias,spec)
            DO UPDATE SET ingredient_key=excluded.ingredient_key,default_unit=excluded.default_unit""",
            (body.alias, body.spec, body.ingredient_key, body.default_unit))

    @bind("exportRecipe")
    def export(lib: DB, id: ID, response: Response):
        response.headers["Content-Disposition"] = f'attachment; filename="recipe-{id}.json"'
        return lib.export(lib.current(id))

    @bind("exportVersion")
    def export_version(lib: DB, id: ID, n: ID, response: Response):
        response.headers["Content-Disposition"] = f'attachment; filename="recipe-{id}-v{n}.json"'
        return lib.export(lib.version(RecipeRef(recipe_id=id, version=n)))

    @bind("usage")
    def usage(lib: DB):
        return m.Usage(recipes=lib.scalar("SELECT count(*) FROM recipes"),
                       collections=lib.scalar("SELECT count(*) FROM collections"),
                       old_versions=lib.scalar("SELECT count(*) FROM recipe_versions") -
                                    lib.scalar("SELECT count(*) FROM recipes"),
                       db_bytes=lib.scalar("PRAGMA page_count") * lib.scalar("PRAGMA page_size"),
                       cache_bytes=app.state.previews.usage())

    batch.install(bind, DB)
    offline.install(bind, DB)
    display.install(app, bind, DB, transaction)
    pull.install(app, bind, DB)
    maintenance.install(app, bind, DB, transaction, directory, usage)
    search.install(app, bind, DB, transaction, directory, search_transport)

    if {op.name for op in enabled} != M13_OPERATIONS:
        raise RuntimeError("Mismatch between M13 operation catalogue and application")

    @app.get("/openapi.json", include_in_schema=False)
    def specification():
        return openapi(catalogue(), release="M13")

    app.mount("/assets", StaticFiles(directory=WEB), name="web")

    @app.get("/simulator", include_in_schema=False)
    def simulator():
        return FileResponse(WEB / "simulator.html")

    @app.get("/")
    @app.get("/recipe/{id}")
    @app.get("/recipe/{id}/edit")
    @app.get("/recipe/{id}/history")
    @app.get("/new")
    @app.get("/settings")
    @app.get("/display")
    @app.get("/search")
    @app.get("/login")
    def browser():
        return FileResponse(WEB / "index.html")

    return app
