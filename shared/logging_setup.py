"""
Consistent logging for all modules
    -Call logging.basicConfig() in every file. or a factory solution that creates loggers with one handler each.
"""
import logging
import sys

def setup_logger(name: str, level: str = "INFO") -> logging.Logger:
    """
    Create or retrieve a logger with a consistent format.
    Args:
        name: Logger name (usually __name__ of the calling module)
        level: Log level (DEBUG, INFO, WARNING, ERROR)
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(
            '%(asctime)s-%(name)s-%(levelname)s-%(message)s'
        ))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(),logging.INFO))
    logger.propagate = False
    return logger
