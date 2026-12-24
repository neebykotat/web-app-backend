import os
import logging
import asyncio
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI, Depends, HTTPException, status, BackgroundTasks, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.responses import Response, PlainTextResponse
from dotenv import load_dotenv
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, update
from typing import List, Literal
from datetime import timedelta, datetime
from jose import jwt, JWTError

from database import get_db
import app.schemas as schemas
from app.services import get_pet_service
from app.exceptions import (
    PetNotFoundError,
    PetAccessDeniedError,
    PetRestoreError,
    TagNotFoundError,
    DraftLimitExceededError,
    PublishedPetEditError,
    PublishedPetDeleteError,
)
from app.openapi_docs import install_openapi_docs
from app.auth import hash_password, SECRET_KEY, ALGORITHM, verify_password, create_access_token, create_refresh_token, ACCESS_TOKEN_EXPIRE_MINUTES
from app import background_tasks as tasks
from models import User, Pet, Tag, UserRole, Article, ArticleComment

load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup_task = asyncio.create_task(tasks.run_daily_cleanup())

    try:
        yield
    finally:
        cleanup_task.cancel()

        with suppress(asyncio.CancelledError):
            await cleanup_task

app = FastAPI(
    title=os.getenv("APP_NAME", "FluffyHost API"),
    description="Автоматизированная веб-платформа индивидуальной передержки домашних животных на основе услуг догситтеров",
    version="0.2.0",
    lifespan=lifespan
)

raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5500"
)
allowed_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("FluffyHostAPI")

def log_deletion_activity(pet_id: int):
    logger.info(f" [BACKGROUND TASK] Запись питомца с ID {pet_id} была успешно удалена из базы данных.")

async def pet_service_factory(db: AsyncSession = Depends(get_db)):
    return get_pet_service(db)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

async def get_current_user(token: str = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not isinstance(username, str) or not username or payload.get("type") == "refresh":
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalars().first()
    if user is None:
        raise credentials_exception

    return user

def require_role(*allowed_roles: str):
    """Фабрика зависимостей для проверки роли пользователя"""
    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Недостаточно прав. Требуется одна из ролей: {', '.join(allowed_roles)}"
            )
        return current_user
    return role_checker

async def get_current_sitter(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_sitter:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ разрешен только для пользователей с ролью ситтера."
        )
    return current_user


#ПРАКТИЧЕСКАЯ №1
@app.get("/")
def read_root():
    return {"message": "Hello World"}

@app.get("/about")
def read_about():
    return {
        "project": "FluffyHost",
        "description": "Платформа индивидуальной передержки домашних животных на основе услуг догситтеров",
        "team": {
            "name": "FluffyTeam",
            "members": [
                "Борисова Мария (Backend Developer)",
                "Миронов Ярослав (Backend Developer)"
            ]
        }
    }

#ПРАКТИЧЕСКАЯ №2
@app.get("/items/{item_id}")
def read_item(item_id: int):
    return {"item_id": item_id, "status": "found"}

@app.get("/users")
def read_users(name: str | None = None, age: int | None = None):
    return {
        "message": "Фильтрация пользователей",
        "filters": {
            "name": name,
            "age": age
        }
    }

#САМОСТОЯТЕЛЬНАЯ №2
@app.get("/status")
def get_status():
    return {
        "status": "working",
        "application_name": os.getenv("APP_NAME", "FluffyHost API")
    }

class Item(BaseModel):
    name: str
    price: float
    tax: float | None = None

@app.post("/items/")
def create_item(item: Item):
    item_tax = item.tax if item.tax is not None else 0.0
    total_price = item.price + item_tax
    return {
        "item": item,
        "total_price": total_price
    }

#ПРАКТИЧЕСКАЯ №4 (ПЕРЕРАБОТАНА НА СЕРВИСЫ)
@app.get("/pets/", response_model=schemas.PaginatedPetResponse, tags=["Pets"])
async def read_pets(
        page: int = Query(1, ge=1, description="Номер страницы (начиная с 1)"),
        size: int = Query(10, ge=1, le=100, description="Размер страницы"),
        search: str | None = Query(None, description="Поиск по названию и описанию"),
        pet_type: str | None = Query(None, description="Фильтр по виду питомца"),
        owner_id: int | None = Query(None, description="Фильтр по ID владельца"),
        status: str | None = Query(None, description="Фильтр по статусу (draft / published)"),
        created_from: datetime | None = Query(None, description="Начало периода создания (ISO datetime)"),
        created_to: datetime | None = Query(None, description="Конец периода создания (ISO datetime)"),
        sort_by: Literal["created_at", "name"] = Query("created_at", description="Поле сортировки"),
        order: Literal["asc", "desc"] = Query("desc", description="Направление сортировки"),
        service=Depends(pet_service_factory)
):
    return await service.get_pets(
        page=page,
        size=size,
        search=search,
        pet_type=pet_type,
        owner_id=owner_id,
        status=status,
        created_from=created_from,
        created_to=created_to,
        sort_by=sort_by,
        order=order,
    )


@app.get("/pets/cursor", response_model=schemas.CursorPaginatedPetResponse, tags=["Pets"])
async def read_pets_cursor(
        cursor: int | None = Query(None, description="Курсор (ID последнего элемента предыдущей страницы)"),
        size: int = Query(10, ge=1, le=100, description="Размер страницы"),
        owner_id: int | None = Query(None, description="Фильтр по ID владельца"),
        status: str | None = Query(None, description="Фильтр по статусу (draft / published)"),
        search: str | None = Query(None, description="Поиск по названию и описанию"),
        service=Depends(pet_service_factory)
):
    """Cursor-based пагинация списка питомцев по убыванию ID"""
    return await service.get_pets_cursor(
        cursor=cursor,
        size=size,
        owner_id=owner_id,
        status=status,
        search=search,
    )


@app.get("/pets/published", response_model=List[schemas.PetResponse], tags=["Pets"])
async def read_published_pets(
        skip: int = 0,
        limit: int = 10,
        search: str | None = None,
        pet_type: str | None = None,
        service=Depends(pet_service_factory)
):
    """Получение только опубликованных анкет питомцев"""
    return await service.get_published_pets(skip=skip, limit=limit, search=search, pet_type=pet_type)

@app.get("/pets/{pet_id}", response_model=schemas.PetResponse, tags=["Pets"])
async def read_pet(pet_id: int, service=Depends(pet_service_factory)):
    try:
        return await service.get_pet_by_id(pet_id)
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)

@app.post("/pets/", response_model=schemas.PetResponse, status_code=status.HTTP_201_CREATED, tags=["Pets"])
async def create_pet(
        pet: schemas.PetCreate,
        current_user: User = Depends(get_current_user),
        service=Depends(pet_service_factory)):
    try:
        return await service.create_pet(pet, owner_id=current_user.id)
    except DraftLimitExceededError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=e.message)

@app.patch("/pets/{pet_id}/publish", response_model=schemas.PetResponse, tags=["Pets"])
async def publish_pet(
        pet_id: int,
        current_user: User = Depends(get_current_user),
        service=Depends(pet_service_factory)
):
    """Публикация анкеты питомца (перевод из черновика в опубликовано и установка published_at)"""
    try:
        is_admin = current_user.role == UserRole.ADMIN.value
        return await service.publish_pet(pet_id, user_id=current_user.id, is_admin=is_admin)
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)
    except PetAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=e.message)

# ПРАКТИЧЕСКАЯ №5 (ПЕРЕРАБОТАНА НА СЕРВИСЫ)
@app.put("/pets/{pet_id}", response_model=schemas.PetResponse, tags=["Pets"])
async def update_pet(
        pet_id: int,
        pet_data: schemas.PetUpdate,
        current_user: User = Depends(get_current_user),
        service=Depends(pet_service_factory)
):
    try:
        is_admin = current_user.role == UserRole.ADMIN.value
        return await service.update_pet(pet_id, pet_data, user_id=current_user.id, is_admin=is_admin)
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)
    except (PetAccessDeniedError, PublishedPetEditError) as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=e.message)

@app.patch("/pets/{pet_id}", response_model=schemas.PetResponse, tags=["Pets"])
async def partial_update_pet(
        pet_id: int,
        pet_data: schemas.PetPartialUpdate,
        current_user: User = Depends(get_current_user),
        service=Depends(pet_service_factory)
):
    try:
        is_admin = current_user.role == UserRole.ADMIN.value
        return await service.partial_update_pet(pet_id, pet_data, user_id=current_user.id, is_admin=is_admin)
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)
    except (PetAccessDeniedError, PublishedPetEditError) as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=e.message)

@app.delete("/pets/{pet_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Pets"])
async def delete_pet(
        pet_id: int,
        background_tasks: BackgroundTasks = BackgroundTasks(),
        current_user: User = Depends(get_current_user),
        service=Depends(pet_service_factory)
):
    try:
        await service.delete_pet(pet_id, user_id=current_user.id, role=current_user.role)
        background_tasks.add_task(log_deletion_activity, pet_id)
        return None
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)
    except (PetAccessDeniedError, PublishedPetDeleteError) as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=e.message)

@app.post("/pets/{pet_id}/restore", response_model=schemas.PetResponse, tags=["Pets"])
async def restore_pet(
        pet_id: int,
        current_user: User = Depends(require_role(UserRole.ADMIN.value)),
        service=Depends(pet_service_factory)
):
    try:
        return await service.restore_pet(pet_id, role=current_user.role)
    except PetAccessDeniedError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ запрещен. Восстановление удаленных питомцев доступно только администратору."
        )
    except PetRestoreError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)

# ПРАКТИЧЕСКАЯ 6 + САМОСТОЯТЕЛЬНАЯ 6
@app.get("/users/{user_id}/pets", response_model=List[schemas.PetResponse], tags=["Relations"])
async def read_user_pets(user_id: int, service=Depends(pet_service_factory)):
    """Получить всех питомцев конкретного пользователя"""
    return await service.get_user_pets(user_id)


@app.get("/pets/{pet_id}/tags", response_model=List[schemas.TagResponse], tags=["Relations"])
async def read_pet_tags(pet_id: int, service=Depends(pet_service_factory)):
    """Получить теги конкретного питомца"""
    try:
        return await service.get_pet_tags(pet_id)
    except PetNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)


@app.get("/tags/{tag_id}/pets", response_model=List[schemas.PetResponse], tags=["Relations"])
async def read_tag_pets(tag_id: int, service=Depends(pet_service_factory)):
    """Получить всех питомцев с указанным тегом"""
    try:
        return await service.get_pets_by_tag(tag_id)
    except TagNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=e.message)


# ПРАКТИЧЕСКАЯ №7
@app.post(
    "/api/v1/auth/register",
    response_model=schemas.UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Auth"]
)
async def register_user(
        user_data: schemas.UserCreate,
        background_tasks: BackgroundTasks,
        db: AsyncSession = Depends(get_db)
):
    """Регистрация пользователя и отправка приветственного письма."""
    existing_username = await db.execute(
        select(User).where(User.username == user_data.username)
    )

    if existing_username.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь с таким логином уже существует."
        )

    existing_email = await db.execute(
        select(User).where(User.email == user_data.email)
    )

    if existing_email.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь с таким email уже зарегистрирован."
        )

    hashed_pwd = hash_password(user_data.password)

    new_user = User(
        username=user_data.username,
        email=user_data.email,
        hashed_password=hashed_pwd,
        full_name=user_data.full_name,
        phone=user_data.phone,
        is_sitter=user_data.is_sitter
    )

    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    background_tasks.add_task(
        tasks.send_welcome_email,
        new_user.email
    )

    return new_user


@app.post("/api/v1/auth/login", response_model=schemas.Token, tags=["Auth"])
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    """Аутентификация пользователя и выдача JWT-токена)"""
    result = await db.execute(select(User).where(User.username == form_data.username))
    user = result.scalars().first()

    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username, "role": user.role, "is_sitter": user.is_sitter},
        expires_delta=access_token_expires
    )
    refresh_token = create_refresh_token(data={"sub": user.username})

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer"
    }

@app.get("/api/v1/users/me", response_model=schemas.UserResponse, tags=["Auth"])
async def read_users_me(current_user: User = Depends(get_current_user)):
    """Получение информации о текущем авторизованном пользователе"""
    return current_user


class RefreshRequest(BaseModel):
    refresh_token: str


@app.post("/api/v1/auth/refresh", response_model=schemas.Token, tags=["Auth"])
async def refresh_access_token(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    """Получение нового access-токена по валидному refresh-токену"""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Недействительный или просроченный refresh-токен",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(body.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "refresh":
            raise credentials_exception
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalars().first()
    if user is None:
        raise credentials_exception

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username, "role": user.role, "is_sitter": user.is_sitter},
        expires_delta=access_token_expires
    )

    return {
        "access_token": access_token,
        "refresh_token": body.refresh_token,
        "token_type": "bearer"
    }


# ПРАКТИЧЕСКАЯ №13: РОЛИ И ПРАВА ДОСТУПА

@app.get("/users/", response_model=List[schemas.UserResponse], tags=["Admin"], dependencies=[Depends(require_role(UserRole.ADMIN.value))])
async def get_all_users(db: AsyncSession = Depends(get_db)):
    """Просмотр всех пользователей (только для администраторов)"""
    result = await db.execute(select(User).order_by(User.id))
    return list(result.scalars().all())

@app.patch("/users/{user_id}/role", response_model=schemas.UserResponse, tags=["Admin"], dependencies=[Depends(require_role(UserRole.ADMIN.value))])
async def update_user_role(
        user_id: int,
        role_data: schemas.UserRoleUpdate,
        db: AsyncSession = Depends(get_db),
):
    """Изменение роли пользователя (для админов)"""
    result = await db.execute(select(User).where(User.id == user_id))
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Пользователь с ID {user_id} не найден."
        )

    target_user.role = role_data.role.value
    await db.commit()
    await db.refresh(target_user)
    return target_user

@app.get("/admin/stats", response_model=schemas.AdminStatsResponse, tags=["Admin"], dependencies=[Depends(require_role(UserRole.ADMIN.value))])
async def get_admin_stats(db: AsyncSession = Depends(get_db)):
    """Получение статистики системы (только для админов)"""
    total_users = (await db.execute(select(func.count(User.id)))).scalar_one()

    roles_result = await db.execute(select(User.role, func.count(User.id)).group_by(User.role))
    users_by_role = {role: count for role, count in roles_result.all()}

    total_pets = (await db.execute(select(func.count(Pet.id)).where(Pet.is_active == True))).scalar_one()
    draft_pets = (await db.execute(
        select(func.count(Pet.id)).where(Pet.is_active == True, Pet.status == "draft")
    )).scalar_one()
    published_pets = (await db.execute(
        select(func.count(Pet.id)).where(Pet.is_active == True, Pet.status == "published")
    )).scalar_one()
    total_tags = (await db.execute(select(func.count(Tag.id)))).scalar_one()

    return {
        "total_users": total_users,
        "users_by_role": users_by_role,
        "total_pets": total_pets,
        "draft_pets": draft_pets,
        "published_pets": published_pets,
        "total_tags": total_tags,
    }

# ПРАКТИЧЕСКАЯ №15: ФОНОВЫЕ ЗАДАЧИ

@app.post(
    "/articles/",
    response_model=schemas.ArticleResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Articles"]
)
async def create_article(
        article_data: schemas.ArticleCreate,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Создание статьи"""
    article = Article(
        title=article_data.title,
        content=article_data.content,
        author_id=current_user.id
    )

    db.add(article)
    await db.commit()
    await db.refresh(article)

    return article


@app.get(
    "/articles/{article_id}",
    response_model=schemas.ArticleResponse,
    tags=["Articles"]
)
async def read_article(
        article_id: int,
        db: AsyncSession = Depends(get_db)
):
    """Получение статьи с увеличением счётчика просмотров"""
    result = await db.execute(
        update(Article)
        .where(Article.id == article_id)
        .values(views=Article.views + 1)
        .returning(Article)
    )

    article = result.scalar_one_or_none()

    if article is None:
        raise HTTPException(
            status_code=404,
            detail="Статья не найдена."
        )

    await db.commit()

    return article


@app.post(
    "/articles/{article_id}/report",
    response_model=schemas.ReportTaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Reports"]
)
async def create_article_report(
        article_id: int,
        background_tasks: BackgroundTasks,
        db: AsyncSession = Depends(get_db)
):
    """Запуск фоновой генерации отчёта"""
    article = await db.get(Article, article_id)

    if article is None:
        raise HTTPException(
            status_code=404,
            detail="Статья не найдена."
        )

    task_id = tasks.create_report_task()

    background_tasks.add_task(
        tasks.generate_report,
        article.id,
        task_id,
        article.views
    )

    return {
        "task_id": task_id,
        "status": "pending"
    }


@app.get(
    "/report/{task_id}/status",
    response_model=schemas.ReportTaskResponse,
    tags=["Reports"]
)
def read_report_status(task_id: str, request: Request):
    """Проверка статуса генерации отчёта"""
    task_status = tasks.get_report_status(task_id)

    if task_status is None:
        raise HTTPException(
            status_code=404,
            detail="Задача не найдена."
        )

    report_url = None

    if task_status == "completed":
        report_url = str(
            request.url_for("download_report", task_id=task_id)
        )

    return {
        "task_id": task_id,
        "status": task_status,
        "report_url": report_url
    }


@app.get(
    "/report/{task_id}/download",
    response_class=PlainTextResponse,
    tags=["Reports"],
)
def download_report(task_id: str):
    """Скачивание готового отчёта"""
    content = tasks.read_report(task_id)

    if content is None:
        raise HTTPException(
            status_code=404,
            detail="Отчёт ещё не готов или был удалён."
        )

    return Response(
        content=content,
        media_type="text/plain",
        headers={
            "Content-Disposition":
                f'attachment; filename="report_{task_id}.txt"'
        }
    )


# САМОСТОЯТЕЛЬНАЯ №15

@app.post(
    "/articles/{article_id}/comments",
    response_model=schemas.ArticleCommentResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Articles"]
)
async def create_article_comment(
        article_id: int,
        comment_data: schemas.ArticleCommentCreate,
        background_tasks: BackgroundTasks,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Создание комментария и уведомление автора статьи"""
    article = await db.get(Article, article_id)

    if article is None:
        raise HTTPException(
            status_code=404,
            detail="Статья не найдена."
        )

    author = await db.get(User, article.author_id)

    comment = ArticleComment(
        article_id=article.id,
        author_id=current_user.id,
        text=comment_data.text
    )

    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    if author is not None and author.id != current_user.id:
        background_tasks.add_task(
            tasks.send_comment_notification,
            author.email,
            article.id
        )

    return comment

install_openapi_docs(app)