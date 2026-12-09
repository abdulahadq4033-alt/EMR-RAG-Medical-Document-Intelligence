"""Initial hospital, tenant membership, department, role, and permission schema.

Revision ID: 20261209_0001
Revises:
Create Date: 2026-12-09 21:55:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261209_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create initial tenant, hospital, department, and identity tables with RLS."""
    op.create_table(
        "hospitals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="ck_hospitals_status_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_hospitals"),
        sa.UniqueConstraint("code", name="uq_hospitals_code"),
    )

    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'locked')",
            name="ck_users_status_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "roles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_roles"),
        sa.UniqueConstraint("name", name="uq_roles_name"),
    )

    op.create_table(
        "permissions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_permissions"),
        sa.UniqueConstraint("code", name="uq_permissions_code"),
    )

    op.create_table(
        "departments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive')",
            name="ck_departments_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_departments_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_departments"),
        sa.UniqueConstraint(
            "hospital_id",
            "code",
            name="uq_departments_hospital_id_code",
        ),
        sa.UniqueConstraint(
            "hospital_id",
            "id",
            name="uq_departments_hospital_id_id",
        ),
    )
    op.create_index(
        "ix_departments_hospital_id",
        "departments",
        ["hospital_id"],
        unique=False,
    )

    op.create_table(
        "user_hospital_memberships",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="ck_user_hospital_memberships_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_user_hospital_memberships_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_hospital_memberships_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_hospital_memberships"),
        sa.UniqueConstraint(
            "hospital_id",
            "id",
            name="uq_user_hospital_memberships_hospital_id_id",
        ),
        sa.UniqueConstraint(
            "hospital_id",
            "user_id",
            name="uq_user_hospital_memberships_hospital_id_user_id",
        ),
    )
    op.create_index(
        "ix_user_hospital_memberships_hospital_id",
        "user_hospital_memberships",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        "ix_user_hospital_memberships_user_id",
        "user_hospital_memberships",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "user_roles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("membership_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_user_roles_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "membership_id"],
            [
                "user_hospital_memberships.hospital_id",
                "user_hospital_memberships.id",
            ],
            name="fk_user_roles_hospital_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name="fk_user_roles_role_id_roles",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_roles"),
        sa.UniqueConstraint(
            "membership_id",
            "role_id",
            name="uq_user_roles_membership_id_role_id",
        ),
    )
    op.create_index(
        "ix_user_roles_hospital_id",
        "user_roles",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        "ix_user_roles_membership_id",
        "user_roles",
        ["membership_id"],
        unique=False,
    )
    op.create_index(
        "ix_user_roles_role_id",
        "user_roles",
        ["role_id"],
        unique=False,
    )

    # Row-Level Security (defense in depth) on strictly tenant-scoped tables
    op.execute("ALTER TABLE departments ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE departments FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY departments_tenant_policy ON departments
        USING (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid)
        WITH CHECK (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid);
        """
    )

    op.execute("ALTER TABLE user_roles ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE user_roles FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY user_roles_tenant_policy ON user_roles
        USING (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid)
        WITH CHECK (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid);
        """
    )


def downgrade() -> None:
    """Drop initial tenant, hospital, department, and identity tables."""
    op.execute("DROP POLICY IF EXISTS user_roles_tenant_policy ON user_roles;")
    op.execute("ALTER TABLE user_roles DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP POLICY IF EXISTS departments_tenant_policy ON departments;")
    op.execute("ALTER TABLE departments DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_user_roles_role_id", table_name="user_roles")
    op.drop_index("ix_user_roles_membership_id", table_name="user_roles")
    op.drop_index("ix_user_roles_hospital_id", table_name="user_roles")
    op.drop_table("user_roles")

    op.drop_index("ix_user_hospital_memberships_user_id", table_name="user_hospital_memberships")
    op.drop_index("ix_user_hospital_memberships_hospital_id", table_name="user_hospital_memberships")
    op.drop_table("user_hospital_memberships")

    op.drop_index("ix_departments_hospital_id", table_name="departments")
    op.drop_table("departments")

    op.drop_table("permissions")
    op.drop_table("roles")
    op.drop_table("users")
    op.drop_table("hospitals")
