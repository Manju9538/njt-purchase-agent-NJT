"""Config loader: config/njt.yaml → typed settings, plus a config_hash stored on every record.
Secrets come from .env separately (Secrets) and never enter the hash.

Only the sections a milestone uses are typed; the rest load as plain dicts until their milestone.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "njt.yaml"


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    provider: Literal["openai"] = "openai"
    model: str | None = None
    document_model: str | None = None
    compare_model: str | None = None
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = None
    temperature: float | None = None
    prompt_cache: Literal["explicit", "implicit", "off"] = "explicit"
    max_output_tokens: int = 4000
    pdf_detail: Literal["auto", "low", "high"] = "high"
    input_cost_usd_per_mtok: float | None = None
    cached_input_cost_usd_per_mtok: float | None = None
    cache_write_cost_usd_per_mtok: float | None = None
    output_cost_usd_per_mtok: float | None = None
    usd_to_inr: float | None = None


class ExtractionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previous_messages_context: int = 8


class PricingExtrasConfig(BaseModel):
    """NJT's quotation-skill rules the template doesn't apply (questions.md P19). Off → Mac and
    Chromebook offers go to Ask NJT; a GPU is ignored, as the template does."""

    model_config = ConfigDict(extra="forbid")

    mac: bool = True
    chromebook: bool = True
    gpu: bool = True


class PricingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["xlsx", "sheets_api"] = "xlsx"
    template_path: Path = Path("data/raw/pricing/roce/NJ Quotation Template - ROCE.xlsx")
    sheet_dir: Path = Path("data/raw/pricing/legacy/")
    master_sheet_id: str | None = None
    rules_confirmed: bool = False
    tolerance_pct: float = 5
    target_includes_gst: bool = True
    njt_gst_rate: float = 0.18
    gst_compare_divisors: dict[str, float] = {"cash": 1.0, "plus_gst": 1.0, "incl_gst": 1.09, "unknown": 1.0}
    priced_brands: list[str] = ["Dell", "HP", "Lenovo"]
    ram_ddr4_from_gen: int = 6
    ram_ddr5_from_gen: int = 13
    storage_ssd_sizes_gb: list[float] = [128, 240, 256, 480, 512]
    storage_hdd_sizes_gb: list[float] = [160, 320, 500, 750, 1000]
    storage_250_ssd_from_gen: int = 10
    extras: PricingExtrasConfig = PricingExtrasConfig()
    import_condition_basis: Literal["grade_a", "as_is"] = "grade_a"
    ask_gst_terms: bool = True
    ram_type_rule: Literal["sheet_gen_rule"] = "sheet_gen_rule"
    below_8th_untyped_ram: Literal[
        "price_both_then_ask", "assume_ddr3", "assume_ddr4", "always_ask"
    ] = "price_both_then_ask"
    storage_512_label: Literal["ssd_when_ssd_or_unknown", "plain_when_hdd_or_unknown"] = (
        "ssd_when_ssd_or_unknown"
    )
    missing_cpu_gen: Literal["ask", "use_generic_row"] = "ask"
    missing_screen: Literal["sheet_blank", "ask"] = "ask"
    unknown_device_type: Literal["laptop", "ask"] = "ask"
    upgrade_policy: Literal["full_value", "cap_at_requirement"] = "full_value"
    condition_attribute_pricing: Literal["none"] = "none"
    plausible_unit_price_inr: tuple[int, int] = (3000, 150000)
    price_shorthand_k_threshold: int = 1000


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        yaml_file=CONFIG_PATH, yaml_file_encoding="utf-8", extra="allow"
    )

    llm: LLMConfig
    extraction: ExtractionConfig
    pricing: PricingConfig
    senders: dict[str, Any] = {}
    versions: dict[str, Any]

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # YAML only for now; .env secrets join when a milestone needs them (A4/A5).
        return (init_settings, YamlConfigSettingsSource(settings_cls))

    @property
    def config_hash(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()[:12]

    @property
    def pipeline_version(self) -> str:
        return str(self.versions["pipeline_version"])


class Secrets(BaseSettings):
    """API keys from .env (or the environment). Kept out of Settings so they never enter config_hash."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: SecretStr | None = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_secrets() -> Secrets:
    return Secrets()
