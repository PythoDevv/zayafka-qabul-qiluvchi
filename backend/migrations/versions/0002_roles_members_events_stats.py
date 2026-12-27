"""roles members events stats

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-27 12:06:49.738159
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:

    op.create_table('channel_events',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('channel_id', sa.BigInteger(), nullable=False),
    sa.Column('actor_id', sa.BigInteger(), nullable=True),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('count', sa.BigInteger(), server_default='0', nullable=False),
    sa.Column('note', sa.String(length=128), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['channel_id'], ['channels.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_channel_events_channel', 'channel_events', ['channel_id', 'id'], unique=False)
    op.create_table('channel_members',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('channel_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('role', sa.String(length=8), nullable=False),
    sa.Column('added_by', sa.BigInteger(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['channel_id'], ['channels.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_channel_members_user', 'channel_members', ['user_id'], unique=False)
    op.create_index('uq_channel_members', 'channel_members', ['channel_id', 'user_id'], unique=True)
    op.create_table('channel_stats',
    sa.Column('channel_id', sa.BigInteger(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('members', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['channel_id'], ['channels.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('channel_id', 'day')
    )
    op.add_column('broadcasts', sa.Column('from_chat_id', sa.BigInteger(), nullable=True))
    op.add_column('broadcasts', sa.Column('message_id', sa.BigInteger(), nullable=True))
    op.add_column('broadcasts', sa.Column('buttons', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.alter_column('broadcasts', 'text', server_default='')
    op.add_column('broadcasts', sa.Column('status_chat_id', sa.BigInteger(), nullable=True))
    op.add_column('broadcasts', sa.Column('status_msg_id', sa.BigInteger(), nullable=True))
    op.add_column('users', sa.Column('role', sa.String(length=8), server_default='user', nullable=False))



def downgrade() -> None:

    op.drop_column('users', 'role')
    op.drop_column('broadcasts', 'status_msg_id')
    op.drop_column('broadcasts', 'status_chat_id')
    op.alter_column('broadcasts', 'text', server_default=None)
    op.drop_column('broadcasts', 'buttons')
    op.drop_column('broadcasts', 'message_id')
    op.drop_column('broadcasts', 'from_chat_id')
    op.drop_table('channel_stats')
    op.drop_index('uq_channel_members', table_name='channel_members')
    op.drop_index('ix_channel_members_user', table_name='channel_members')
    op.drop_table('channel_members')
    op.drop_index('ix_channel_events_channel', table_name='channel_events')
    op.drop_table('channel_events')

