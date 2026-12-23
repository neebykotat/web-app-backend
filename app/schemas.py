import re
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator, field_validator
from typing import Optional, List, Literal
from datetime import datetime
from models import PetStatus, UserRole

#Схемы тегов
class TagBase(BaseModel):
    name: str


class TagCreate(TagBase):
    pass


class TagResponse(TagBase):
    id: int

    model_config = ConfigDict(from_attributes=True)

FORBIDDEN_WORDS = {"спам", "реклама", "дурак", "мат", "плохоеслово"}

def check_forbidden_words(value: Optional[str]) -> Optional[str]:
    if value is None:
        return value
    lower_val = value.lower()
    for word in FORBIDDEN_WORDS:
        if word in lower_val:
            raise ValueError(f"Текст содержит запрещённое слово: '{word}'")
    return value

#Схемы питомцев
class PetBase(BaseModel):
    name: str
    type: str
    breed: Optional[str] = None
    age: int
    description: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name_profanity(cls, v: str) -> str:
        return check_forbidden_words(v)


class PetCreate(PetBase):
    tags: Optional[List[str]] = []


class PetOwnerBrief(BaseModel):
    id: int
    username: str
    full_name: str

    model_config = ConfigDict(from_attributes=True)


class PetResponse(PetBase):
    id: int
    owner_id: int
    owner: Optional[PetOwnerBrief] = None
    status: PetStatus
    created_at: Optional[datetime] = None
    published_at: Optional[datetime] = None
    tags: List[TagResponse] = []

    model_config = ConfigDict(from_attributes=True)


class PaginatedPetResponse(BaseModel):
    items: List[PetResponse]
    total: int
    page: int
    size: int
    pages: int
    has_next: bool
    has_prev: bool


class CursorPaginatedPetResponse(BaseModel):
    items: List[PetResponse]
    next_cursor: Optional[int] = None
    has_more: bool
    size: int


class PetUpdate(BaseModel):
    name: str
    type: str
    breed: Optional[str] = None
    age: int
    description: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_name_profanity(cls, v: str) -> str:
        return check_forbidden_words(v)


class PetPartialUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    breed: Optional[str] = None
    age: Optional[int] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None

    @field_validator("name")
    @classmethod
    def validate_name_profanity(cls, v: Optional[str]) -> Optional[str]:
        return check_forbidden_words(v)

# Схемы пользователей
class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=100, description="Уникальный логин пользователя")
    email: EmailStr = Field(..., description="Электронная почта")
    password: str = Field(..., min_length=6, description="Пароль")
    password_confirm: str = Field(..., description="Подтверждение пароля")
    full_name: str = Field(..., max_length=255, description="ФИО пользователя")
    phone: Optional[str] = Field(None, max_length=50, description="Телефон для связи")
    is_sitter: bool = Field(False, description="Флаг роли ситтера (по умолчанию клиент)")

    @model_validator(mode='after')
    def validate_passwords(self) -> 'UserCreate':
        if self.password != self.password_confirm:
            raise ValueError("Пароли не совпадают")

        pwd = self.password
        if not re.search(r"[A-Z]", pwd):
            raise ValueError("Пароль должен содержать хотя бы одну заглавную букву (A-Z)")
        if not re.search(r"\d", pwd):
            raise ValueError("Пароль должен содержать хотя бы одну цифру (0-9)")
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", pwd):
            raise ValueError("Пароль должен содержать хотя бы один специальный символ (!@#$%^&*...)")

        return self

class UserResponse(BaseModel):
    id: int
    username: str
    email: EmailStr
    full_name: str
    phone: Optional[str] = None
    is_sitter: bool
    role: UserRole

    model_config = ConfigDict(from_attributes=True)

class Token(BaseModel):
    access_token: str
    token_type: str
    refresh_token: str

class UserRoleUpdate(BaseModel):
    role: UserRole

class AdminStatsResponse(BaseModel):
    total_users: int
    users_by_role: dict[str, int]
    total_pets: int
    draft_pets: int
    published_pets: int
    total_tags: int


# ПРАКТИЧЕСКАЯ №15

class ArticleCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1)


class ArticleResponse(ArticleCreate):
    id: int
    author_id: int
    views: int

    model_config = ConfigDict(from_attributes=True)


class ArticleCommentCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class ArticleCommentResponse(ArticleCommentCreate):
    id: int
    article_id: int
    author_id: int

    model_config = ConfigDict(from_attributes=True)


class ReportTaskResponse(BaseModel):
    task_id: str
    status: Literal["pending", "processing", "completed", "failed"]
    report_url: Optional[str] = None