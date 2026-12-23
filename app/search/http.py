"""Admin-only operations. No SQLite transaction or connection spans a network await."""
import asyncio

from fastapi import Request
from app import auth
from app.api import models as m
from app.errors import Problem
from .remote import Remote
from .service import SearchService
from .settings import ModelSettings, stored


def install(app, bind, DB, transaction, directory, transport):
    settings = ModelSettings(directory)
    service = SearchService(Remote(transport), settings)
    app.state.search = service

    def context(request, limit):
        with transaction(False) as db:
            actor = auth.session_actor(db, request)
            if not actor:
                raise Problem(401, "login_required")
            limit.check(request.client.host)
            return actor, *stored(db)

    def recheck(request, actor):
        with transaction(False) as db:
            if auth.session_actor(db, request) != actor:
                raise Problem(401, "login_required")

    @bind("search")
    async def search(request: Request, body: m.Search):
        actor, config, encrypted = await asyncio.to_thread(context, request, service.limit)
        result = await service.candidates(body, config, encrypted)
        await asyncio.to_thread(recheck, request, actor)
        service.remember(actor, result)
        return result

    @bind("capture")
    def capture(lib: DB, body: m.Capture):
        return service.capture(lib, body)

    @bind("readModel")
    def read_model(lib: DB):
        return settings.public(lib.db)

    @bind("setModel")
    def set_model(lib: DB, body: m.ModelWrite):
        settings.configure(lib.db, body)

    @bind("testModel")
    async def test_model(request: Request):
        actor, config, encrypted = await asyncio.to_thread(context, request, service.connections)
        result = await service.model(config, encrypted).test()
        await asyncio.to_thread(recheck, request, actor)
        return result

    @bind("modelNames")
    async def names(request: Request):
        actor, config, encrypted = await asyncio.to_thread(context, request, service.connections)
        result = await service.model(config, encrypted).names()
        await asyncio.to_thread(recheck, request, actor)
        return result

