import logging
import time

from asyncio import sleep, to_thread
from pathlib import Path
from threading import Lock
from uuid import uuid4

logger = logging.getLogger("FluffyHostAPI")

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports"

REPORT_TTL_SECONDS = 24 * 60 * 60
CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60

report_tasks: dict[str, str] = {}
report_lock = Lock()


def send_welcome_email(email: str):
    """Имитация отправки приветственного письма"""
    logger.info(
        "[BACKGROUND TASK] Приветственное письмо отправлено на %s",
        email
    )


def send_comment_notification(email: str, article_id: int):
    """Имитация уведомления автора о новом комментарии"""
    logger.info(
        "[BACKGROUND TASK] Уведомление отправлено на %s. "
        "Новый комментарий к статье ID %s",
        email,
        article_id
    )


def create_report_task() -> str:
    """Регистрация задачи и присвоение уникального идентификатора"""
    task_id = str(uuid4())

    with report_lock:
        report_tasks[task_id] = "pending"

    return task_id


def get_report_status(task_id: str) -> str | None:
    with report_lock:
        return report_tasks.get(task_id)


def generate_report(article_id: int, task_id: str, views: int):
    """Генерация текстового отчёта о просмотрах статьи"""
    with report_lock:
        report_tasks[task_id] = "processing"

    logger.info(
        "[BACKGROUND TASK] Начата генерация отчёта %s",
        task_id
    )

    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)

        report_path = REPORT_DIR / f"{task_id}.txt"

        report_content = (
            "FluffyHost — отчёт о просмотрах статьи\n"
            f"ID статьи: {article_id}\n"
            f"Количество просмотров: {views}\n"
        )

        report_path.write_text(report_content, encoding="utf-8")

        with report_lock:
            report_tasks[task_id] = "completed"

        logger.info(
            "[BACKGROUND TASK] Отчёт %s успешно сформирован",
            task_id
        )

    except OSError:
        with report_lock:
            report_tasks[task_id] = "failed"

        logger.exception(
            "[BACKGROUND TASK] Ошибка генерации отчёта %s",
            task_id
        )


def read_report(task_id: str) -> bytes | None:
    """Получение содержимого готового отчёта"""
    with report_lock:
        if report_tasks.get(task_id) != "completed":
            return None

        report_path = REPORT_DIR / f"{task_id}.txt"

        try:
            return report_path.read_bytes()
        except FileNotFoundError:
            return None


def cleanup_old_reports():
    """Удаление файлов отчётов старше 24 часов"""
    cutoff = time.time() - REPORT_TTL_SECONDS

    with report_lock:
        for report_path in REPORT_DIR.glob("*.txt"):
            try:
                if report_path.stat().st_mtime < cutoff:
                    report_path.unlink()
                    report_tasks.pop(report_path.stem, None)

                    logger.info(
                        "[BACKGROUND TASK] Старый отчёт %s удалён",
                        report_path.name
                    )

            except FileNotFoundError:
                continue


async def run_daily_cleanup():
    """Периодический запуск очистки отчётов"""
    while True:
        try:
            await to_thread(cleanup_old_reports)
        except OSError:
            logger.exception(
                "[BACKGROUND TASK] Ошибка очистки отчётов"
            )

        await sleep(CLEANUP_INTERVAL_SECONDS)