from typing import Generic, Literal, Optional, TypeVar, Union
from pydantic import BaseModel

T = TypeVar("T")


class Response(BaseModel, Generic[T]):
    success: Literal[True, False] = True
    msg: Optional[str]
    code: int = 200
    data: Optional[T]

    @staticmethod
    def ok(data: Optional[T] = None, msg: Optional[str] = None) -> "Response[T]":
        return Response(success=True, msg=msg, code=200, data=data)

    @staticmethod
    def fail(code: int = 500, msg: Optional[str] = None) -> "Response[T]":
        return Response(success=False, msg=msg, code=code, data=None)
