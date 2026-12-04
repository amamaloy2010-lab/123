from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.security import require_worker_auth

router = APIRouter(
    prefix="/api/plugins",
    tags=["plugins"],
    dependencies=[Depends(require_worker_auth)],
)


class PluginInfo(BaseModel):
    name: str
    version: str
    status: str


@router.get("", response_model=list[PluginInfo])
async def get_plugins(request: Request) -> list[PluginInfo]:
    manager = request.app.state.plugin_manager
    return [PluginInfo(**item) for item in manager.list_plugins()]


@router.post("/{name}/start", response_model=PluginInfo)
async def start_plugin(name: str, request: Request) -> PluginInfo:
    manager = request.app.state.plugin_manager
    result = await manager.start_plugin(name)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin '{name}' not found",
        )
    return PluginInfo(**result)


@router.post("/{name}/stop", response_model=PluginInfo)
async def stop_plugin(name: str, request: Request) -> PluginInfo:
    manager = request.app.state.plugin_manager
    result = await manager.stop_plugin(name)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin '{name}' not found",
        )
    return PluginInfo(**result)
