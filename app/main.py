from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.ai.decision import ModelDecision
from app.ai.profiles import (
    BindingUpdate, ConnectionResult, ModelProfile, ProfileUpdate, SeatBinding, check_connection,
)
from app.config import ROOT, Settings, load_settings
from app.db.games import Game, GameStore
from app.db.profiles import ProfileStore
from app.engine.decision import RandomDecision
from app.engine.game import GameEngine
from app.engine.types import STANDARD_9

STATIC_DIR = ROOT / "static"


class GameStart(BaseModel):
    ai_mode: Literal["random", "model"]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    store = GameStore(settings.db_path)
    profiles = ProfileStore(settings.db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        store.initialize()
        profiles.import_default(settings.ai)
        yield

    application = FastAPI(title="AI 狼人杀斗蛐蛐", lifespan=lifespan)
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> Response:
        if not request.url.path.startswith("/api/model-profiles"):
            return await request_validation_exception_handler(request, error)
        detail = [{key: issue[key] for key in ("loc", "msg", "type")} for issue in error.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/health", summary="健康检查")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/api/games", status_code=status.HTTP_201_CREATED, summary="创建空对局或同步跑局")
    def create_game(response: Response, start: GameStart | None = None) -> Game:
        if start is None:
            game = store.create_game(STANDARD_9)
        else:
            engine = GameEngine(STANDARD_9)
            if start.ai_mode == "model":
                engine.run(ModelDecision(profiles.bound_profiles(sum(STANDARD_9.roles.values()))))
            else:
                engine.run(RandomDecision())
            game = store.save_game(engine)
        response.headers["Location"] = f"/api/games/{game.id}"
        return game

    @application.get("/api/games/{id}", summary="查询对局")
    def get_game(id: str) -> Game:
        game = store.get_game(id)
        if game is None:
            raise HTTPException(status_code=404, detail="对局不存在")
        return game

    @application.get("/api/model-profiles", summary="列出模型档案")
    def list_profiles() -> list[ModelProfile]:
        return profiles.list_profiles()

    @application.post("/api/model-profiles", status_code=status.HTTP_201_CREATED, summary="新建模型档案")
    def create_profile(profile: ModelProfile, response: Response) -> ModelProfile:
        if not profiles.create_profile(profile):
            raise HTTPException(status_code=409, detail="档案 ID 已存在")
        response.headers["Location"] = f"/api/model-profiles/{quote(profile.id, safe='')}"
        return profile

    @application.get("/api/model-profiles/{id}", summary="查看模型档案")
    def get_profile(id: str) -> ModelProfile:
        profile = profiles.get_profile(id)
        if profile is None:
            raise HTTPException(status_code=404, detail="模型档案不存在")
        return profile

    @application.put("/api/model-profiles/{id}", summary="更新模型档案")
    def update_profile(id: str, changes: ProfileUpdate) -> ModelProfile:
        if changes.id is not None and changes.id != id:
            raise HTTPException(status_code=422, detail="不能修改档案 ID")
        profile = profiles.update_profile(id, changes)
        if profile is None:
            raise HTTPException(status_code=404, detail="模型档案不存在")
        return profile

    @application.delete(
        "/api/model-profiles/{id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除模型档案并解绑座位",
    )
    def delete_profile(id: str) -> Response:
        if not profiles.delete_profile(id):
            raise HTTPException(status_code=404, detail="模型档案不存在")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.post("/api/model-profiles/{id}/test", summary="测试模型服务连通性")
    async def test_profile(profile: Annotated[ModelProfile, Depends(get_profile)]) -> ConnectionResult:
        return await check_connection(profile)

    @application.get("/api/seat-bindings", summary="列出全部座位绑定")
    def list_bindings() -> list[SeatBinding]:
        return profiles.list_bindings()

    @application.put("/api/seat-bindings/{seat}", summary="设置或清除座位绑定")
    def set_binding(seat: Annotated[int, Path(ge=1, le=12)], changes: BindingUpdate) -> SeatBinding:
        binding = profiles.set_binding(seat, changes)
        if binding is None:
            raise HTTPException(status_code=404, detail="模型档案不存在")
        return binding

    return application


app = create_app()
