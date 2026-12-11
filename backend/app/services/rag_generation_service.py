"""Grounded RAG query orchestration, schema validation, and DB persistence."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import logging
import re
import time
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.ai.gateway.base import (
    GenerationRequest,
    ModelGatewayProtocol,
    ModelInvalidOutputError,
    ModelRuntimeMetadata,
    ModelTimeoutError,
    ModelUnavailableError,
)
from app.ai.prompts.grounded_emr import (
    GROUNDED_SYSTEM_PROMPT,
    build_grounded_user_prompt,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.metrics import metrics_registry

logger = logging.getLogger(__name__)
from app.guardrails.output.validator import validate_generated_output
from app.models.rag import AiCitation, AiQuery, AiResponse, RetrievalRun
from app.rag.context.builder import assemble_rag_context
from app.rag.generation.schemas import (
    DraftGenerationOutput,
    DraftStructuredReference,
    validate_draft_generation_output,
)
from app.rag.retrieval.rewriter import ConversationTurn, QueryRewriteResult
from app.rag.retrieval.structured import calculate_age_years
from app.rag.validation.citation_resolver import (
    ServerCitationResolver,
    VerifiedCitation,
)
from app.services.retrieval_service import AuthorizedRetrievalService


@dataclass(frozen=True)
class QueryExecutionResult:
    """Structured query result returned by GroundedGenerationService."""

    query_id: UUID
    response_id: UUID
    patient_id: UUID
    status: str
    evidence_status: str
    answer: str
    limitations: list[str]
    citations: list[VerifiedCitation]
    structured_references: list[DraftStructuredReference]
    model_metadata: ModelRuntimeMetadata
    guardrail_flags: list[str] = ()  # type: ignore[assignment]
    clarification_required: bool = False
    rewrite_result: QueryRewriteResult | None = None


class GroundedGenerationService:
    """Coordinates authorized retrieval, context assembly, generation, and persistence."""

    @staticmethod
    def _build_deterministic_demographic_draft(
        *,
        question: str,
        structured_records: Sequence[object],
    ) -> DraftGenerationOutput | None:
        """Resolve patient demographic queries directly from authorized structured Patient data."""
        patient_rec = next(
            (r for r in structured_records if getattr(r, "record_type", None) == "patient"),
            None,
        )
        if patient_rec is None:
            return None

        data: dict[str, object] = getattr(patient_rec, "data", {}) or {}
        record_id = getattr(patient_rec, "record_id")
        ref = DraftStructuredReference(record_type="patient", record_id=record_id)

        dob_raw = data.get("date_of_birth")
        ref_date_raw = data.get("age_reference_date")
        age_years = data.get("calculated_age_years")
        if age_years is None and dob_raw:
            age_years = calculate_age_years(str(dob_raw))

        q_low = question.lower()
        asks_age = bool(re.search(r"\b(age|how\s+old|years\s+old)\b", q_low))
        asks_dob = bool(re.search(r"\b(date\s+of\s+birth|dob|birth\s*date|birthday)\b", q_low))
        asks_sex = bool(re.search(r"\b(sex|gender)\b", q_low))
        asks_mrn = bool(re.search(r"\b(mrn|medical\s+record\s+number)\b", q_low))
        asks_name = bool(re.search(r"\b(name)\b", q_low))
        asks_general = not any((asks_age, asks_dob, asks_sex, asks_mrn, asks_name))

        parts: list[str] = []
        limits: list[str] = []

        if asks_age or asks_general:
            if age_years is not None and dob_raw:
                basis = data.get("age_basis")
                ref_label = (
                    f"as of encounter date {ref_date_raw}"
                    if basis == "encounter_date" and ref_date_raw
                    else (f"as of {ref_date_raw}" if ref_date_raw else "calculated from date of birth")
                )
                parts.append(
                    f"Patient age is {age_years} years (calculated from date of birth {dob_raw}, {ref_label})."
                )
            elif asks_age and not any((asks_dob, asks_sex, asks_mrn, asks_name)):
                return DraftGenerationOutput(
                    evidence_status="insufficient_evidence",
                    answer="Unable to determine patient age because a valid date of birth is not available in the patient record.",
                    limitations=[
                        "Patient date_of_birth is missing or invalid in structured EMR records; age was not inferred from other clinical text."
                    ],
                    citations=[],
                    structured_references=[ref],
                )
            else:
                limits.append("Valid date_of_birth is not available to calculate age.")

        if asks_dob or asks_general:
            if dob_raw:
                parts.append(f"Date of birth: {dob_raw}.")
            else:
                limits.append("Date of birth is not available in the structured patient record.")

        if asks_sex or asks_general:
            sex_val = data.get("sex")
            if sex_val:
                parts.append(f"Documented sex: {sex_val}.")
            else:
                limits.append("Patient sex is not available in the structured patient record.")

        if asks_name or asks_general:
            first = str(data.get("first_name") or "").strip()
            last = str(data.get("last_name") or "").strip()
            full_name = f"{first} {last}".strip()
            if full_name:
                parts.append(f"Patient name: {full_name}.")

        if asks_mrn or asks_general:
            mrn = data.get("medical_record_number")
            if mrn:
                parts.append(f"Medical record number (MRN): {mrn}.")

        if not parts:
            return DraftGenerationOutput(
                evidence_status="insufficient_evidence",
                answer="Requested patient demographic information is not available in the structured patient record.",
                limitations=limits or ["No matching demographic fields found."],
                citations=[],
                structured_references=[ref],
            )

        return DraftGenerationOutput(
            evidence_status="partial_evidence" if limits else "answered",
            answer=" ".join(parts),
            limitations=limits,
            citations=[],
            structured_references=[ref],
        )

    def __init__(
        self,
        *,
        db: Session,
        retrieval_service: AuthorizedRetrievalService,
        model_gateway: ModelGatewayProtocol,
        settings: Settings,
    ) -> None:
        self.db = db
        self.retrieval_service = retrieval_service
        self.model_gateway = model_gateway
        self.settings = settings
        self.citation_resolver = ServerCitationResolver(db)

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def execute_patient_query(
        self,
        *,
        hospital_id: UUID,
        user_id: UUID,
        patient_id: UUID,
        question: str,
        include_structured_records: bool = True,
        top_k: int = 8,
        conversation_history: Sequence[ConversationTurn] = (),
        encounter_id: UUID | None = None,
    ) -> QueryExecutionResult:
        """Retrieve authorized patient evidence and generate a schema-validated answer."""
        ret_kwargs: dict[str, object] = {
            "hospital_id": hospital_id,
            "patient_id": patient_id,
            "question": question,
            "include_structured_records": include_structured_records,
            "top_k": top_k,
        }
        if conversation_history:
            ret_kwargs["conversation_history"] = conversation_history
        if encounter_id is not None:
            ret_kwargs["encounter_id"] = encounter_id
        bundle = self.retrieval_service.retrieve_patient_context(**ret_kwargs)  # type: ignore[arg-type]

        self._set_tenant_context(hospital_id)
        query_id = uuid4()
        original_question = (
            bundle.rewrite_result.original_query
            if bundle.rewrite_result is not None
            else bundle.plan.normalized_question
        )
        q_hash = hashlib.sha256(original_question.encode("utf-8")).hexdigest()

        ai_query = AiQuery(
            id=query_id,
            hospital_id=hospital_id,
            user_id=user_id,
            patient_id=patient_id,
            task_type=bundle.plan.task_type,
            question_text=original_question,
            question_sha256=q_hash,
            include_structured_records=include_structured_records,
        )
        filters_meta: dict[str, object] = {
            "patient_id": str(patient_id),
            "task_type": bundle.plan.task_type,
            "retrieval_strategy": bundle.retrieval_strategy,
            "warnings": list(bundle.warnings),
        }
        if bundle.rewrite_result is not None:
            filters_meta["rewrite"] = {
                "original_query": bundle.rewrite_result.original_query,
                "rewritten_query": bundle.rewrite_result.rewritten_query,
                "rewrite_mode": bundle.rewrite_result.rewrite_mode,
                "clarification_required": bundle.rewrite_result.clarification_required,
                "encounter_id": (
                    str(bundle.rewrite_result.encounter_id)
                    if bundle.rewrite_result.encounter_id
                    else None
                ),
            }
        retrieval_run = RetrievalRun(
            id=uuid4(),
            hospital_id=hospital_id,
            ai_query_id=query_id,
            retriever_version=bundle.retriever_version,
            chunk_count=len(bundle.evidence_chunks),
            structured_record_count=len(bundle.structured_records),
            retrieval_ms=Decimal(str(bundle.retrieval_ms)),
            filters_json=filters_meta,
        )
        self.db.add(ai_query)
        self.db.flush()
        self.db.add(retrieval_run)

        meta = self.model_gateway.metadata

        # Clarification short-circuit when query is too ambiguous to rewrite safely
        if bundle.rewrite_result is not None and bundle.rewrite_result.clarification_required:
            clarify_msg = (
                bundle.rewrite_result.clarification_question
                or "Your question is ambiguous. Please specify which measurement, medication, or record you mean."
            )
            limitations = [
                "Clarification required before retrieval: query target could not be safely resolved without guessing."
            ]
            ai_resp = AiResponse(
                id=uuid4(),
                hospital_id=hospital_id,
                ai_query_id=query_id,
                model_id=meta.model_id,
                model_revision=meta.model_revision,
                prompt_version=meta.prompt_version,
                status="abstained",
                evidence_status="insufficient_evidence",
                answer_text=clarify_msg,
                limitations_json=limitations,
                response_json={
                    "evidence_status": "insufficient_evidence",
                    "clarification_required": True,
                    "limitations": limitations,
                    "guardrail_flags": ["CLARIFICATION_REQUIRED"],
                    "citations": [],
                    "structured_references": [],
                },
            )
            self.db.add(ai_resp)
            self.db.commit()
            return QueryExecutionResult(
                query_id=query_id,
                response_id=ai_resp.id,
                patient_id=patient_id,
                status="abstained",
                evidence_status="insufficient_evidence",
                answer=clarify_msg,
                limitations=limitations,
                citations=[],
                structured_references=[],
                model_metadata=meta,
                guardrail_flags=["CLARIFICATION_REQUIRED"],
                clarification_required=True,
                rewrite_result=bundle.rewrite_result,
            )

        # Deterministic insufficient-evidence short-circuit when no evidence was retrieved
        if not bundle.structured_records and not bundle.evidence_chunks:
            limitations = [
                "No authorized structured EMR records or document chunks matched this patient query."
            ]
            ai_resp = AiResponse(
                id=uuid4(),
                hospital_id=hospital_id,
                ai_query_id=query_id,
                model_id=meta.model_id,
                model_revision=meta.model_revision,
                prompt_version=meta.prompt_version,
                status="abstained",
                evidence_status="insufficient_evidence",
                answer_text="Insufficient authorized patient evidence was found to answer this question.",
                limitations_json=limitations,
                response_json={
                    "evidence_status": "insufficient_evidence",
                    "limitations": limitations,
                    "citations": [],
                    "structured_references": [],
                },
            )
            self.db.add(ai_resp)
            self.db.commit()
            return QueryExecutionResult(
                query_id=query_id,
                response_id=ai_resp.id,
                patient_id=patient_id,
                status="abstained",
                evidence_status="insufficient_evidence",
                answer=ai_resp.answer_text,
                limitations=limitations,
                citations=[],
                structured_references=[],
                model_metadata=meta,
                guardrail_flags=[],
                clarification_required=False,
                rewrite_result=bundle.rewrite_result,
            )

        context = assemble_rag_context(
            bundle, max_context_chars=self.settings.LLM_MAX_CONTEXT_CHARS
        )
        gen_started = time.perf_counter()
        demographic_draft = (
            self._build_deterministic_demographic_draft(
                question=bundle.plan.normalized_question,
                structured_records=bundle.structured_records,
            )
            if bundle.plan.task_type == "demographic_lookup"
            else None
        )
        if demographic_draft is not None:
            draft = demographic_draft
        else:
            gen_request = GenerationRequest(
                system_prompt=GROUNDED_SYSTEM_PROMPT,
                user_prompt=build_grounded_user_prompt(
                    question=bundle.plan.normalized_question,
                    formatted_context=context.formatted_text,
                ),
                max_tokens=self.settings.LLM_MAX_TOKENS,
                temperature=self.settings.LLM_TEMPERATURE,
                timeout_seconds=self.settings.LLM_TIMEOUT_SECONDS,
                response_schema=DraftGenerationOutput.model_json_schema(),
            )

            try:
                gen_response = self.model_gateway.generate(gen_request)
                draft = validate_draft_generation_output(
                    gen_response.structured_payload
                    if gen_response.structured_payload is not None
                    else gen_response.raw_text
                )
            except (ModelTimeoutError, ModelUnavailableError) as exc:
                is_timeout = isinstance(exc, ModelTimeoutError)
                error_code = "MODEL_TIMEOUT" if is_timeout else "MODEL_UNAVAILABLE"
                http_status = (
                    status.HTTP_504_GATEWAY_TIMEOUT
                    if is_timeout
                    else status.HTTP_503_SERVICE_UNAVAILABLE
                )
                fail_answer = (
                    "Generation model runtime timed out."
                    if is_timeout
                    else "Generation model runtime is unavailable."
                )
                fail_limitation = (
                    "Model generation exceeded the configured timeout before completing."
                    if is_timeout
                    else "Model runtime is currently unavailable."
                )
                fail_message = (
                    "The language model runtime timed out before completing generation."
                    if is_timeout
                    else "The language model runtime is currently unavailable."
                )
                gen_duration_ms = round((time.perf_counter() - gen_started) * 1000, 2)
                metrics_registry.record_rag_generation(
                    provider=meta.provider,
                    status="failed",
                    evidence_status="insufficient_evidence",
                    duration_ms=gen_duration_ms,
                )
                logger.error(
                    "Grounded generation failed due to model runtime timeout"
                    if is_timeout
                    else "Grounded generation failed due to model runtime outage",
                    extra={
                        "hospital_id": str(hospital_id),
                        "query_id": str(query_id),
                        "provider": meta.provider,
                        "model_id": meta.model_id,
                        "error_type": exc.__class__.__name__,
                        "error_code": error_code,
                        "duration_ms": gen_duration_ms,
                    },
                )
                preserved_chunk_ids = [str(c.chunk_id) for c in bundle.evidence_chunks]
                preserved_structured_refs = [
                    {"record_type": r.record_type, "record_id": str(r.record_id)}
                    for r in bundle.structured_records
                ]
                fail_resp = AiResponse(
                    id=uuid4(),
                    hospital_id=hospital_id,
                    ai_query_id=query_id,
                    model_id=meta.model_id,
                    model_revision=meta.model_revision,
                    prompt_version=meta.prompt_version,
                    status="failed",
                    evidence_status="insufficient_evidence",
                    answer_text=fail_answer,
                    limitations_json=[fail_limitation],
                    response_json={
                        "error_code": error_code,
                        "failure_stage": "generation",
                        "retrieval_preserved": True,
                        "chunk_count": len(bundle.evidence_chunks),
                        "structured_record_count": len(bundle.structured_records),
                        "retrieved_chunk_ids": preserved_chunk_ids,
                        "structured_references": preserved_structured_refs,
                    },
                )
                self.db.add(fail_resp)
                self.db.commit()
                raise AppError(
                    status_code=http_status,
                    code=error_code,
                    message=fail_message,
                    details=[
                        {
                            "failure_stage": "generation",
                            "query_id": str(query_id),
                            "retrieval_preserved": True,
                            "chunk_count": len(bundle.evidence_chunks),
                            "structured_record_count": len(bundle.structured_records),
                        }
                    ],
                ) from exc
            except ModelInvalidOutputError:
                gen_duration_ms = round((time.perf_counter() - gen_started) * 1000, 2)
                metrics_registry.record_rag_generation(
                    provider=meta.provider,
                    status="abstained",
                    evidence_status="insufficient_evidence",
                    duration_ms=gen_duration_ms,
                )
                logger.warning(
                    "Grounded generation abstained due to invalid model output schema",
                    extra={
                        "hospital_id": str(hospital_id),
                        "query_id": str(query_id),
                        "provider": meta.provider,
                        "model_id": meta.model_id,
                        "duration_ms": gen_duration_ms,
                    },
                )
                abstain_limits = list(context.inherited_limitations) + [
                    "Model output failed strict structured schema validation; unvalidated output was withheld."
                ]
                abstain_resp = AiResponse(
                    id=uuid4(),
                    hospital_id=hospital_id,
                    ai_query_id=query_id,
                    model_id=meta.model_id,
                    model_revision=meta.model_revision,
                    prompt_version=meta.prompt_version,
                    status="abstained",
                    evidence_status="insufficient_evidence",
                    answer_text="Unable to produce a validated grounded response from the model output.",
                    limitations_json=abstain_limits,
                    response_json={"error_code": "INVALID_MODEL_OUTPUT"},
                )
                self.db.add(abstain_resp)
                self.db.commit()
                return QueryExecutionResult(
                    query_id=query_id,
                    response_id=abstain_resp.id,
                    patient_id=patient_id,
                    status="abstained",
                    evidence_status="insufficient_evidence",
                    answer=abstain_resp.answer_text,
                    limitations=abstain_limits,
                    citations=[],
                    structured_references=[],
                    model_metadata=meta,
                    guardrail_flags=["INVALID_MODEL_OUTPUT"],
                )

        # Server-side citation provenance verification and output guardrails
        citation_report = self.citation_resolver.resolve_and_verify(
            hospital_id=hospital_id,
            patient_id=patient_id,
            proposed_citations=draft.citations,
            bundle=bundle,
        )
        verified_refs, rejected_ref_count = (
            self.citation_resolver.verify_structured_references(
                proposed_refs=draft.structured_references,
                bundle=bundle,
            )
        )
        inherited_limits = list(context.inherited_limitations)
        if demographic_draft is None and not meta.verified and meta.verification_note:
            inherited_limits.append(meta.verification_note)

        guardrail_res = validate_generated_output(
            draft=draft,
            bundle=bundle,
            citation_report=citation_report,
            verified_structured_refs=verified_refs,
            rejected_structured_count=rejected_ref_count,
            inherited_limitations=inherited_limits,
        )

        ai_resp = AiResponse(
            id=uuid4(),
            hospital_id=hospital_id,
            ai_query_id=query_id,
            model_id=meta.model_id,
            model_revision=meta.model_revision,
            prompt_version=meta.prompt_version,
            status=guardrail_res.status,
            evidence_status=guardrail_res.evidence_status,
            answer_text=guardrail_res.answer,
            limitations_json=guardrail_res.limitations,
            response_json={
                "evidence_status": guardrail_res.evidence_status,
                "answer": guardrail_res.answer,
                "limitations": guardrail_res.limitations,
                "guardrail_flags": guardrail_res.guardrail_flags,
                "citations": [
                    {
                        "chunk_id": str(c.chunk_id),
                        "document_id": str(c.document_id),
                        "document_version_id": str(c.document_version_id),
                        "page_number": c.page_number,
                        "quote": c.quote,
                        "verified": True,
                    }
                    for c in guardrail_res.verified_citations
                ],
                "structured_references": [
                    r.model_dump(mode="json")
                    for r in guardrail_res.verified_structured_references
                ],
            },
        )
        self.db.add(ai_resp)
        self.db.flush()

        for cite in guardrail_res.verified_citations:
            self.db.add(
                AiCitation(
                    id=uuid4(),
                    hospital_id=hospital_id,
                    ai_response_id=ai_resp.id,
                    document_chunk_id=cite.chunk_id,
                    document_version_id=cite.document_version_id,
                    page_number=cite.page_number,
                    quote_text=cite.quote,
                    quote_hash=cite.quote_hash,
                    verified=True,
                )
            )

        self.db.commit()
        gen_duration_ms = round((time.perf_counter() - gen_started) * 1000, 2)
        metrics_registry.record_rag_generation(
            provider=meta.provider,
            status=guardrail_res.status,
            evidence_status=guardrail_res.evidence_status,
            duration_ms=gen_duration_ms,
        )
        logger.info(
            "Grounded generation completed",
            extra={
                "hospital_id": str(hospital_id),
                "query_id": str(query_id),
                "provider": meta.provider,
                "model_id": meta.model_id,
                "generation_status": guardrail_res.status,
                "evidence_status": guardrail_res.evidence_status,
                "verified_citation_count": len(guardrail_res.verified_citations),
                "guardrail_flags": guardrail_res.guardrail_flags,
                "duration_ms": gen_duration_ms,
            },
        )
        return QueryExecutionResult(
            query_id=query_id,
            response_id=ai_resp.id,
            patient_id=patient_id,
            status=guardrail_res.status,
            evidence_status=guardrail_res.evidence_status,
            answer=guardrail_res.answer,
            limitations=guardrail_res.limitations,
            citations=guardrail_res.verified_citations,
            structured_references=guardrail_res.verified_structured_references,
            model_metadata=meta,
            guardrail_flags=guardrail_res.guardrail_flags,
            clarification_required=False,
            rewrite_result=bundle.rewrite_result,
        )

    def get_query_result(
        self, *, hospital_id: UUID, query_id: UUID
    ) -> tuple[AiQuery, AiResponse]:
        """Fetch an authorized persisted query and its latest response."""
        self._set_tenant_context(hospital_id)
        query = self.db.execute(
            select(AiQuery)
            .options(selectinload(AiQuery.responses).selectinload(AiResponse.citations))
            .where(
                AiQuery.hospital_id == hospital_id,
                AiQuery.id == query_id,
            )
        ).scalar_one_or_none()
        if query is None or not query.responses:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="AI query result was not found.",
            )
        latest_resp = sorted(query.responses, key=lambda r: r.created_at)[-1]
        return query, latest_resp

    def list_queries(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[tuple[AiQuery, AiResponse | None]]:
        """List recent tenant-scoped AI queries and their latest responses."""
        self._set_tenant_context(hospital_id)
        stmt = (
            select(AiQuery)
            .options(selectinload(AiQuery.responses).selectinload(AiResponse.citations))
            .where(AiQuery.hospital_id == hospital_id)
            .order_by(AiQuery.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if patient_id is not None:
            stmt = stmt.where(AiQuery.patient_id == patient_id)
        queries = list(self.db.execute(stmt).scalars().all())
        results: list[tuple[AiQuery, AiResponse | None]] = []
        for q in queries:
            latest = sorted(q.responses, key=lambda r: r.created_at)[-1] if q.responses else None
            results.append((q, latest))
        return results
