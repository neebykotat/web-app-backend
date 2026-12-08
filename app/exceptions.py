class DomainException(Exception):
    """Базовое исключение для бизнес-логики приложения"""
    message: str = "Произошла ошибка бизнес-логики"


class PetNotFoundError(DomainException):
    """Исключение, если питомец не найден"""
    def __init__(self, pet_id: int):
        self.pet_id = pet_id
        self.message = f"Питомец с ID {pet_id} не найден."


class PetAccessDeniedError(DomainException):
    """Исключение при попытке изменить чужого питомца"""
    def __init__(self, pet_id: int, user_id: int):
        self.pet_id = pet_id
        self.user_id = user_id
        self.message = f"Пользователь {user_id} не имеет прав на управление питомцем {pet_id}."


class PetRestoreError(DomainException):
    """Исключение, если питомец активен или не может быть восстановлен"""
    def __init__(self, pet_id: int):
        self.pet_id = pet_id
        self.message = f"Удаленный питомец с ID {pet_id} не найден или уже активен."


class TagNotFoundError(DomainException):
    """Исключение, если тег не найден"""
    def __init__(self, tag_id: int):
        self.tag_id = tag_id
        self.message = f"Тег с ID {tag_id} не найден."

class DraftLimitExceededError(Exception):
    """Лимит 10 черновиков"""
    def __init__(self, limit: int = 10):
        self.message = f"Превышен лимит черновиков: нельзя создать более {limit} неопубликованных анкет."
        super().__init__(self.message)


class PublishedPetEditError(Exception):
    """Запрет редактирования опубликованной анкеты"""
    def __init__(self, pet_id: int):
        self.message = f"Редактирование опубликованной анкеты питомца (ID {pet_id}) запрещено."
        super().__init__(self.message)

class PublishedPetDeleteError(DomainException):
    """Запрет обычному пользователю на удаление своей анкеты после её публикации"""
    def __init__(self, pet_id: int):
        self.pet_id = pet_id
        self.message = f"Обычный пользователь не может удалить опубликованную анкету (ID {pet_id}). Обратитесь к модератору или администратору."
