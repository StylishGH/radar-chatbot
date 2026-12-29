"""Typed handoffs to the private Next.js handlers. Never perform side effects in a model run."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_ai import RunContext, ToolOutput


# DDD nunca tem zero; isso evita confundir códigos como 0986494123 com telefone.
_CONTACT = re.compile(
    r"@|https?://|www\.|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b"
    r"|(?<!\d)(?:\+?55[-. ()]*)?0?[1-9]{2}[-. ()]*9?\d{4}[-. ]*\d{4}(?!\d)",
    re.I,
)


def reject_contact_details(text: str) -> str:
    if _CONTACT.search(text):
        raise ValueError("Use the local command path")
    return text


class PrivateTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    customer_id: UUID = Field(repr=False)
    scope: Literal["garage", "alerts", "preferences", "fitment", "search"]
    question: str = Field(min_length=1, max_length=500, repr=False)

    @field_validator("question")
    @classmethod
    def filter_contact_details(cls, value: str) -> str:
        return reject_contact_details(value)


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    customer_id: UUID = Field(exclude=True, repr=False)
    name: str
    fields: dict[str, str] = Field(repr=False)


def _fold(text: str) -> str:
    value = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    return " ".join(value.split())


def _request(ctx: RunContext[PrivateTask], name: str, **fields: str) -> ToolRequest:
    if name not in {fn.__name__ for fn in GROUPS[ctx.deps.scope]}:
        raise ValueError("Unexpected tool")
    text = _fold(ctx.deps.question)
    clean = {}
    for key, raw in fields.items():
        value = raw.strip()
        if not value or len(value) > 160 or re.search(r"[|\r\n<>@]", value):
            raise ValueError("Invalid value")
        if key in ("price", "budget"):
            if not re.fullmatch(r"\d{1,8}(?:[.,]\d{1,2})?", value) or float(value.replace(",", ".")) <= 0:
                raise ValueError("Invalid amount")
            amounts = re.findall(r"(?<![\d.,])\d+(?:[.,]\d+)?(?!\d|[.,]\d)", text)
            if value.replace(",", ".") not in {n.replace(",", ".") for n in amounts}:
                raise ValueError("Unconfirmed amount")
        elif key not in ("query", "field"):
            items = value.split(",") if key == "brands" else [value]
            for item in items:
                term = _fold(item)
                if not term or not re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text):
                    raise ValueError("Unconfirmed detail")
        clean[key] = value
    return ToolRequest(customer_id=ctx.deps.customer_id, name=name, fields=clean)


def get_customer_vehicles(ctx: RunContext[PrivateTask]) -> ToolRequest:
    """List the caller's saved vehicles."""
    return _request(ctx, "get_customer_vehicles")


def add_vehicle(ctx: RunContext[PrivateTask], make: str, model: str, year: str,
                engine: str = "", segment: str = "") -> ToolRequest:
    """Propose a vehicle explicitly named in the request. Segment can be carro or moto."""
    if not year.isdigit() or not 1900 <= int(year) <= 2100 or _fold(segment) not in ("", "moto", "carro"):
        raise ValueError("Invalid vehicle")
    return _request(ctx, "add_vehicle", make=make, model=model, year=year,
                    **{k: v for k, v in {"engine": engine, "segment": segment}.items() if v})


def update_vehicle(ctx: RunContext[PrivateTask], vehicle: str,
                   field: Literal["nickname", "engine", "year", "version"], value: str) -> ToolRequest:
    """Propose changing one detail. Identify the vehicle by model or nickname."""
    if field == "year" and (not value.isdigit() or not 1900 <= int(value) <= 2100):
        raise ValueError("Invalid year")
    return _request(ctx, "update_vehicle", vehicle=vehicle, field=field, value=value)


def remove_vehicle(ctx: RunContext[PrivateTask], vehicle: str) -> ToolRequest:
    """Ask for confirmation to remove a vehicle identified by model or nickname."""
    return _request(ctx, "remove_vehicle", vehicle=vehicle)


def search_parts(ctx: RunContext[PrivateTask], query: str) -> ToolRequest:
    """Return short catalog keywords, correcting spelling and preserving brand and numbers."""
    return _request(ctx, "search_parts", query=query)


def check_compatibility(ctx: RunContext[PrivateTask]) -> ToolRequest:
    """Check the last result against the caller's vehicle using catalog evidence."""
    return _request(ctx, "check_compatibility")


def save_preference(ctx: RunContext[PrivateTask], brands: str = "", budget: str = "") -> ToolRequest:
    """Propose a comma-separated list of preferred brands or a maximum budget."""
    supplied = {k: v for k, v in {"brands": brands, "budget": budget}.items() if v}
    if not supplied:
        raise ValueError("Missing preference")
    return _request(ctx, "save_preference", **supplied)


def create_price_alert(ctx: RunContext[PrivateTask], part: str, price: str, vehicle: str = "") -> ToolRequest:
    """Prepare an alert for one part including its brand, price ceiling and optional vehicle."""
    return _request(ctx, "create_price_alert", part=part, price=price,
                    **({"vehicle": vehicle} if vehicle else {}))


def get_price_alerts(ctx: RunContext[PrivateTask]) -> ToolRequest:
    """List the caller's active price alerts."""
    return _request(ctx, "get_price_alerts")


def cancel_price_alert(ctx: RunContext[PrivateTask], part: str) -> ToolRequest:
    """Ask to stop tracking an explicitly named part."""
    return _request(ctx, "cancel_price_alert", part=part)


GROUPS = {
    "garage": (get_customer_vehicles, add_vehicle, update_vehicle, remove_vehicle),
    "alerts": (get_price_alerts, create_price_alert, cancel_price_alert),
    "preferences": (save_preference,),
    "fitment": (check_compatibility,),
    "search": (search_parts,),
}


def output_tools(task: PrivateTask) -> list[ToolOutput]:
    # Terminal tools need only one model request. Nothing executes on the customer's
    # account before completion, including on a cut-off but syntactically valid response.
    return [ToolOutput(fn, name=fn.__name__) for fn in GROUPS[task.scope]]
