"""Servers can be pinned to the top of their fleet's table

Revision ID: c4e8a2d6f1b3
Revises: a7c3e9f4b2d8
Create Date: 2026-11-30 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4e8a2d6f1b3'
down_revision = 'a7c3e9f4b2d8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('servers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('pinned', sa.Boolean(), server_default='0', nullable=False))


def downgrade():
    with op.batch_alter_table('servers', schema=None) as batch_op:
        batch_op.drop_column('pinned')
