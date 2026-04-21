import uuid
from pydantic import (
    BaseModel,
    EmailStr,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)
from pydantic_core import PydanticCustomError


class UserRegisterSchema(BaseModel):
    name: str = Field(..., description="用户名")
    email: EmailStr = Field(..., description="邮箱")
    password: str = Field(..., description="密码")

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: object) -> str:
        if not isinstance(value, str):
            raise PydanticCustomError("string_type", "用户名不是有效的字符串")
        if len(value) < 2 or len(value) > 10:
            raise PydanticCustomError("string_too_short", "用户名长度必须为2-10位")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value: EmailStr) -> str:
        try:
            TypeAdapter(EmailStr).validate_python(value)
            return value
        except ValidationError:
            raise PydanticCustomError("email_type", "邮箱格式不正确")

    @field_validator("password", mode="before")
    @classmethod
    def validate_password(cls, value: object) -> str:
        if not isinstance(value, str):
            raise PydanticCustomError("string_type", "密码不是有效的字符串")
        if len(value) < 8 or len(value) > 20:
            raise PydanticCustomError("string_too_short", "密码长度必须为8-20位")
        return value


class UserLoginSchema(BaseModel):
    email: EmailStr = Field(..., description="邮箱")
    password: str = Field(..., description="密码")


class UserProfileSchema(BaseModel):
    id: uuid.UUID
    name: str
    email: EmailStr
    email_verified: bool
    image: str | None


class UserAuthSchema(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfileSchema
