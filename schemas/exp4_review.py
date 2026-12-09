"""Additive, internal exp4 read contract. Existing candidate DTOs are unchanged."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from schemas.dto import HashToken, UUIDText
from schemas.multi_event import MultiEventCandidateSummary, ShortText


class Exp4Query(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUIDText = Field(alias="tenantId")
    supplier_namespace: ShortText = Field(alias="supplierNamespace")
    ledger_version_set_digest: HashToken = Field(alias="ledgerVersionSetDigest")
    hmac_key_version: ShortText = Field(alias="hmacKeyVersion")
    cursor: str | None = Field(default=None, pattern=r"^\d+$", max_length=10)
    limit: int = Field(default=100, ge=1, le=500)


class Exp4SourceScore(BaseModel):
    candidateId: str
    score: float = Field(ge=0, le=1, allow_inf_nan=False)


class Exp4ScoreBreakdown(BaseModel):
    sourceScore: float = Field(ge=0, le=1, allow_inf_nan=False)
    verifiedExcessAccountFraction: float = Field(ge=0, le=1, allow_inf_nan=False)
    memberCount: int = Field(ge=2)
    accountsWithVerifiedQuantity: int = Field(ge=0)
    accountsWithVerifiedExcess: int = Field(ge=0)
    accountsWithRepeatedVerifiedExcess: int = Field(ge=0)
    verifiedActiveAccountScopePairs: int = Field(ge=0)
    verifiedExcessAccountScopePairs: int = Field(ge=0)
    sourceScopeCount: int = Field(ge=1)
    verifiedScopeCount: int = Field(ge=0)
    quantityEvidenceStatus: Literal[
        "UNAVAILABLE", "COMPLETE_SOURCE_SCOPE_EVIDENCE", "PARTIAL_OBSERVED_LOWER_BOUND",
    ]


class Exp4ReviewUnit(BaseModel):
    rank: int = Field(ge=1)
    candidateId: str = Field(pattern=r"^review-[a-f0-9]{64}$")
    score: float = Field(ge=0, le=1, allow_inf_nan=False)
    v1Score: float = Field(ge=0, le=1, allow_inf_nan=False)
    priorityBand: Literal["HIGH", "MEDIUM", "LOW"]
    representativeCandidateId: str
    sourceCandidateIds: list[str]
    sourceScores: list[Exp4SourceScore]
    kind: Literal["COMPOSITE_REVIEW_SCOPE", "SINGLE_CANDIDATE_REVIEW_SCOPE"]
    scoreMeaning: Literal["RESEARCH_RANK_MEAN_V1_MAX_SCORE_AND_VERIFIED_EXCESS_ACCOUNT_FRACTION"]
    scoreVersion: Literal["exp4-v2-verified-excess-rank"]
    priorityBandMeaning: Literal["INHERITED_V1_SOURCE_BAND_NOT_V2_BAND"]
    scoreBreakdownV2: Exp4ScoreBreakdown


class Exp4Page(BaseModel):
    jobId: UUIDText
    ledgerVersionSetDigest: HashToken
    scoreVersion: Literal["exp4-v2-verified-excess-rank"] = "exp4-v2-verified-excess-rank"
    groupingVersion: Literal["exp4-minimal-review-v1"] = "exp4-minimal-review-v1"
    cursor: str | None
    nextCursor: str | None
    totalCount: int = Field(ge=0)


class Exp4ReviewPage(Exp4Page):
    records: list[Exp4ReviewUnit]


class Exp4MemberPage(Exp4Page):
    candidateId: str
    records: list[HashToken]


class Exp4SourcePage(Exp4Page):
    candidateId: str
    records: list[MultiEventCandidateSummary]
