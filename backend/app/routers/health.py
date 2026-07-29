"""健康检查路由."""
from fastapi import APIRouter

router = APIRouter(tags=["health"])

@router.get("/api/health", summary="健康检查", response_description="返回服务运行状态", responses={500: {"description": "服务异常"}})
async def health_check():
    """检查 API 服务是否正常运行。"""
    return {"status": "ok"}
