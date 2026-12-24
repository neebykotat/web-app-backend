import math
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import func, or_, asc, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload, joinedload
import models
import app.schemas as schemas
from app.exceptions import (
    PetNotFoundError,
    PetAccessDeniedError,
    PetRestoreError,
    TagNotFoundError,
    DraftLimitExceededError,
    PublishedPetEditError,
    PublishedPetDeleteError,
)

MAX_DRAFTS_PER_USER = 10

class PetService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def _get_or_create_tags(self, tag_names: List[str]) -> List[models.Tag]:
        """Вспомогательный метод для автоматического создания тегов, если их нет в БД"""
        tags = []
        for name in tag_names:
            name_stripped = name.strip()
            result = await self.session.execute(select(models.Tag).where(models.Tag.name == name_stripped))
            tag = result.scalar_one_or_none()
            if not tag:
                tag = models.Tag(name=name_stripped)
                self.session.add(tag)
                await self.session.flush()
            tags.append(tag)
        return tags

    def _apply_pet_filters(
            self,
            query,
            search: Optional[str] = None,
            pet_type: Optional[str] = None,
            owner_id: Optional[int] = None,
            status: Optional[str] = None,
            created_from: Optional[datetime] = None,
            created_to: Optional[datetime] = None,
    ):
        if search:
            dialect = self.session.bind.dialect.name if self.session.bind else "sqlite"
            if dialect == "postgresql":
                ts_vector = func.to_tsvector(
                    "russian",
                    func.coalesce(models.Pet.name, "") + " " + func.coalesce(models.Pet.description, "")
                )
                ts_query = func.plainto_tsquery("russian", search)
                query = query.where(
                    or_(
                        ts_vector.op("@@")(ts_query),
                        models.Pet.name.ilike(f"%{search}%"),
                    )
                )
            else:
                query = query.where(
                    or_(
                        models.Pet.name.ilike(f"%{search}%"),
                        models.Pet.description.ilike(f"%{search}%"),
                    )
                )
        if pet_type:
            query = query.where(models.Pet.type == pet_type)
        if owner_id is not None:
            query = query.where(models.Pet.owner_id == owner_id)
        if status:
            query = query.where(models.Pet.status == status)
        if created_from is not None:
            query = query.where(models.Pet.created_at >= created_from)
        if created_to is not None:
            query = query.where(models.Pet.created_at <= created_to)
        return query

    async def get_pets(
            self,
            page: int = 1,
            size: int = 10,
            search: Optional[str] = None,
            pet_type: Optional[str] = None,
            owner_id: Optional[int] = None,
            status: Optional[str] = None,
            created_from: Optional[datetime] = None,
            created_to: Optional[datetime] = None,
            sort_by: str = "created_at",
            order: str = "desc",
    ) -> dict:
        count_query = select(func.count(models.Pet.id)).where(models.Pet.is_active == True)
        count_query = self._apply_pet_filters(
            count_query,
            search=search,
            pet_type=pet_type,
            owner_id=owner_id,
            status=status,
            created_from=created_from,
            created_to=created_to,
        )
        total = (await self.session.execute(count_query)).scalar_one()

        items_query = (
            select(models.Pet)
            .where(models.Pet.is_active == True)
            .options(
                joinedload(models.Pet.owner),
                selectinload(models.Pet.tags),
            )
        )
        items_query = self._apply_pet_filters(
            items_query,
            search=search,
            pet_type=pet_type,
            owner_id=owner_id,
            status=status,
            created_from=created_from,
            created_to=created_to,
        )

        sort_column = models.Pet.name if sort_by == "name" else models.Pet.created_at
        order_fn = asc if order.lower() == "asc" else desc
        items_query = items_query.order_by(order_fn(sort_column), order_fn(models.Pet.id))

        offset = (page - 1) * size
        items_query = items_query.offset(offset).limit(size)

        result = await self.session.execute(items_query)
        items = list(result.unique().scalars().all())

        pages = math.ceil(total / size) if total > 0 else 0
        return {
            "items": items,
            "total": total,
            "page": page,
            "size": size,
            "pages": pages,
            "has_next": page < pages,
            "has_prev": page > 1 and pages > 0,
        }

    async def get_pets_cursor(
            self,
            cursor: Optional[int] = None,
            size: int = 10,
            owner_id: Optional[int] = None,
            status: Optional[str] = None,
            search: Optional[str] = None,
    ) -> dict:
        """Cursor-based пагинация (по убыванию ID)"""
        query = (
            select(models.Pet)
            .where(models.Pet.is_active == True)
            .options(
                joinedload(models.Pet.owner),
                selectinload(models.Pet.tags),
            )
        )
        query = self._apply_pet_filters(query, search=search, owner_id=owner_id, status=status)

        if cursor is not None:
            query = query.where(models.Pet.id < cursor)

        query = query.order_by(desc(models.Pet.id)).limit(size + 1)
        result = await self.session.execute(query)
        rows = list(result.unique().scalars().all())

        has_more = len(rows) > size
        items = rows[:size]
        next_cursor = items[-1].id if has_more and items else None

        return {
            "items": items,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "size": size,
        }

    async def _get_pet_with_owner(self, pet_id: int, only_active: bool = True) -> Optional[models.Pet]:
        conditions = [models.Pet.id == pet_id]
        if only_active:
            conditions.append(models.Pet.is_active == True)
        result = await self.session.execute(
            select(models.Pet)
            .where(*conditions)
            .options(
                joinedload(models.Pet.owner),
                selectinload(models.Pet.tags),
            )
        )
        return result.unique().scalar_one_or_none()

    async def get_published_pets(self, skip: int = 0, limit: int = 10, search: Optional[str] = None,
                                 pet_type: Optional[str] = None) -> List[models.Pet]:
        """Возвращает только опубликованные анкеты питомцев"""
        query = (
            select(models.Pet)
            .where(
                models.Pet.is_active == True,
                models.Pet.status == models.PetStatus.PUBLISHED.value,
            )
            .options(
                joinedload(models.Pet.owner),
                selectinload(models.Pet.tags),
            )
        )
        if search:
            query = query.where(models.Pet.name.contains(search))
        if pet_type:
            query = query.where(models.Pet.type == pet_type)

        result = await self.session.execute(query.offset(skip).limit(limit))
        return list(result.unique().scalars().all())

    async def get_pet_by_id(self, pet_id: int) -> models.Pet:
        pet = await self._get_pet_with_owner(pet_id, only_active=True)
        if not pet:
            raise PetNotFoundError(pet_id)
        return pet

    async def get_user_pets(self, user_id: int) -> List[models.Pet]:
        """Возвращает всех активных питомцев конкретного пользователя"""
        result = await self.session.execute(
            select(models.Pet)
            .where(models.Pet.owner_id == user_id, models.Pet.is_active == True)
            .options(
                joinedload(models.Pet.owner),
                selectinload(models.Pet.tags),
            )
        )
        return list(result.unique().scalars().all())

    async def get_pet_tags(self, pet_id: int) -> List[models.Tag]:
        """Возвращает все теги конкретного питомца"""
        pet = await self.get_pet_by_id(pet_id)
        return pet.tags

    async def get_pets_by_tag(self, tag_id: int) -> List[models.Pet]:
        """Возвращает всех питомцев, у которых есть указанный тег"""
        result = await self.session.execute(
            select(models.Tag)
            .where(models.Tag.id == tag_id)
            .options(
                selectinload(models.Tag.pets).options(
                    joinedload(models.Pet.owner),
                    selectinload(models.Pet.tags),
                )
            )
        )
        tag = result.unique().scalar_one_or_none()
        if not tag:
            raise TagNotFoundError(tag_id)
        return [pet for pet in tag.pets if pet.is_active]

    async def publish_pet(self, pet_id: int, user_id: int, is_admin: bool = False) -> models.Pet:
        """Публикует анкету питомца и проставляет дату публикации"""
        result = await self.session.execute(
            select(models.Pet).where(models.Pet.id == pet_id, models.Pet.is_active == True)
        )
        db_pet = result.scalar_one_or_none()
        if not db_pet:
            raise PetNotFoundError(pet_id)

        if db_pet.owner_id != user_id and not is_admin:
            raise PetAccessDeniedError(pet_id, user_id)

        db_pet.status = models.PetStatus.PUBLISHED.value
        db_pet.published_at = datetime.now(timezone.utc)

        await self.session.commit()
        refreshed = await self._get_pet_with_owner(pet_id, only_active=True)
        return refreshed or db_pet

    async def create_pet(self, pet_data: schemas.PetCreate, owner_id: int) -> models.Pet:
        """Проверка лимита черновиков (не более 10 активных черновиков у пользователя)"""
        drafts_count_result = await self.session.execute(
            select(func.count(models.Pet.id)).where(
                models.Pet.owner_id == owner_id,
                models.Pet.is_active == True,
                models.Pet.status == models.PetStatus.DRAFT.value,
            )
        )
        drafts_count = drafts_count_result.scalar_one()
        if drafts_count >= MAX_DRAFTS_PER_USER:
            raise DraftLimitExceededError(MAX_DRAFTS_PER_USER)

        data_dict = pet_data.model_dump()
        tag_names = data_dict.pop("tags", [])

        db_pet = models.Pet(
            **data_dict,
            owner_id=owner_id,
            status=models.PetStatus.DRAFT.value,
        )

        if tag_names:
            db_pet.tags = await self._get_or_create_tags(tag_names)

        self.session.add(db_pet)
        await self.session.commit()
        refreshed = await self._get_pet_with_owner(db_pet.id, only_active=True)
        return refreshed or db_pet

    async def update_pet(self, pet_id: int, pet_data: schemas.PetUpdate, user_id: int,
                         is_admin: bool = False) -> models.Pet:
        result = await self.session.execute(select(models.Pet).where(models.Pet.id == pet_id))
        db_pet = result.scalar_one_or_none()
        if not db_pet:
            raise PetNotFoundError(pet_id)

        if db_pet.owner_id != user_id and not is_admin:
            raise PetAccessDeniedError(pet_id, user_id)

        if db_pet.status == models.PetStatus.PUBLISHED.value:
            raise PublishedPetEditError(pet_id)

        for key, value in pet_data.model_dump().items():
            setattr(db_pet, key, value)

        await self.session.commit()
        refreshed = await self._get_pet_with_owner(pet_id, only_active=False)
        return refreshed or db_pet

    async def partial_update_pet(self, pet_id: int, pet_data: schemas.PetPartialUpdate, user_id: int,
                                 is_admin: bool = False) -> models.Pet:
        result = await self.session.execute(select(models.Pet).where(models.Pet.id == pet_id))
        db_pet = result.scalar_one_or_none()
        if not db_pet:
            raise PetNotFoundError(pet_id)

        if db_pet.owner_id != user_id and not is_admin:
            raise PetAccessDeniedError(pet_id, user_id)

        if db_pet.status == models.PetStatus.PUBLISHED.value:
            raise PublishedPetEditError(pet_id)

        update_fields = pet_data.model_dump(exclude_unset=True)
        tag_names = update_fields.pop("tags", None)

        for key, value in update_fields.items():
            setattr(db_pet, key, value)

        if tag_names is not None:
            db_pet.tags = await self._get_or_create_tags(tag_names)

        await self.session.commit()
        refreshed = await self._get_pet_with_owner(pet_id, only_active=False)
        return refreshed or db_pet

    async def delete_pet(self, pet_id: int, user_id: int, role: str = "user") -> None:
        result = await self.session.execute(
            select(models.Pet).where(models.Pet.id == pet_id, models.Pet.is_active == True)
        )
        db_pet = result.scalar_one_or_none()
        if not db_pet:
            raise PetNotFoundError(pet_id)

        is_staff = role in (models.UserRole.MODERATOR.value, models.UserRole.ADMIN.value)

        if db_pet.owner_id != user_id and not is_staff:
            raise PetAccessDeniedError(pet_id, user_id)

        if not is_staff and db_pet.status == models.PetStatus.PUBLISHED.value:
            raise PublishedPetDeleteError(pet_id)

        db_pet.is_active = False
        await self.session.commit()

    async def restore_pet(self, pet_id: int, role: str = "user") -> models.Pet:
        if role != models.UserRole.ADMIN.value:
            raise PetAccessDeniedError(pet_id, user_id=0)

        result = await self.session.execute(
            select(models.Pet).where(models.Pet.id == pet_id, models.Pet.is_active == False)
        )
        db_pet = result.scalar_one_or_none()
        if not db_pet:
            raise PetRestoreError(pet_id)

        db_pet.is_active = True
        await self.session.commit()
        refreshed = await self._get_pet_with_owner(pet_id, only_active=True)
        return refreshed or db_pet
