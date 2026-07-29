"""自定义异常类模块。

定义业务相关的异常类型，配合统一响应模块使用。
"""
from __future__ import annotations

from typing import Any, Optional

from app.core.response import ErrorCode


class AppException(Exception):
    """业务异常基类。

    属性:
        code: 错误码
        message: 错误描述
        data: 附加数据
    """

    def __init__(self, code: int = ErrorCode.UNKNOWN_ERROR, message: str = None, data: Any = None):
        self.code = code
        self.message = message or ErrorCode.get_message(code)
        self.data = data
        super().__init__(self.message)


class NotFoundError(AppException):
    """资源不存在异常。"""

    def __init__(self, message: str = None, data: Any = None):
        super().__init__(code=ErrorCode.NOT_FOUND, message=message, data=data)


class BadRequestError(AppException):
    """请求参数错误异常。"""

    def __init__(self, message: str = None, data: Any = None):
        super().__init__(code=ErrorCode.BAD_REQUEST, message=message, data=data)


class DatabaseError(AppException):
    """数据库操作异常。"""

    def __init__(self, message: str = None, data: Any = None):
        super().__init__(code=ErrorCode.DATABASE_ERROR, message=message, data=data)


class DuplicateError(AppException):
    """重复记录异常。"""

    def __init__(self, message: str = None, data: Any = None):
        super().__init__(code=ErrorCode.DUPLICATE_ENTRY, message=message, data=data)


class BusinessError(AppException):
    """业务逻辑异常。"""

    def __init__(self, code: int = ErrorCode.OPERATION_FAILED, message: str = None, data: Any = None):
        super().__init__(code=code, message=message, data=data)


class ExternalAPIError(AppException):
    """外部 API 调用异常。"""

    def __init__(self, message: str = None, data: Any = None):
        super().__init__(code=ErrorCode.EXTERNAL_API_ERROR, message=message, data=data)
