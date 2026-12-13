import io
from pathlib import Path
import shutil
import zipfile

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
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
    description: str = ""
    category: str = ""
    access: str = ""


@router.get("", response_model=list[PluginInfo])
async def get_plugins(request: Request) -> list[PluginInfo]:
    manager = request.app.state.plugin_manager
    return [PluginInfo(**item) for item in manager.list_plugins()]


@router.post("/upload")
async def upload_plugin_zip(
    request: Request,
    file: UploadFile = File(...),
) -> dict:
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только .zip архивы",
        )

    raw = await file.read()
    manager = request.app.state.plugin_manager
    plugins_dir = Path(manager.plugins_dir)
    plugin_folder_name = Path(file.filename).stem
    target_dir = plugins_dir / plugin_folder_name

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if not n.startswith("__MACOSX")]
            if not any(n.endswith("manifest.json") for n in names):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="В архиве отсутствует manifest.json",
                )
            top_dirs = {n.split("/")[0] for n in names if "/" in n}
            extract_root = plugins_dir if len(top_dirs) == 1 else target_dir
            extract_root.mkdir(parents=True, exist_ok=True)
            zf.extractall(extract_root)
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Повреждённый .zip архив",
        ) from exc

    await manager.load_plugins()
    await manager.start_all()
    return {"status": "uploaded", "plugins": manager.list_plugins()}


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


@router.delete("/{name}")
async def delete_plugin(name: str, request: Request) -> dict[str, str]:
    manager = request.app.state.plugin_manager
    await manager.stop_plugin(name)
    plugin_dir = Path(manager.plugins_dir) / name
    if plugin_dir.is_dir():
        shutil.rmtree(plugin_dir, ignore_errors=True)
    await manager.load_plugins()
    await manager.start_all()
    return {"status": "deleted"}
