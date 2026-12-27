"""shared file URLs

Revision ID: 7a24c1908b51
Revises: 3e91b0452e3a
"""

from alembic import op
import sqlalchemy as sa

revision = '7a24c1908b51'
down_revision = '3e91b0452e3a'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('files', sa.Column('signed_url', sa.Text(), nullable=True))
    op.add_column(
        'files',
        sa.Column(
            'signed_url_expires_at', sa.DateTime(timezone=True), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column('files', 'signed_url_expires_at')
    op.drop_column('files', 'signed_url')
