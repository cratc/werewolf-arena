from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import ROOT, Settings, load_settings
from app.db.games import Game, GameStore
from app.engine.types import STANDARD_9

STATIC_DIR = ROOT / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    store = GameStore((settings or load_settings()).db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        store.initialize()
        yield

    application = FastAPI(title="AI 狼人杀斗蛐蛐", lifespan=lifespan)
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/health", summary="健康检查")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/api/games", status_code=status.HTTP_201_CREATED, summary="创建空对局")
    def create_game(response: Response) -> Game:
        game = store.create_game(STANDARD_9)
        response.headers["Location"] = f"/api/games/{game.id}"
        return game

    @application.get("/api/games/{id}", summary="查询对局")
    def get_game(id: str) -> Game:
        game = store.get_game(id)
        if game is None:
            raise HTTPException(status_code=404, detail="对局不存在")
        return game

    return application


app = create_app()
