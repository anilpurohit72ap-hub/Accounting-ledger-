"""payment, receipt and contra vouchers

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for col in ("seq_pv", "seq_rv", "seq_cv"):
        op.add_column('organizations', sa.Column(col, sa.Integer(), server_default='1', nullable=False))
    op.create_table(
        'vouchers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('org_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('number', sa.String(30), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('contact_id', sa.Integer(), sa.ForeignKey('contacts.id'), nullable=True),
        sa.Column('cash_account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=False),
        sa.Column('amount', sa.BigInteger(), nullable=False),
        sa.Column('method', sa.String(30), nullable=True),
        sa.Column('reference', sa.String(100), nullable=True),
        sa.Column('narration', sa.Text(), nullable=True),
        sa.Column('status', sa.String(10), nullable=False),
        sa.Column('journal_entry_id', sa.Integer(), sa.ForeignKey('journal_entries.id'), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('org_id', 'number'),
    )
    op.create_index('ix_vouchers_org_date', 'vouchers', ['org_id', 'date'])
    op.create_table(
        'voucher_lines',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('voucher_id', sa.Integer(), sa.ForeignKey('vouchers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=False),
        sa.Column('amount', sa.BigInteger(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
    )
    op.create_index('ix_voucher_lines_voucher_id', 'voucher_lines', ['voucher_id'])


def downgrade() -> None:
    op.drop_index('ix_voucher_lines_voucher_id', 'voucher_lines')
    op.drop_table('voucher_lines')
    op.drop_index('ix_vouchers_org_date', 'vouchers')
    op.drop_table('vouchers')
    with op.batch_alter_table('organizations') as b:
        for col in ("seq_cv", "seq_rv", "seq_pv"):
            b.drop_column(col)
