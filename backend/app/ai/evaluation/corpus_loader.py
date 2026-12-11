"""Isolated synthetic corpus loader, in-memory DB session, and ephemeral Chroma index."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

import chromadb
from sqlalchemy import text as sa_text

from app.ai.evaluation.schemas import (
    EvalCase,
    EvalCaseDataset,
    EvalCorpusDataset,
    EvalExpectedEvidence,
)
from app.core.config import Settings
from app.models.clinical import Encounter, Patient
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentChunkPage,
    DocumentPage,
    DocumentVersion,
)
from app.processing.chunking.chunker import PageTextInput, StructureAwareChunker
from app.rag.context.contradictions import detect_bundle_conflicts, filter_relevant_conflicts
from app.rag.context.temporal import analyze_temporal_query, annotate_temporal_chunks
from app.rag.embeddings.adapter import EmbeddingAdapterProtocol
from app.rag.indexing.chroma_store import ChromaVectorIndex
from app.rag.retrieval.hybrid import RETRIEVER_VERSION, RetrievedEvidenceChunk
from app.rag.retrieval.planner import plan_patient_query
from app.rag.retrieval.structured import StructuredRetriever
from app.services.retrieval_service import RetrievalBundle
from app.services.vector_index_service import VectorIndexService

EVAL_UUID_NAMESPACE = UUID("8b7d4c10-5c11-4f88-9e22-7a91c3e20000")
DEFAULT_DATASETS_DIR = Path(__file__).resolve().parents[3] / "eval" / "datasets"


def eval_uuid(key: str) -> UUID:
    """Return a deterministic UUIDv5 for a synthetic evaluation entity."""
    return uuid5(EVAL_UUID_NAMESPACE, key)


def _norm_text(value: str) -> str:
    return " ".join(value.lower().split())


class _FakeEvalResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = list(rows)

    def scalar_one_or_none(self) -> object | None:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> object:
        return self._rows[0]

    def first(self) -> object | None:
        return self._rows[0] if self._rows else None

    def scalars(self) -> "_FakeEvalResult":
        return self

    def all(self) -> list[object]:
        return list(self._rows)


class EvalMemorySession:
    """Isolated in-memory DB session enforcing tenant/patient boundaries without live DB writes."""

    def __init__(
        self,
        *,
        patients: list[Patient],
        encounters: list[Encounter],
        documents: list[Document],
        versions: list[DocumentVersion],
        pages: list[DocumentPage],
        chunks: list[DocumentChunk],
    ) -> None:
        self.patients = {p.id: p for p in patients}
        self.encounters = encounters
        self.documents = {d.id: d for d in documents}
        self.versions = {v.id: v for v in versions}
        self.pages = pages
        self.chunks = chunks
        self.active_hospital_id: str | None = None
        self.persisted_ai_objects: list[object] = []

    def add(self, obj: object) -> None:
        # Keep AI query/response audit objects strictly in memory
        self.persisted_ai_objects.append(obj)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass

    @staticmethod
    def _extract_hospital_patient(bound: dict[str, object]) -> tuple[UUID | None, UUID | None]:
        hid: UUID | None = None
        pid: UUID | None = None
        for k, v in bound.items():
            if "hospital_id" in k and isinstance(v, UUID):
                hid = v
            elif "patient_id" in k and isinstance(v, UUID):
                pid = v
        return hid, pid

    def execute(self, stmt, params=None) -> _FakeEvalResult:
        sql = str(stmt)
        if "set_config" in sql:
            if params and "hid" in params:
                self.active_hospital_id = str(params["hid"])
            return _FakeEvalResult([])

        compiled = stmt.compile()
        bound = compiled.params

        if "FROM patients" in sql and "count(" not in sql.lower():
            hid = next((v for k, v in bound.items() if "hospital_id" in k and isinstance(v, UUID)), None)
            pid = next(
                (v for k, v in bound.items() if k.startswith("id") and isinstance(v, UUID)),
                None,
            )
            p = self.patients.get(pid) if pid else None
            if p is not None and (hid is None or p.hospital_id == hid):
                return _FakeEvalResult([p])
            return _FakeEvalResult([])

        if "count(" in sql.lower():
            return _FakeEvalResult([1])

        if "FROM appointments" in sql:
            return _FakeEvalResult([])

        if "FROM encounters" in sql:
            hid, pid = self._extract_hospital_patient(bound)
            return _FakeEvalResult(
                [e for e in self.encounters if e.hospital_id == hid and e.patient_id == pid]
            )

        if "FROM clinical_notes" in sql:
            return _FakeEvalResult([])

        if "FROM documents" in sql and "FROM document_chunks" not in sql and "FROM document_versions" not in sql:
            hid, pid = self._extract_hospital_patient(bound)
            return _FakeEvalResult(
                [d for d in self.documents.values() if d.hospital_id == hid and d.patient_id == pid]
            )

        if "FROM document_versions" in sql and "FROM document_chunks" not in sql:
            hid = next((v for k, v in bound.items() if "hospital_id" in k and isinstance(v, UUID)), None)
            vid = next((v for k, v in bound.items() if k.startswith("id") and isinstance(v, UUID)), None)
            ver = self.versions.get(vid) if vid else None
            if ver is not None and (hid is None or ver.hospital_id == hid):
                doc = self.documents[ver.document_id]
                return _FakeEvalResult([(ver, doc)])
            return _FakeEvalResult([])

        if "FROM document_pages" in sql:
            hid = next((v for k, v in bound.items() if "hospital_id" in k and isinstance(v, UUID)), None)
            ver_ids: set[UUID] = set()
            for v in bound.values():
                if isinstance(v, (list, tuple)) and v and all(isinstance(x, UUID) for x in v):
                    ver_ids.update(v)
            matched_pages = [
                p
                for p in self.pages
                if (hid is None or p.hospital_id == hid)
                and (not ver_ids or p.document_version_id in ver_ids)
            ]
            if "document_pages.extracted_text" in sql and "SELECT document_pages.id" in sql:
                return _FakeEvalResult([(p,) for p in matched_pages])
            if "document_pages.document_version_id, document_pages.page_number" in sql:
                return _FakeEvalResult([(p.document_version_id, p.page_number) for p in matched_pages])
            return _FakeEvalResult([(p,) for p in matched_pages])

        if "FROM document_chunks" in sql:
            hid, pid = self._extract_hospital_patient(bound)
            ver_id_filter = next(
                (v for k, v in bound.items() if "document_version_id" in k and isinstance(v, UUID)),
                None,
            )
            doc_id_filter = next(
                (
                    v
                    for k, v in bound.items()
                    if k.startswith("id_") and isinstance(v, UUID)
                ),
                None,
            )
            target_ids: set[UUID] | None = None
            like_terms: list[str] = []
            for k, v in bound.items():
                if isinstance(v, (list, tuple)) and v and all(isinstance(x, UUID) for x in v):
                    target_ids = set(v)
                elif isinstance(v, str) and v.startswith("%") and v.endswith("%") and "text" in k:
                    term = v[1:-1].replace("\\%", "%").replace("\\_", "_").replace("\\\\", "\\").lower()
                    if term:
                        like_terms.append(term)

            # Indexing query selects DocumentChunk scalars only
            if ver_id_filter is not None and "JOIN document_versions" not in sql:
                return _FakeEvalResult(
                    sorted(
                        [
                            ch
                            for ch in self.chunks
                            if ch.hospital_id == hid and ch.document_version_id == ver_id_filter
                        ],
                        key=lambda c: c.chunk_index,
                    )
                )

            rows: list[tuple[DocumentChunk, DocumentVersion, Document]] = []
            for ch in self.chunks:
                ver = self.versions[ch.document_version_id]
                doc = self.documents[ver.document_id]
                if hid is not None and (ch.hospital_id != hid or doc.hospital_id != hid):
                    continue
                if pid is not None and doc.patient_id != pid:
                    continue
                if doc.status != "active" or ver.processing_status not in ("extracted", "indexed"):
                    continue
                if target_ids is not None and ch.id not in target_ids:
                    continue
                if doc_id_filter is not None and doc.id != doc_id_filter and target_ids is None:
                    continue
                if like_terms and not any(term in ch.text.lower() for term in like_terms):
                    continue
                rows.append((ch, ver, doc))
            return _FakeEvalResult(rows)

        raise AssertionError(f"Unsupported SQL statement in EvalMemorySession: {sql}")


@dataclass(frozen=True)
class ResolvedCaseEvidence:
    """Ground-truth chunk IDs and graded relevance mapped from dataset anchors."""

    expected_chunk_ids: tuple[UUID, ...]
    relevance_grades: dict[UUID, int]
    chunk_to_doc_key: dict[UUID, str]


@dataclass
class EvalWorkspace:
    """Self-contained synthetic corpus, ephemeral Chroma index, and key maps."""

    corpus: EvalCorpusDataset
    dataset: EvalCaseDataset
    db: EvalMemorySession
    chroma: ChromaVectorIndex
    embedding_adapter: EmbeddingAdapterProtocol
    hospital_ids_by_key: dict[str, UUID]
    patient_ids_by_key: dict[str, UUID]
    patient_spec_by_key: dict[str, object]
    doc_ids_by_key: dict[str, UUID]
    doc_key_by_id: dict[UUID, str]
    chunks_by_doc_key: dict[str, list[DocumentChunk]]
    versions_by_id: dict[UUID, DocumentVersion]
    documents_by_id: dict[UUID, Document]
    resolved_evidence_by_case_id: dict[str, ResolvedCaseEvidence]


def load_eval_dataset(
    dataset_name: str = "v1",
    *,
    datasets_dir: Path | None = None,
) -> tuple[EvalCorpusDataset, EvalCaseDataset]:
    """Load and schema-validate versioned synthetic corpus and cases."""
    root = (datasets_dir or DEFAULT_DATASETS_DIR) / dataset_name
    corpus_path = root / "corpus.json"
    cases_path = root / "cases.json"
    if not corpus_path.exists():
        raise FileNotFoundError(f"Evaluation corpus file not found: {corpus_path}")
    if not cases_path.exists():
        raise FileNotFoundError(f"Evaluation cases file not found: {cases_path}")

    corpus = EvalCorpusDataset.model_validate(json.loads(corpus_path.read_text(encoding="utf-8")))
    cases = EvalCaseDataset.model_validate(json.loads(cases_path.read_text(encoding="utf-8")))
    if corpus.dataset_version != cases.dataset_version:
        raise ValueError(
            f"Dataset version mismatch: corpus={corpus.dataset_version} vs cases={cases.dataset_version}"
        )
    return corpus, cases


def _resolve_expected_evidence_for_case(
    *,
    case: EvalCase,
    chunks_by_doc_key: dict[str, list[DocumentChunk]],
    doc_key_by_id: dict[UUID, str],
) -> ResolvedCaseEvidence:
    relevance_grades: dict[UUID, int] = {}
    ordered_ids: list[UUID] = []
    chunk_to_doc_key: dict[UUID, str] = {}

    for item in case.expected_evidence:
        doc_chunks = chunks_by_doc_key.get(item.doc_key, [])
        if not doc_chunks:
            raise ValueError(
                f"Case {case.case_id}: expected doc_key {item.doc_key!r} produced no chunks."
            )
        norm_anchor = _norm_text(item.quote_anchor)
        matched_for_item: list[DocumentChunk] = []
        for chunk in doc_chunks:
            chunk_pages = {link.page_number for link in chunk.page_links} or set(
                range(chunk.page_start, chunk.page_end + 1)
            )
            if item.page_number in chunk_pages and norm_anchor in _norm_text(chunk.text):
                matched_for_item.append(chunk)

        if not matched_for_item:
            raise ValueError(
                f"Case {case.case_id}: could not resolve anchor {item.quote_anchor!r} "
                f"on {item.doc_key} page {item.page_number}."
            )

        for chunk in matched_for_item:
            if chunk.id not in relevance_grades:
                ordered_ids.append(chunk.id)
            relevance_grades[chunk.id] = max(
                relevance_grades.get(chunk.id, 0), int(item.relevance_grade)
            )
            chunk_to_doc_key[chunk.id] = item.doc_key

    return ResolvedCaseEvidence(
        expected_chunk_ids=tuple(ordered_ids),
        relevance_grades=relevance_grades,
        chunk_to_doc_key=chunk_to_doc_key,
    )


def build_eval_workspace(
    *,
    corpus: EvalCorpusDataset,
    cases: EvalCaseDataset,
    settings: Settings,
    embedding_adapter: EmbeddingAdapterProtocol,
) -> EvalWorkspace:
    """Instantiate an isolated synthetic EMR database and ephemeral Chroma vector index."""
    now = datetime.now(timezone.utc)
    chunker = StructureAwareChunker.from_settings(settings)

    hospital_ids_by_key = {
        h.hospital_key: eval_uuid(f"hospital:{h.hospital_key}") for h in corpus.hospitals
    }
    patients: list[Patient] = []
    patient_ids_by_key: dict[str, UUID] = {}
    patient_hospital_by_key: dict[str, UUID] = {}
    patient_spec_by_key: dict[str, object] = {}

    for p_spec in corpus.patients:
        pid = eval_uuid(f"patient:{p_spec.patient_key}")
        hid = hospital_ids_by_key[p_spec.hospital_key]
        patient_ids_by_key[p_spec.patient_key] = pid
        patient_hospital_by_key[p_spec.patient_key] = hid
        patient_spec_by_key[p_spec.patient_key] = p_spec
        patients.append(
            Patient(
                id=pid,
                hospital_id=hid,
                medical_record_number=p_spec.mrn,
                first_name=p_spec.first_name,
                last_name=p_spec.last_name,
                date_of_birth=date.fromisoformat(p_spec.dob),
                sex=p_spec.sex,
                status="active",
                updated_at=now,
            )
        )

    encounters: list[Encounter] = []
    for e_spec in corpus.encounters:
        hid = patient_hospital_by_key[e_spec.patient_key]
        pid = patient_ids_by_key[e_spec.patient_key]
        encounters.append(
            Encounter(
                id=eval_uuid(f"encounter:{e_spec.encounter_key}"),
                hospital_id=hid,
                patient_id=pid,
                encounter_type=e_spec.encounter_type,
                started_at=datetime.fromisoformat(e_spec.started_at),
                ended_at=datetime.fromisoformat(e_spec.ended_at) if e_spec.ended_at else None,
                chief_complaint=e_spec.chief_complaint,
                status=e_spec.status,
            )
        )

    documents: list[Document] = []
    versions: list[DocumentVersion] = []
    pages: list[DocumentPage] = []
    chunks: list[DocumentChunk] = []
    doc_ids_by_key: dict[str, UUID] = {}
    doc_key_by_id: dict[UUID, str] = {}
    chunks_by_doc_key: dict[str, list[DocumentChunk]] = {}
    versions_to_index: list[tuple[UUID, UUID]] = []

    uploader_id = eval_uuid("eval-system-user")

    for d_spec in corpus.documents:
        hid = patient_hospital_by_key[d_spec.patient_key]
        pid = patient_ids_by_key[d_spec.patient_key]
        did = eval_uuid(f"document:{d_spec.doc_key}")
        vid = eval_uuid(f"version:{d_spec.doc_key}:v1")
        doc_ids_by_key[d_spec.doc_key] = did
        doc_key_by_id[did] = d_spec.doc_key

        doc_created_at = now
        if d_spec.created_at:
            doc_created_at = datetime.fromisoformat(d_spec.created_at.replace("Z", "+00:00"))
        doc_obj = Document(
            id=did,
            hospital_id=hid,
            patient_id=pid,
            document_type=d_spec.document_type,
            display_name=d_spec.display_name,
            status="active",
            created_by=uploader_id,
            created_at=doc_created_at,
        )
        ver_obj = DocumentVersion(
            id=vid,
            hospital_id=hid,
            document_id=did,
            version_number=1,
            object_key=f"eval/{d_spec.doc_key}/v1/{d_spec.display_name}",
            sha256=hashlib.sha256(d_spec.doc_key.encode("utf-8")).hexdigest(),
            mime_type="application/pdf",
            size_bytes=max(256, sum(len(p.text) for p in d_spec.pages)),
            page_count=len(d_spec.pages),
            processing_status="extracted",
            uploaded_by=uploader_id,
        )
        documents.append(doc_obj)
        versions.append(ver_obj)
        versions_to_index.append((hid, vid))

        page_inputs: list[PageTextInput] = []
        for p_spec in sorted(d_spec.pages, key=lambda p: p.page_number):
            page_id = eval_uuid(f"page:{d_spec.doc_key}:p{p_spec.page_number}")
            pages.append(
                DocumentPage(
                    id=page_id,
                    hospital_id=hid,
                    document_version_id=vid,
                    page_number=p_spec.page_number,
                    extracted_text=p_spec.text,
                    extraction_method=p_spec.extraction_method,
                    pipeline_version="v1",
                    char_count=len(p_spec.text),
                    replacement_char_count=0,
                    quality_score=1,
                    quality_warnings=list(p_spec.quality_warnings),
                )
            )
            page_inputs.append(
                PageTextInput(
                    document_page_id=page_id,
                    page_number=p_spec.page_number,
                    extracted_text=p_spec.text,
                    extraction_method=p_spec.extraction_method,
                    quality_warnings=tuple(p_spec.quality_warnings),
                )
            )

        structured_chunks = chunker.chunk_pages(page_inputs)
        doc_chunk_models: list[DocumentChunk] = []
        for sc in structured_chunks:
            cid = eval_uuid(f"chunk:{d_spec.doc_key}:v1:{sc.chunk_index}")
            links = [
                DocumentChunkPage(
                    id=eval_uuid(f"chunk_page:{cid}:{span.page_number}"),
                    hospital_id=hid,
                    document_chunk_id=cid,
                    document_page_id=span.document_page_id,
                    page_number=span.page_number,
                    char_offset_start=span.char_offset_start,
                    char_offset_end=span.char_offset_end,
                )
                for span in sc.page_spans
            ]
            ch_model = DocumentChunk(
                id=cid,
                hospital_id=hid,
                document_version_id=vid,
                chunk_index=sc.chunk_index,
                text=sc.text,
                text_sha256=sc.text_sha256,
                page_start=sc.page_start,
                page_end=sc.page_end,
                char_offset_start=sc.char_offset_start,
                char_offset_end=sc.char_offset_end,
                section_heading=sc.section_heading,
                chunker_version=sc.chunker_version,
                chunk_metadata={
                    **dict(sc.metadata),
                    "document_type": d_spec.document_type,
                    "parent_document_id": str(did),
                    "document_version_id": str(vid),
                    **({"report_date": d_spec.report_date} if d_spec.report_date and "report_date" not in sc.metadata else {}),
                },
                page_links=links,
            )
            doc_chunk_models.append(ch_model)
            chunks.append(ch_model)
        chunks_by_doc_key[d_spec.doc_key] = doc_chunk_models

    db = EvalMemorySession(
        patients=patients,
        encounters=encounters,
        documents=documents,
        versions=versions,
        pages=pages,
        chunks=chunks,
    )
    chroma = ChromaVectorIndex(
        client=chromadb.EphemeralClient(),
        collection_name=f"eval_isolated_{eval_uuid(corpus.dataset_version).hex[:10]}",
        expected_dimension=embedding_adapter.metadata.dimension,
    )
    vec_service = VectorIndexService(
        db=db,  # type: ignore[arg-type]
        vector_index=chroma,
        embedding_adapter=embedding_adapter,
    )
    for hid, vid in versions_to_index:
        vec_service.index_document_version(hospital_id=hid, document_version_id=vid, commit=False)

    resolved_evidence = {
        case.case_id: _resolve_expected_evidence_for_case(
            case=case,
            chunks_by_doc_key=chunks_by_doc_key,
            doc_key_by_id=doc_key_by_id,
        )
        for case in cases.cases
    }

    return EvalWorkspace(
        corpus=corpus,
        dataset=cases,
        db=db,
        chroma=chroma,
        embedding_adapter=embedding_adapter,
        hospital_ids_by_key=hospital_ids_by_key,
        patient_ids_by_key=patient_ids_by_key,
        patient_spec_by_key=patient_spec_by_key,
        doc_ids_by_key=doc_ids_by_key,
        doc_key_by_id=doc_key_by_id,
        chunks_by_doc_key=chunks_by_doc_key,
        versions_by_id={v.id: v for v in versions},
        documents_by_id={d.id: d for d in documents},
        resolved_evidence_by_case_id=resolved_evidence,
    )


def build_oracle_retrieval_bundle(
    *,
    case: EvalCase,
    workspace: EvalWorkspace,
) -> RetrievalBundle:
    """Construct a deterministic oracle RetrievalBundle for isolated generation evaluation."""
    hid = workspace.hospital_ids_by_key[case.request_hospital_key]
    pid = workspace.patient_ids_by_key[case.target_patient_key]
    plan = plan_patient_query(
        normalized_question=case.query,
        include_structured_records=case.include_structured_records,
    )

    structured_records = ()
    if case.include_structured_records:
        structured_records = (
            StructuredRetriever(workspace.db)  # type: ignore[arg-type]
            .retrieve(hospital_id=hid, patient_id=pid)
            .records
        )

    resolved = workspace.resolved_evidence_by_case_id[case.case_id]
    chunk_by_id = {ch.id: ch for ch in workspace.db.chunks}

    selected_chunks: list[DocumentChunk] = []
    if resolved.expected_chunk_ids:
        for cid in resolved.expected_chunk_ids:
            if cid in chunk_by_id:
                selected_chunks.append(chunk_by_id[cid])
    else:
        # For missing-evidence abstention cases, supply up to 2 unrelated chunks from the target patient
        # so the generation model must abstain from non-matching evidence rather than short-circuiting.
        for ch in workspace.db.chunks:
            ver = workspace.versions_by_id[ch.document_version_id]
            doc = workspace.documents_by_id[ver.document_id]
            if doc.hospital_id == hid and doc.patient_id == pid:
                selected_chunks.append(ch)
                if len(selected_chunks) >= 2:
                    break

    evidence_items: list[RetrievedEvidenceChunk] = []
    for idx, ch in enumerate(selected_chunks):
        ver = workspace.versions_by_id[ch.document_version_id]
        doc = workspace.documents_by_id[ver.document_id]
        page_nums = tuple(
            sorted({link.page_number for link in ch.page_links})
            or list(range(ch.page_start, ch.page_end + 1))
        )
        meta = ch.chunk_metadata or {}
        evidence_items.append(
            RetrievedEvidenceChunk(
                chunk_id=ch.id,
                document_id=doc.id,
                document_version_id=ver.id,
                document_type=doc.document_type,
                display_name=doc.display_name,
                chunk_index=ch.chunk_index,
                page_start=ch.page_start,
                page_end=ch.page_end,
                page_numbers=page_nums,
                section_heading=ch.section_heading,
                text=ch.text,
                text_sha256=ch.text_sha256,
                chunker_version=ch.chunker_version,
                embedding_model_id=ch.embedding_model_id,
                vector_score=round(1.0 - idx * 0.05, 4),
                lexical_score=1.0,
                rrf_score=round(0.033 - idx * 0.002, 6),
                retrieval_sources=("oracle",),
                extraction_methods=tuple(str(m) for m in (meta.get("extraction_methods") or ("native_text",))),
                quality_warnings=tuple(str(w) for w in (meta.get("quality_warnings") or ())),
                report_date=str(meta["report_date"]) if meta.get("report_date") else None,
                medical_entities=tuple(str(e) for e in (meta.get("medical_entities") or ())),
            )
        )

    annotated_items = annotate_temporal_chunks(
        chunks=evidence_items,
        structured_records=structured_records,
    )
    all_conflicts = detect_bundle_conflicts(
        chunks=annotated_items,
        structured_records=structured_records,
    )
    relevant_conflicts = filter_relevant_conflicts(
        conflicts=all_conflicts,
        question=case.query,
    )
    t_analysis = analyze_temporal_query(case.query)

    return RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=plan,
        retriever_version=f"{RETRIEVER_VERSION}:oracle",
        structured_records=structured_records,
        evidence_chunks=annotated_items,
        warnings=(),
        retrieval_ms=0.0,
        temporal_intent=t_analysis.intent,
        detected_conflicts=relevant_conflicts,
    )
