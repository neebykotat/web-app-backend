from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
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

    async def get_pets(self, skip: int = 0, limit: int = 10, search: Optional[str] = None,
                       pet_type: Optional[str] = None) -> List[models.Pet]:
        query = select(models.Pet).where(models.Pet.is_active == True)
        if search:
            query = query.where(models.Pet.name.contains(search))
        if pet_type:
            query = query.where(models.Pet.type == pet_type)

        result = await self.session.execute(query.offset(skip).limit(limit))
        return list(result.scalars().all())

    async def get_published_pets(self, skip: int = 0, limit: int = 10, search: Optional[str] = None,
                                 pet_type: Optional[str] = None) -> List[models.Pet]:
        """Возвращает только опубликованные анкеты питомцев"""
        query = select(models.Pet).where(
            models.Pet.is_active == True,
            models.Pet.status == models.PetStatus.PUBLISHED.value
        )
        if search:
            query = query.where(models.Pet.name.contains(search))
        if pet_type:
            query = query.where(models.Pet.type == pet_type)

        result = await self.session.execute(query.offset(skip).limit(limit))
        return list(result.scalars().all())

    async def get_pet_by_id(self, pet_id: int) -> models.Pet:
        result = await self.session.execute(
            select(models.Pet).where(models.Pet.id == pet_id, models.Pet.is_active == True)
        )
        pet = result.scalar_one_or_none()
        if not pet:
            raise PetNotFoundError(pet_id)
        return pet

    async def get_user_pets(self, user_id: int) -> List[models.Pet]:
        """Возвращает всех активных питомцев конкретного пользователя"""
        result = await self.session.execute(
            select(models.Pet).where(models.Pet.owner_id == user_id, models.Pet.is_active == True)
        )
        return list(result.scalars().all())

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
                selectinload(models.Tag.pets).selectinload(models.Pet.tags)
            )
        )
        tag = result.scalar_one_or_none()
        if not tag:
            raise TagNotFoundError(tag_id)
        return tag.pets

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
        await self.session.refresh(db_pet)
        return db_pet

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
        await self.session.refresh(db_pet)
        return db_pet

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
        await self.session.refresh(db_pet)
        return db_pet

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
        await self.session.refresh(db_pet)
        return db_pet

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
        await self.session.refresh(db_pet)
        return db_pet
