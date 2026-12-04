"""Usage collection: how long the login read takes, so a slow MISP log is read less often

Revision ID: d7a3f1c9b2e4
Revises: c4e8a2d6f1b3
Create Date: 2026-12-04 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd7a3f1c9b2e4'
down_revision = 'c4e8a2d6f1b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('metric_states', schema=None) as batch_op:
        batch_op.add_column(sa.Column('logins_read_ms', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('logins_tried_at', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('logins_slow', sa.Boolean(), server_default='0', nullable=False))


def downgrade():
    with op.batch_alter_table('metric_states', schema=None) as batch_op:
        batch_op.drop_column('logins_slow')
        batch_op.drop_column('logins_tried_at')
        batch_op.drop_column('logins_read_ms')
