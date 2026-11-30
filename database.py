import os
import ssl
from collections.abc import AsyncGenerator
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from config import get_settings

settings = get_settings()

tidb_host = os.getenv("TIDB_HOST", "").strip()
if tidb_host:
    db_url = URL.create(
        drivername="mysql+aiomysql",
        username=os.getenv("TIDB_USER", "").strip(),
        password=os.getenv("TIDB_PASSWORD", "").strip(),
        host=tidb_host,
        port=4000,
        database=os.getenv("TIDB_DB", "test").strip(),
    )
else:
    db_url = settings.DATABASE_URL

connect_args = {}
if "127.0.0.1" not in str(db_url) and "localhost" not in str(db_url):
    ssl_context = ssl.create_default_context()
    ssl_context.check_hostname = False
    ssl_context.verify_mode = ssl.CERT_NONE
    connect_args["ssl"] = ssl_context

engine = create_async_engine(
    db_url,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False,
    connect_args=connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session