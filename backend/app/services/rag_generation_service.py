"""Grounded RAG query orchestration, schema validation, and DB persistence."""

from dataclasses import dataclass
from decimal import Decimal
import hashlib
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
from app.models.rag import AiCitation, AiQuery, AiResponse, RetrievalRun
from app.rag.context.builder import assemble_rag_context
from app.rag.generation.schemas import (
    DraftCitation,
    DraftGenerationOutput,
    DraftStructuredReference,
    validate_draft_generation_output,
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
    citations: list[DraftCitation]
    structured_references: list[DraftStructuredReference]
    model_metadata: ModelRuntimeMetadata


class GroundedGenerationService:
    """Coordinates authorized retrieval, context assembly, generation, and persistence."""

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
    ) -> QueryExecutionResult:
        """Retrieve authorized patient evidence and generate a schema-validated answer."""
        bundle = self.retrieval_service.retrieve_patient_context(
            hospital_id=hospital_id,
            patient_id=patient_id,
            question=question,
            include_structured_records=include_structured_records,
            top_k=top_k,
        )

        self._set_tenant_context(hospital_id)
        query_id = uuid4()
        q_hash = hashlib.sha256(
            bundle.plan.normalized_question.encode("utf-8")
        ).hexdigest()

        ai_query = AiQuery(
            id=query_id,
            hospital_id=hospital_id,
            user_id=user_id,
            patient_id=patient_id,
            task_type=bundle.plan.task_type,
            question_text=bundle.plan.normalized_question,
            question_sha256=q_hash,
            include_structured_records=include_structured_records,
        )
        retrieval_run = RetrievalRun(
            id=uuid4(),
            hospital_id=hospital_id,
            ai_query_id=query_id,
            retriever_version=bundle.retriever_version,
            chunk_count=len(bundle.evidence_chunks),
            structured_record_count=len(bundle.structured_records),
            retrieval_ms=Decimal(str(bundle.retrieval_ms)),
            filters_json={
                "patient_id": str(patient_id),
                "task_type": bundle.plan.task_type,
                "warnings": list(bundle.warnings),
            },
        )
        self.db.add(ai_query)
        self.db.flush()
        self.db.add(retrieval_run)

        meta = self.model_gateway.metadata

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
            )

        context = assemble_rag_context(
            bundle, max_context_chars=self.settings.LLM_MAX_CONTEXT_CHARS
        )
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
            fail_resp = AiResponse(
                id=uuid4(),
                hospital_id=hospital_id,
                ai_query_id=query_id,
                model_id=meta.model_id,
                model_revision=meta.model_revision,
                prompt_version=meta.prompt_version,
                status="failed",
                evidence_status="insufficient_evidence",
                answer_text="Generation model runtime is unavailable.",
                limitations_json=["Model runtime unavailable or timed out."],
                response_json={"error_code": "MODEL_UNAVAILABLE"},
            )
            self.db.add(fail_resp)
            self.db.commit()
            raise AppError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="MODEL_UNAVAILABLE",
                message="The language model runtime is currently unavailable or timed out.",
            ) from exc
        except ModelInvalidOutputError:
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
            )

        merged_limitations = list(
            dict.fromkeys([*context.inherited_limitations, *draft.limitations])
        )
        if not meta.verified and meta.verification_note:
            merged_limitations.append(meta.verification_note)

        resp_status = (
            "abstained"
            if draft.evidence_status == "insufficient_evidence"
            else "completed"
        )
        ai_resp = AiResponse(
            id=uuid4(),
            hospital_id=hospital_id,
            ai_query_id=query_id,
            model_id=meta.model_id,
            model_revision=meta.model_revision,
            prompt_version=meta.prompt_version,
            status=resp_status,
            evidence_status=draft.evidence_status,
            answer_text=draft.answer,
            limitations_json=merged_limitations,
            response_json={
                "evidence_status": draft.evidence_status,
                "answer": draft.answer,
                "limitations": merged_limitations,
                "citations": [c.model_dump(mode="json") for c in draft.citations],
                "structured_references": [
                    r.model_dump(mode="json") for r in draft.structured_references
                ],
            },
        )
        self.db.add(ai_resp)
        self.db.flush()

        # Record citations matching chunks actually present in the authorized retrieval bundle
        allowed_chunk_ids = {c.chunk_id for c in bundle.evidence_chunks}
        for cite in draft.citations:
            if cite.chunk_id not in allowed_chunk_ids:
                continue
            q_sha = hashlib.sha256(cite.quote.encode("utf-8")).hexdigest()
            self.db.add(
                AiCitation(
                    id=uuid4(),
                    hospital_id=hospital_id,
                    ai_response_id=ai_resp.id,
                    document_chunk_id=cite.chunk_id,
                    document_version_id=cite.document_version_id,
                    page_number=cite.page_number,
                    quote_text=cite.quote,
                    quote_hash=q_sha,
                    verified=False,
                )
            )

        self.db.commit()
        return QueryExecutionResult(
            query_id=query_id,
            response_id=ai_resp.id,
            patient_id=patient_id,
            status=resp_status,
            evidence_status=draft.evidence_status,
            answer=draft.answer,
            limitations=merged_limitations,
            citations=draft.citations,
            structured_references=draft.structured_references,
            model_metadata=meta,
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
