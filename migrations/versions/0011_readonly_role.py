"""Allow the application login to assume the scoped read-only role."""

from alembic import op

revision = "0011_readonly_role"
down_revision = "0010_ingestion_jobs"
branch_labels = None
depends_on = None


def upgrade():
    # The migration and the API use the same database login. Managed Postgres
    # can give the creator ADMIN on a new role without allowing SET ROLE.
    op.execute("""
        DO $$
        BEGIN
            IF NOT pg_has_role(session_user, 'readonly_agent', 'SET') THEN
                GRANT readonly_agent TO SESSION_USER WITH INHERIT FALSE, SET TRUE;
            END IF;
        END
        $$;
    """)


def downgrade():
    # The read tools also need this membership before this migration.
    # The role is cluster-wide and may have existed independently.
    pass
