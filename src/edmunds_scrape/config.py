from dataclasses import astuple, dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Selection:
    make: str | None = None
    model: str | None = None
    year: str | None = None
    style: str | None = None

    def items(self) -> list[tuple[str, str | None]]:
        return [(f.name, getattr(self, f.name)) for f in fields(self)]

    def next_unset(self) -> str | None:
        return next((k for k, v in self.items() if v is None), None)

    @property
    def key(self) -> str:
        return ", ".join(v for v in astuple(self) if v is not None)


@dataclass(frozen=True)
class Config:
    start: Selection
    out_dir: Path
    miles: int = 10000
    months: int = 36
    zip_code: str = "17545"
    tax_rate: float | None = None
    make_limit: int = 12
    makes: tuple[str, ...] = ()
    pause: float = 7
    ev_only: bool = False
    min_year: int = 2023
    exclude_models: frozenset[str] = frozenset({"Sprinter"})
    good_threshold: float = 7.0
    debug: bool = False
    headless: bool = True
    chrome_binary: str | None = None
    profile_dir: Path | None = None

    def accepts(self, sel: Selection) -> bool:
        return sel.model not in self.exclude_models and (sel.year is None or int(sel.year) >= self.min_year)
