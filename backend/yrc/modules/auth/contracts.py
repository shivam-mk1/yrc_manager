from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Contract):
    email: EmailStr
    # Password whitespace is meaningful; use an explicit validator-free nested field.
    password: str = Field(min_length=1, max_length=1024)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class InvitationCreate(Contract):
    email: EmailStr
    role: str
    domain_id: UUID


class InvitationAccept(Contract):
    token: str = Field(min_length=40, max_length=256)
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)
    phone: str = Field(min_length=7, max_length=25, pattern=r"^\+?[0-9 ()-]+$")
    is_student: bool
    roll_number: str | None = Field(default=None, max_length=40)

    @field_validator("password", mode="before")
    @classmethod
    def password_length(cls, value):
        # Preserve secrets exactly; global whitespace stripping is disabled below.
        if not isinstance(value, str) or len(value) < 12 or not value.strip():
            raise ValueError("Use a password of at least 12 characters")
        return value

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    @field_validator("full_name", "phone")
    @classmethod
    def trim_identity(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("roll_number")
    @classmethod
    def trim_roll(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def student_roll(self):
        if self.is_student and not self.roll_number:
            raise ValueError("Student roll number is required")
        if not self.is_student:
            self.roll_number = None
        return self
