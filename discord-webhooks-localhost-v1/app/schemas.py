from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]
LeaveStatus = Literal["pending", "approved", "rejected"]
DeliveryStatus = Literal["PENDING", "SENDING", "SENT", "FAILED", "UNKNOWN", "SUPERSEDED"]
EventType = Literal["leave", "deployment", "alert", "activity", "coverage", "invitation"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LeaveInput(Body):
    employeeID: Name
    employeeName: Name
    reason: Reason
    fromDate: date
    toDate: date
    employeeDiscordUserId: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,24}$")] | None = None

    @field_validator("fromDate", "toDate", mode="before")
    @classmethod
    def date_only(cls, value):
        import re
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Ngày phải có dạng YYYY-MM-DD.")
        return value

    @model_validator(mode="after")
    def chronological(self):
        if self.fromDate > self.toDate:
            raise ValueError("Ngày kết thúc phải từ ngày bắt đầu trở đi.")
        return self


class Approve(Body):
    reviewerName: Name


class StaffLeaveInput(Body):
    reason: Reason
    fromDate: date
    toDate: date

    @field_validator("fromDate", "toDate", mode="before")
    @classmethod
    def date_only(cls, value):
        return LeaveInput.date_only(value)

    @model_validator(mode="after")
    def chronological(self):
        if self.fromDate > self.toDate:
            raise ValueError("Ngày kết thúc phải từ ngày bắt đầu trở đi.")
        return self


class ShiftMemberInput(Body):
    discordUserId: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,24}$")]
    displayName: Name


class ShiftInput(Body):
    name: Name
    startsAt: datetime
    endsAt: datetime
    minimumStaff: Annotated[int, Field(strict=True, ge=1, le=50)]
    assignments: list[ShiftMemberInput] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def valid_shift(self):
        if (self.startsAt.tzinfo is None or self.endsAt.tzinfo is None
                or self.endsAt <= self.startsAt or self.endsAt-self.startsAt > timedelta(hours=24)):
            raise ValueError("Ca trực cần múi giờ và thời gian kết thúc sau bắt đầu, tối đa 24 giờ.")
        if len({member.discordUserId for member in self.assignments}) != len(self.assignments):
            raise ValueError("Mỗi nhân viên chỉ được phân công một lần trong ca.")
        return self


class InvitationInput(Body):
    inviteeDiscordUserId: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,24}$")]
    inviteeName: Name


class Reject(Approve):
    reasonForRejection: Reason


class EmbedField(Body):
    name: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    value: Reason
    inline: bool = False


class LabInput(Body):
    type: Literal["deployment", "alert", "activity"]
    source: Name
    title: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    description: Annotated[str, StringConstraints(min_length=1, max_length=4096)]
    fields: list[EmbedField] = Field(default_factory=list, max_length=25)
    externalId: Name | None = None

    @model_validator(mode="after")
    def embed_size(self):
        total = len(self.title) + len(self.description) + len(self.source)
        if total + sum(len(f.name) + len(f.value) for f in self.fields) > 6000:
            raise ValueError("Nội dung embed vượt quá 6000 ký tự.")
        return self


class Retry(Body):
    confirmUnknown: bool = Field(False, strict=True)
