"""update schema

Revision ID: 518f5935f9c7
Revises: a0b3cf8a3846
Create Date: 2026-04-24 16:03:37.274082

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '518f5935f9c7'
down_revision: Union[str, Sequence[str], None] = 'a0b3cf8a3846'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _rename_index(old_name: str, new_name: str) -> None:
    op.execute(f"ALTER INDEX {old_name} RENAME TO {new_name}")


def _rename_constraint(table_name: str, old_name: str, new_name: str) -> None:
    op.execute(
        f"ALTER TABLE {table_name} RENAME CONSTRAINT {old_name} TO {new_name}"
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.rename_table('conversations', 'sessions')
    _rename_index('ix_conversations_id', 'ix_sessions_id')
    _rename_index('ix_conversations_user_id', 'ix_sessions_user_id')

    op.add_column(
        'sessions',
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=True, comment='最后一条消息时间，用于会话排序'),
    )
    op.drop_column('sessions', 'status')

    op.create_table(
        'message_steps',
        sa.Column('id', sa.UUID(), nullable=False, comment='步骤ID'),
        sa.Column('message_id', sa.UUID(), nullable=False, comment='所属消息ID'),
        sa.Column('step_index', sa.Integer(), nullable=False, comment='步骤序号（从 1 开始）'),
        sa.Column('title', sa.String(length=255), nullable=True, comment='步骤标题'),
        sa.Column('description', sa.Text(), nullable=False, comment='步骤描述'),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False, comment='步骤状态: pending | running | completed | failed | skipped'),
        sa.Column('result_summary', sa.Text(), nullable=True, comment='步骤执行结果摘要'),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True, comment='步骤开始时间'),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True, comment='步骤完成时间'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP(0)'), nullable=False, comment='创建时间'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP(0)'), nullable=False, comment='更新时间'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('message_id', 'step_index', name='uq_message_step_order'),
    )
    op.create_index('ix_message_steps_id', 'message_steps', ['id'], unique=False)
    op.create_index('ix_message_steps_message_id', 'message_steps', ['message_id'], unique=False)

    op.alter_column(
        'attachments',
        'conversation_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='session_id',
        comment='所属会话ID',
    )
    _rename_index('ix_attachments_conversation_id', 'ix_attachments_session_id')
    _rename_constraint('attachments', 'attachments_conversation_id_fkey', 'attachments_session_id_fkey')

    op.add_column('message_events', sa.Column('step_id', sa.UUID(), nullable=True, comment='关联步骤ID（可空）'))
    op.add_column('message_events', sa.Column('source', sa.String(length=32), nullable=True, comment='事件来源：planner | executor | tool | assistant | system'))
    op.add_column('message_events', sa.Column('message_status', sa.String(length=20), nullable=True, comment='事件产生时的消息状态快照'))
    op.add_column('message_events', sa.Column('display_text', sa.Text(), nullable=True, comment='中间区域可直接展示的摘要文案'))
    op.alter_column(
        'message_events',
        'event_type',
        existing_type=sa.VARCHAR(length=64),
        existing_nullable=False,
        comment='事件类型，如 queued / tool_called / agent_note / step_completed / completed',
    )
    op.alter_column(
        'message_events',
        'sequence',
        existing_type=sa.INTEGER(),
        type_=sa.BigInteger(),
        existing_nullable=False,
        comment='事件在本条消息内的顺序（从 1 开始单调递增）',
    )

    op.alter_column(
        'messages',
        'conversation_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='session_id',
        comment='所属会话ID',
    )
    _rename_index('ix_messages_conversation_id', 'ix_messages_session_id')
    _rename_constraint('messages', 'messages_conversation_id_fkey', 'messages_session_id_fkey')

    op.add_column('messages', sa.Column('reply_to_message_id', sa.UUID(), nullable=True, comment='关联的上一条消息ID（assistant 通常指向 user 消息）'))
    op.add_column('messages', sa.Column('sequence', sa.Integer(), nullable=True, comment='消息在会话内的顺序号'))
    op.add_column('messages', sa.Column('current_step_index', sa.Integer(), nullable=True, comment='当前执行到的步骤序号（1-based）'))
    op.add_column('messages', sa.Column('total_steps', sa.Integer(), nullable=True, comment='当前消息的总步骤数'))
    op.add_column('messages', sa.Column('error_summary', sa.Text(), nullable=True, comment='失败摘要或最后错误信息'))
    op.add_column('messages', sa.Column('started_at', sa.DateTime(timezone=True), nullable=True, comment='后台执行开始时间'))
    op.add_column('messages', sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True, comment='后台执行结束时间'))
    op.alter_column(
        'messages',
        'role',
        existing_type=sa.VARCHAR(length=20),
        existing_nullable=False,
        comment='消息角色: user | assistant | system',
    )
    op.alter_column(
        'messages',
        'content',
        existing_type=sa.TEXT(),
        existing_nullable=True,
        comment='消息文本内容；assistant 为最终回答，user 为原始输入',
    )
    op.execute("UPDATE messages SET status = 'failed' WHERE status = 'error'")
    op.execute("UPDATE messages SET status = 'created' WHERE status = 'pending'")
    op.alter_column(
        'messages',
        'status',
        existing_type=sa.VARCHAR(length=20),
        existing_nullable=False,
        existing_server_default=sa.text("'pending'::character varying"),
        server_default=sa.text("'created'::character varying"),
        comment='消息状态: created | queued | planning | running | completed | failed | cancelled',
    )
    op.create_index('ix_messages_reply_to_message_id', 'messages', ['reply_to_message_id'], unique=False)
    op.execute(
        """
        WITH ordered_messages AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY session_id
                       ORDER BY created_at, id
                   ) AS sequence
            FROM messages
        )
        UPDATE messages AS messages_to_update
        SET sequence = ordered_messages.sequence
        FROM ordered_messages
        WHERE messages_to_update.id = ordered_messages.id
        """
    )
    op.alter_column('messages', 'sequence', existing_type=sa.Integer(), nullable=False)
    op.create_unique_constraint('uq_message_session_sequence', 'messages', ['session_id', 'sequence'])
    op.create_foreign_key(
        'messages_reply_to_message_id_fkey',
        'messages',
        'messages',
        ['reply_to_message_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.drop_column('messages', 'preview_urls')
    op.drop_column('messages', 'tool_calls')
    op.drop_column('messages', 'plan_steps')

    op.alter_column(
        'sandbox_sessions',
        'conversation_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='session_id',
        comment='所属会话ID（一个会话对应一条沙箱记录）',
    )
    _rename_index('ix_sandbox_sessions_conversation_id', 'ix_sandbox_sessions_session_id')
    _rename_constraint('sandbox_sessions', 'sandbox_sessions_conversation_id_fkey', 'sandbox_sessions_session_id_fkey')

    op.execute(
        """
        UPDATE sessions AS sessions_to_update
        SET last_message_at = latest_messages.last_message_at
        FROM (
            SELECT session_id, MAX(created_at) AS last_message_at
            FROM messages
            GROUP BY session_id
        ) AS latest_messages
        WHERE sessions_to_update.id = latest_messages.session_id
        """
    )
    op.execute(
        "UPDATE sessions SET last_message_at = updated_at WHERE last_message_at IS NULL"
    )

    op.execute(
        """
        UPDATE message_events AS events_to_update
        SET source = 'system',
            message_status = messages.status
        FROM messages
        WHERE messages.id = events_to_update.message_id
        """
    )
    op.alter_column('message_events', 'source', existing_type=sa.String(length=32), nullable=False)
    op.alter_column('message_events', 'message_status', existing_type=sa.String(length=20), nullable=False)
    op.create_index('ix_message_events_step_id', 'message_events', ['step_id'], unique=False)
    op.create_unique_constraint('uq_message_event_sequence', 'message_events', ['message_id', 'sequence'])
    op.create_foreign_key(
        'message_events_step_id_fkey',
        'message_events',
        'message_steps',
        ['step_id'],
        ['id'],
        ondelete='SET NULL',
    )

    op.create_table(
        'workflow_jobs',
        sa.Column('id', sa.UUID(), nullable=False, comment='工作流任务ID'),
        sa.Column('session_id', sa.UUID(), nullable=False, comment='所属会话ID'),
        sa.Column('message_id', sa.UUID(), nullable=False, comment='所属 assistant 消息ID'),
        sa.Column('status', sa.String(length=20), server_default='queued', nullable=False, comment='任务状态: queued | running | retrying | completed | failed | cancelled'),
        sa.Column('attempt', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='当前重试次数'),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True, comment='任务开始执行时间'),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True, comment='任务结束时间'),
        sa.Column('error', sa.Text(), nullable=True, comment='失败摘要'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP(0)'), nullable=False, comment='创建时间'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP(0)'), nullable=False, comment='更新时间'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], name='workflow_jobs_message_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], name='workflow_jobs_session_id_fkey', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_workflow_jobs_id', 'workflow_jobs', ['id'], unique=False)
    op.create_index('ix_workflow_jobs_message_id', 'workflow_jobs', ['message_id'], unique=True)
    op.create_index('ix_workflow_jobs_session_id', 'workflow_jobs', ['session_id'], unique=False)
    op.create_index(
        'uq_workflow_jobs_active_per_session',
        'workflow_jobs',
        ['session_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'retrying')"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_workflow_jobs_active_per_session', table_name='workflow_jobs', postgresql_where=sa.text("status IN ('queued', 'running', 'retrying')"))
    op.drop_index('ix_workflow_jobs_session_id', table_name='workflow_jobs')
    op.drop_index('ix_workflow_jobs_message_id', table_name='workflow_jobs')
    op.drop_index('ix_workflow_jobs_id', table_name='workflow_jobs')
    op.drop_table('workflow_jobs')

    op.alter_column(
        'sandbox_sessions',
        'session_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='conversation_id',
        comment='所属会话ID（一个会话对应一条沙箱记录）',
    )
    _rename_index('ix_sandbox_sessions_session_id', 'ix_sandbox_sessions_conversation_id')
    _rename_constraint('sandbox_sessions', 'sandbox_sessions_session_id_fkey', 'sandbox_sessions_conversation_id_fkey')

    op.add_column('messages', sa.Column('plan_steps', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='本轮规划的步骤列表（仅 assistant 消息）'))
    op.add_column('messages', sa.Column('tool_calls', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='工具调用记录列表'))
    op.add_column('messages', sa.Column('preview_urls', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='本次执行产生的沙箱预览URL列表'))
    op.drop_constraint('messages_reply_to_message_id_fkey', 'messages', type_='foreignkey')
    op.drop_constraint('uq_message_session_sequence', 'messages', type_='unique')
    op.drop_index('ix_messages_reply_to_message_id', table_name='messages')
    op.execute("UPDATE messages SET status = 'error' WHERE status = 'failed'")
    op.execute("UPDATE messages SET status = 'pending' WHERE status IN ('created', 'queued', 'planning', 'cancelled')")
    op.alter_column(
        'messages',
        'status',
        existing_type=sa.VARCHAR(length=20),
        existing_nullable=False,
        existing_server_default=sa.text("'created'::character varying"),
        server_default=sa.text("'pending'::character varying"),
        comment='消息状态: pending | running | completed | error',
    )
    op.alter_column(
        'messages',
        'content',
        existing_type=sa.TEXT(),
        existing_nullable=True,
        comment='消息文本内容',
    )
    op.alter_column(
        'messages',
        'role',
        existing_type=sa.VARCHAR(length=20),
        existing_nullable=False,
        comment='消息角色: user | assistant',
    )
    op.drop_column('messages', 'finished_at')
    op.drop_column('messages', 'started_at')
    op.drop_column('messages', 'error_summary')
    op.drop_column('messages', 'total_steps')
    op.drop_column('messages', 'current_step_index')
    op.drop_column('messages', 'sequence')
    op.drop_column('messages', 'reply_to_message_id')
    op.alter_column(
        'messages',
        'session_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='conversation_id',
        comment='所属会话ID',
    )
    _rename_index('ix_messages_session_id', 'ix_messages_conversation_id')
    _rename_constraint('messages', 'messages_session_id_fkey', 'messages_conversation_id_fkey')

    op.drop_constraint('message_events_step_id_fkey', 'message_events', type_='foreignkey')
    op.drop_constraint('uq_message_event_sequence', 'message_events', type_='unique')
    op.drop_index('ix_message_events_step_id', table_name='message_events')
    op.alter_column(
        'message_events',
        'sequence',
        existing_type=sa.BigInteger(),
        type_=sa.INTEGER(),
        existing_nullable=False,
        comment='事件在本条消息内的顺序（从 1 开始单调递增）',
    )
    op.alter_column(
        'message_events',
        'event_type',
        existing_type=sa.VARCHAR(length=64),
        existing_nullable=False,
        comment='事件类型，如 plan_created / tool_called / step_completed / completed',
    )
    op.drop_column('message_events', 'display_text')
    op.drop_column('message_events', 'message_status')
    op.drop_column('message_events', 'source')
    op.drop_column('message_events', 'step_id')

    op.alter_column(
        'attachments',
        'session_id',
        existing_type=sa.UUID(),
        existing_nullable=False,
        new_column_name='conversation_id',
        comment='所属会话ID',
    )
    _rename_index('ix_attachments_session_id', 'ix_attachments_conversation_id')
    _rename_constraint('attachments', 'attachments_session_id_fkey', 'attachments_conversation_id_fkey')

    op.drop_index('ix_message_steps_message_id', table_name='message_steps')
    op.drop_index('ix_message_steps_id', table_name='message_steps')
    op.drop_table('message_steps')

    op.add_column('sessions', sa.Column('status', sa.String(length=20), nullable=False, server_default=sa.text("'idle'::character varying"), comment='会话状态: idle | running | completed | error'))
    op.drop_column('sessions', 'last_message_at')
    op.rename_table('sessions', 'conversations')
    _rename_index('ix_sessions_id', 'ix_conversations_id')
    _rename_index('ix_sessions_user_id', 'ix_conversations_user_id')
