import math
from typing import Annotated

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession


class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number, 1-based")
    page_size: int = Field(default=20, ge=1, le=100, description="Items per page")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


# Not Query(): a Query() model stops flattening when another Query param is present
PaginationDep = Annotated[PaginationParams, Depends()]


class Page[ItemT](BaseModel):
    items: list[ItemT]
    total: int
    page: int
    page_size: int
    pages: int

    @classmethod
    def create(
        cls, items: list[ItemT], total: int, params: PaginationParams
    ) -> Page[ItemT]:
        return cls(
            items=items,
            total=total,
            page=params.page,
            page_size=params.page_size,
            pages=math.ceil(total / params.page_size),
        )


async def paginate[RowT](
    session: AsyncSession, statement: Select[tuple[RowT]], params: PaginationParams
) -> tuple[list[RowT], int]:
    total = await session.scalar(
        select(func.count()).select_from(statement.order_by(None).subquery())
    )
    result = await session.execute(
        statement.offset(params.offset).limit(params.page_size)
    )
    return list(result.scalars().all()), total or 0
