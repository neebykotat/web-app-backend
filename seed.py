import asyncio
import logging
import os

from sqlalchemy import select

from app.auth import hash_password
from database import AsyncSessionLocal
from models import Article, Pet, PetStatus, User, UserRole

logger = logging.getLogger(__name__)


async def seed():
    password = os.getenv("DEMO_PASSWORD", "")
    if not 12 <= len(password.encode("utf-8")) <= 72:
        raise SystemExit("Задайте DEMO_PASSWORD длиной от 12 до 72 байт.")

    demo_users = (
        ("demo_owner", "Демо-владелец", UserRole.USER),
        ("demo_reader", "Демо-читатель", UserRole.USER),
        ("demo_admin", "Демо-администратор", UserRole.ADMIN),
    )

    async with AsyncSessionLocal.begin() as session:
        users = {}

        for username, full_name, role in demo_users:
            user = await session.scalar(select(User).where(User.username == username))
            if user is None:
                user = User(
                    username=username,
                    email=f"{username}@example.com",
                    full_name=full_name,
                    hashed_password=hash_password(password),
                    role=role.value,
                )
                session.add(user)
            users[username] = user

        await session.flush()
        owner_id = users["demo_owner"].id

        pet = await session.scalar(
            select(Pet).where(Pet.owner_id == owner_id, Pet.name == "Шарик").limit(1)
        )
        if pet is None:
            session.add(
                Pet(owner_id=owner_id, name="Шарик", type="Собака",
                    age=2, status=PetStatus.DRAFT.value)
            )

        title = "Как подготовить собаку к передержке"
        article = await session.scalar(
            select(Article).where(Article.author_id == owner_id, Article.title == title).limit(1)
        )
        if article is None:
            article = Article(
                author_id=owner_id,
                title=title,
                content="Подготовьте корм, игрушки и ветпаспорт.",
            )
            session.add(article)

        await session.flush()
        article_id = article.id

    logger.info("Демо-данные готовы. ID статьи: %s", article_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    asyncio.run(seed())