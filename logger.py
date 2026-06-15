import logging
import os
from logging.handlers import RotatingFileHandler

from config import LOGS

os.makedirs("logs", exist_ok=True)

logger = logging.getLogger("TradingBot")
logger.setLevel(getattr(logging, LOGS.level, logging.INFO))
logger.handlers.clear()

formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

file_handler = RotatingFileHandler(
    LOGS.file,
    maxBytes=LOGS.rotation_mb * 1024 * 1024,
    backupCount=LOGS.rotation_count,
)
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)


def log_info(module: str, message: str):
    logger.info("%s : %s", module, message)


def log_debug(module: str, message: str):
    logger.debug("%s : %s", module, message)


def log_error(module: str, message: str):
    logger.error("%s : %s", module, message)


def log_critical(module: str, message: str):
    logger.critical("%s : %s", module, message)


def log_trade(action: str, details: str):
    logger.info("TRADE %s : %s", action, details)


# Compatibilite avec l'ancien nom francais.
log_erreur = log_error
