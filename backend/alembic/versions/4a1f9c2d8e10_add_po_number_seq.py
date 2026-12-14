"""Add po_number_seq sequence

Revision ID: 4a1f9c2d8e10
Revises: 3552854b3cea
Create Date: 2026-12-12 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = "4a1f9c2d8e10"
down_revision: Union[str, Sequence[str], None] = "3552854b3cea"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        IF NOT EXISTS (SELECT 1 FROM sys.sequences WHERE name = 'po_number_seq')
            CREATE SEQUENCE dbo.po_number_seq AS BIGINT START WITH 1 INCREMENT BY 1;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        IF EXISTS (SELECT 1 FROM sys.sequences WHERE name = 'po_number_seq')
            DROP SEQUENCE dbo.po_number_seq;
        """
    )
