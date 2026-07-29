"""统一响应模型与错误码模块。

提供标准化的 API 响应格式和预定义错误码，
确保所有接口返回一致的响应结构。
"""
from __future__ import annotations

from typing import Any, Dict, Generic, List, Optional, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ErrorCode:
    """预定义错误码常量。"""

    # 成功
    SUCCESS = 0

    # 通用错误 (1xxx)
    UNKNOWN_ERROR = 1000
    INTERNAL_ERROR = 1001
    SERVICE_UNAVAILABLE = 1002
    EXTERNAL_API_ERROR = 1003

    # 参数错误 (2xxx)
    BAD_REQUEST = 2000
    INVALID_PARAMS = 2001
    MISSING_PARAM = 2002
    INVALID_FILE = 2003
    FILE_TOO_LARGE = 2004

    # 鉴权错误 (3xxx)
    UNAUTHORIZED = 3000
    FORBIDDEN = 3001

    # 资源错误 (4xxx)
    NOT_FOUND = 4000
    ALREADY_EXISTS = 4001
    DUPLICATE_ENTRY = 4002

    # 数据库错误 (5xxx)
    DATABASE_ERROR = 5000
    QUERY_FAILED = 5001

    # 业务逻辑错误 (6xxx)
    INVALID_STATUS = 6000
    OPERATION_FAILED = 6001
    JOB_IN_PROGRESS = 6002
    PIPELINE_CONFLICT = 6003

    # 映射表错误 (7xxx)
    MAPPING_NOT_FOUND = 7000
    MAPPING_DUPLICATE = 7001

    # 错误码到 HTTP 状态码的映射
    HTTP_STATUS_MAP: Dict[int, int] = {
        0: 200,
        1000: 500,
        1001: 500,
        1002: 503,
        1003: 502,
        2000: 400,
        2001: 400,
        2002: 400,
        2003: 400,
        2004: 413,
        3000: 401,
        3001: 403,
        4000: 404,
        4001: 409,
        4002: 409,
        5000: 500,
        5001: 500,
        6000: 409,
        6001: 500,
        6002: 409,
        6003: 409,
        7000: 404,
        7001: 409,
    }

    # 错误码到消息模板的映射
    MESSAGE_MAP: Dict[int, str] = {
        0: "操作成功",
        1000: "未知错误",
        1001: "服务器内部错误",
        1002: "服务暂不可用",
        1003: "外部 API 调用失败",
        2000: "请求参数错误",
        2001: "参数校验失败",
        2002: "缺少必要参数",
        2003: "文件格式无效",
        2004: "文件大小超限",
        3000: "未授权访问",
        3001: "无操作权限",
        4000: "资源不存在",
        4001: "资源已存在",
        4002: "重复记录",
        5000: "数据库操作失败",
        5001: "数据库查询失败",
        6000: "状态无效",
        6001: "操作执行失败",
        6002: "任务正在处理中",
        6003: "管道冲突",
        7000: "映射项不存在",
        7001: "映射项已存在",
    }

    @classmethod
    def get_http_status(cls, code: int) -> int:
        """获取错误码对应的 HTTP 状态码。"""
        return cls.HTTP_STATUS_MAP.get(code, 500)

    @classmethod
    def get_message(cls, code: int) -> str:
        """获取错误码对应的默认消息。"""
        return cls.MESSAGE_MAP.get(code, "未知错误")


class ResponseModel(BaseModel, Generic[T]):
    """统一响应模型。"""

    code: int = ErrorCode.SUCCESS
    message: str = "操作成功"
    data: Optional[T] = None

    class Config:
        json_encoders = {
            # 确保 datetime 对象可序列化
            object: lambda v: str(v) if hasattr(v, "isoformat") else v,
        }

    @classmethod
    def success(cls, data: T = None, message: str = "操作成功") -> "ResponseModel[T]":
        """创建成功响应。"""
        return cls(code=ErrorCode.SUCCESS, message=message, data=data)

    @classmethod
    def error(cls, code: int = ErrorCode.UNKNOWN_ERROR, message: str = None, data: T = None) -> "ResponseModel[T]":
        """创建错误响应。"""
        if message is None:
            message = ErrorCode.get_message(code)
        return cls(code=code, message=message, data=data)


def ok(data: Any = None, message: str = "操作成功") -> Dict[str, Any]:
    """便捷函数：返回成功响应字典。"""
    return {"code": ErrorCode.SUCCESS, "message": message, "data": data}


def fail(code: int = ErrorCode.UNKNOWN_ERROR, message: str = None, data: Any = None) -> Dict[str, Any]:
    """便捷函数：返回错误响应字典。"""
    if message is None:
        message = ErrorCode.get_message(code)
    return {"code": code, "message": message, "data": data}
