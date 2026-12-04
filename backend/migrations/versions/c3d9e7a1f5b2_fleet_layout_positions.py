"""Fleet layout positions: where the nodes of a fleet's Strategic View sit, as its owner left them

Revision ID: c3d9e7a1f5b2
Revises: a7c3e9f4b2d8
Create Date: 2026-11-30 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3d9e7a1f5b2'
down_revision = 'a7c3e9f4b2d8'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'fleet_layout_positions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('fleet_id', sa.Integer(), nullable=False),
        sa.Column('node_key', sa.String(length=255), nullable=False),
        sa.Column('x', sa.Float(), nullable=False),
        sa.Column('y', sa.Float(), nullable=False),
        sa.Column('updated', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['fleet_id'], ['fleets.id'], name='fk_fleet_layout_positions_fleet_id_fleets',
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('fleet_id', 'node_key', name='uq_fleet_layout_positions_fleet_node'),
    )
    with op.batch_alter_table('fleet_layout_positions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_fleet_layout_positions_fleet_id'), ['fleet_id'], unique=False)


def downgrade():
    with op.batch_alter_table('fleet_layout_positions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_fleet_layout_positions_fleet_id'))
    op.drop_table('fleet_layout_positions')
