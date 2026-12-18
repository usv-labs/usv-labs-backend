from typing import Annotated

from fastapi import Depends
from sqlalchemy import select

from app.database.db import SessionDep
from app.database.models.laboratory import Equipment

from .schemas import EquipmentResponse


class EquipmentService:
    def __init__(self, session: SessionDep):
        self.session = session

    async def list_equipment(self) -> list[EquipmentResponse]:
        # a small catalog: returned whole, by name, without pagination
        result = await self.session.scalars(select(Equipment).order_by(Equipment.name))
        return [EquipmentResponse.model_validate(item) for item in result]


EquipmentServiceDep = Annotated[EquipmentService, Depends(EquipmentService)]
