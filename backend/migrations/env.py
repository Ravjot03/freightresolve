from alembic import context

from app.config import Settings
from app.db import models
from app.db.base import make_engine

url = context.config.get_main_option("sqlalchemy.url") or Settings().database_url


def render_item(type_, obj, autogen_context):
    if type_ == "type" and type(obj).__module__ == "app.db.base":
        autogen_context.imports.add("import app.db.base")
        return f"app.db.base.{type(obj).__name__}()"
    return False


with make_engine(url).connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=models.Base.metadata,
        render_item=render_item,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()
