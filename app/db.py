from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).parent


def database():
    with psycopg.connect(row_factory=dict_row, autocommit=True) as db:
        yield db
