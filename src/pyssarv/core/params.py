"""Parameters that can be checked, described and changed while running."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Self, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_KINDS: dict[Any, str] = {bool: "bool", int: "int", float: "float", str: "text"}


class ParamError(ValueError):
    """A parameter name or value was refused."""


class Params(BaseModel):
    """Base for a set of parameters. Never changed in place: `changed` returns a new set."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", allow_inf_nan=False, validate_default=True
    )

    @classmethod
    def checked(cls, values: Mapping[str, Any]) -> Self:
        """Build from `values`, with defaults for the rest."""
        try:
            return cls.model_validate(dict(values))
        except ValidationError as error:
            raise ParamError(_readable(error)) from None

    def changed(self, changes: Mapping[str, Any]) -> Self:
        """A copy with `changes` applied and checked."""
        return self.checked({**dict(self), **changes})


@dataclass(frozen=True)
class ParamInfo:
    """What a page or terminal needs to show a control for one parameter."""

    name: str
    kind: str  # bool, int, float, text or choice
    value: Any
    default: Any
    min: float | None
    max: float | None
    step: float | None
    unit: str
    help: str
    choices: tuple[Any, ...]


def param(
    default: Any,
    *,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    unit: str = "",
    help: str = "",
    shared: bool = False,
) -> Any:
    """Declare a parameter with its default, limits, unit and a short description.

    A `shared` one keeps its value when another entry of the family takes over.
    """
    return Field(
        default,
        ge=min,
        le=max,
        description=help or None,
        json_schema_extra={"unit": unit, "step": step, "shared": shared},
    )


def rate(default_hz: float) -> Any:
    """Declare `rate_hz` with another default."""
    return param(default_hz, min=0.1, max=1000.0, unit="Hz", help="Steps per second.")


class ModuleParams(Params):
    """Parameters every module has."""

    rate_hz: float = rate(50.0)


def shared(params: Params) -> dict[str, Any]:
    """The values that stay the same when another entry of the family takes over."""
    return {
        name: getattr(params, name)
        for name, field in type(params).model_fields.items()
        if isinstance(field.json_schema_extra, dict) and field.json_schema_extra.get("shared")
    }


def describe(params: Params | type[Params]) -> list[ParamInfo]:
    """List the parameters of a set, or of a class using its defaults."""
    current = params() if isinstance(params, type) else params
    infos = []
    for name, field in type(current).model_fields.items():
        kind, choices = _kind(name, field.annotation)
        extra = field.json_schema_extra if isinstance(field.json_schema_extra, dict) else {}
        limits = {}
        for rule in field.metadata:
            for bound in ("ge", "le"):
                if hasattr(rule, bound):
                    limits[bound] = getattr(rule, bound)
        infos.append(
            ParamInfo(
                name=name,
                kind=kind,
                value=getattr(current, name),
                default=field.default,
                min=limits.get("ge"),
                max=limits.get("le"),
                step=extra.get("step"),
                unit=str(extra.get("unit") or ""),
                help=field.description or "",
                choices=choices,
            )
        )
    return infos


def _kind(name: str, annotation: Any) -> tuple[str, tuple[Any, ...]]:
    if get_origin(annotation) is Literal:
        return "choice", get_args(annotation)
    if annotation in _KINDS:
        return _KINDS[annotation], ()
    raise TypeError(f"parameter '{name}' must be a bool, int, float, str or Literal")


def _readable(error: ValidationError) -> str:
    lines = []
    for problem in error.errors(include_url=False):
        name = ".".join(str(part) for part in problem["loc"])
        if problem["type"] == "extra_forbidden":
            lines.append(f"{name}: unknown parameter")
        else:
            lines.append(f"{name}: {problem['msg']} (got {problem['input']!r})")
    return "; ".join(lines)
