
from typing import Any


class AppException(RuntimeError):
    """基础应用异常类，继承RuntimeError"""

    def __init__(
            self,
            code: int = 400,
            msg: str = "应用发生错误请稍后尝试",
            data: Any = None,
    ):
        """构造函数，完成错误数据初始化"""
        self.code = code
        self.msg = msg
        self.data = data
        super().__init__()


class BadRequestError(AppException):
    """客户端请求错误"""

    def __init__(self, msg: str = "客户端请求错误，请检查后重试"):
        super().__init__(code=400, msg=msg)


class ForbiddenError(AppException):
    """资源访问被拒绝"""

    def __init__(self, msg: str = "无权访问该资源"):
        super().__init__(code=403, msg=msg)


class ConflictError(AppException):
    """资源状态冲突"""

    def __init__(self, msg: str = "当前资源状态冲突，请稍后重试"):
        super().__init__(code=409, msg=msg)


class NotFoundError(AppException):
    """资源未找到错误"""

    def __init__(self, msg: str = "资源未找到，请核实后重试"):
        super().__init__(code=404, msg=msg)


class ValidationError(AppException):
    """数据校验错误"""

    def __init__(self, msg: str = "请求参数数据校验错误，请核实后重试"):
        super().__init__(code=422, msg=msg)


class TooManusRequestsError(AppException):
    """请求过多错误（触发限流）"""

    def __init__(self, msg: str = "请求过多，触发限流，请稍后重试"):
        super().__init__(code=429, msg=msg)


class ServerRequestsError(AppException):
    """服务器异常错误"""

    def __init__(self, msg: str = "服务器出现异常请稍后重试"):
        super().__init__(code=500, msg=msg)
