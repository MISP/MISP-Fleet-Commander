"""Drop pin lists: pinning content to check its presence on each server is gone (a sync test belongs in tests, and a
recurring presence check in a saved query)

Revision ID: 586fecb84e62
Revises: c3d9e7a1f5b2
Create Date: 2026-12-01 11:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '586fecb84e62'
down_revision = 'c3d9e7a1f5b2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('pin_list_entries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pin_list_entries_server_id'))
        batch_op.drop_index(batch_op.f('ix_pin_list_entries_pinlist_id'))
    op.drop_table('pin_list_entries')

    with op.batch_alter_table('pin_lists', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pin_lists_user_id'))
        batch_op.drop_index(batch_op.f('ix_pin_lists_model'))
    op.drop_table('pin_lists')


def downgrade():
    # The tables come back empty: what was pinned is not kept
    op.create_table('pin_lists',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('model', sa.String(length=120), nullable=False),
    sa.Column('uuid', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('pin_lists', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pin_lists_model'), ['model'], unique=False)
        batch_op.create_index(batch_op.f('ix_pin_lists_user_id'), ['user_id'], unique=False)

    op.create_table('pin_list_entries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('pinlist_id', sa.Integer(), nullable=False),
    sa.Column('server_id', sa.Integer(), nullable=False),
    sa.Column('data', sa.JSON(), nullable=False),
    sa.ForeignKeyConstraint(['pinlist_id'], ['pin_lists.id'], ),
    sa.ForeignKeyConstraint(['server_id'], ['servers.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('pin_list_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pin_list_entries_pinlist_id'), ['pinlist_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pin_list_entries_server_id'), ['server_id'], unique=False)
