"""Create the control table for verified shadow imports."""
import sqlalchemy as sa
from alembic import op

revision = "v400_001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "v4_migration_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("manifest", sa.JSON(), nullable=False),
        mysql_engine="InnoDB",
    )


def downgrade():
    op.drop_table("v4_migration_runs")
