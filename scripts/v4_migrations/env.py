"""Run the shadow-schema revisions on the CLI's explicitly selected connection."""
from alembic import context

connection = context.config.attributes["connection"]
context.configure(connection=connection, version_table="teamagent_schema_version")
with context.begin_transaction():
    context.run_migrations()
