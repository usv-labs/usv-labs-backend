from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EquipmentResponse(BaseModel):
    """One kind of equipment from the catalog (the options of the labs filter)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
