"""Bounded viewer state for user-selected, single-frame report illustrations."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from rest_framework.exceptions import ValidationError as Invalid

Number = Annotated[float, Field(ge=-1e8, le=1e8, allow_inf_nan=False)]
# Match the viewer's replay bounds for both index points and the camera center.
Coordinate = Annotated[float, Field(ge=-100000, le=100000, allow_inf_nan=False)]
Point = tuple[Coordinate, Coordinate]
TOOLS = {
    "length": (2, {"mm", "px"}),
    "angle": (3, {"deg"}),
    "ellipse": (4, {"mm2", "px2"}),
    "probe": (1, {"HU", "1"}),
    "arrow": (2, {None}),
}


class Mark(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["length", "angle", "ellipse", "probe", "arrow"]
    points: list[Point] = Field(min_length=1, max_length=4)
    value: Number | None = None
    unit: str | None = None
    mean: Number | None = None
    sd: float | None = Field(default=None, ge=0, le=1e8, allow_inf_nan=False)
    text: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def check_tool(self):
        count, units = TOOLS[self.kind]
        if len(self.points) != count or self.unit not in units:
            raise ValueError("Invalid geometry or unit")
        if (self.kind == "arrow") != (self.value is None):
            raise ValueError("Invalid measurement")
        if self.kind != "ellipse" and (self.mean is not None or self.sd is not None):
            raise ValueError("Unexpected region statistics")
        if self.kind in {"angle", "length", "ellipse"} and self.value < 0:
            raise ValueError("Negative measurement")
        if self.kind == "angle" and self.value > 180:
            raise ValueError("Invalid angle")
        if self.kind == "arrow":
            if (
                not self.text
                or not self.text.strip()
                or not self.text.isprintable()
                or len(self.text.encode("utf-16-le")) > 128
            ):
                raise ValueError("An arrow requires a short printable label")
        elif self.text is not None:
            raise ValueError("Invalid annotation")
        return self


class Presentation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    width: float = Field(ge=2, le=1000000, allow_inf_nan=False)
    level: float = Field(ge=-1000000, le=1000000, allow_inf_nan=False)
    invert: bool
    rotation: Literal[0, 90, 180, 270]
    marks: list[Mark] = Field(max_length=32)
    center: Point | None = None
    zoom: float | None = Field(default=None, ge=0.01, le=100, allow_inf_nan=False)


def parse_presentation(raw, modality):
    try:
        state = Presentation.model_validate_json(raw)
    except ValidationError:
        raise Invalid("Invalid annotation or display settings") from None
    if modality != "CT" and any(mark.unit == "HU" for mark in state.marks):
        raise Invalid("HU readings require a CT image")
    return state.model_dump(mode="json", exclude_none=True)
