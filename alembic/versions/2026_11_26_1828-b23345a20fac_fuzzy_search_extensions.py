"""fuzzy search extensions

Revision ID: b23345a20fac
Revises: c78591559028
Create Date: 2026-11-26 18:28:13.788365

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b23345a20fac'
down_revision: Union[str, Sequence[str], None] = 'c78591559028'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # typo- and diacritics-tolerant laboratory search (word_similarity + unaccent)
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")


def downgrade() -> None:
    """Downgrade schema."""
    # pg_trgm and unaccent are left installed, like btree_gist: other objects in
    # the database may use them.
    pass
