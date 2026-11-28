from pydantic import BaseModel, ConfigDict, Field, model_validator


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if self.role is None and self.is_active is None:
            raise ValueError("Supply role or is_active")
        return self


class RolePermissionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permissions: list[str] = Field(max_length=100)
    reason: str = Field(min_length=8, max_length=500)

    @model_validator(mode="after")
    def unique_permissions(self):
        if len(set(self.permissions)) != len(self.permissions):
            raise ValueError("Duplicate permissions")
        if len(self.reason.strip()) < 8:
            raise ValueError("A meaningful reason is required")
        return self
