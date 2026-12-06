from __future__ import annotations

from routing_benchmark.v4.artifacts.schema import ArtifactManifest
from .adapters.database import DatabaseMigrationAdapter
from .adapters.formal_proof import FormalProofAdapter
from .adapters.formal_proof_v2 import FormalProofV2Adapter
from .adapters.formal_coordination_v2 import ADAPTER_ID as FORMAL_COORDINATION_V2_ID, FormalCoordinationV2Adapter
from .adapters.table_qa import ADAPTER_ID as TABLE_QA_ADAPTER_ID, TableQAAdapter
from .adapters.table_qa_v2 import ADAPTER_ID as TABLE_QA_V2_ADAPTER_ID, TableQAV2Adapter
from .adapters.table_qa_v2_1 import ADAPTER_ID as TABLE_QA_V21_ADAPTER_ID, TableQAV21Adapter
from .adapters.table_qa_v2_2 import ADAPTER_ID as TABLE_QA_V22_ADAPTER_ID, TableQAV22Adapter
from .adapters.table_qa_v2_3 import ADAPTER_ID as TABLE_QA_V23_ADAPTER_ID, TableQAV23Adapter
from .adapters.table_qa_v2_4 import ADAPTER_ID as TABLE_QA_V24_ADAPTER_ID, TableQAV24Adapter

from .adapters import (
    CodeDebuggingAdapter,
    ExternalCodeDebuggingAdapter,
    CrossAppWorkflowAdapter,
    DocumentMediaProcessingAdapter,
    PersonalDeviceToolAdapter,
    ResourceConstrainedWorkflowAdapter,
    ScientificProcedureAdapter,
    StructuredDataProcessingAdapter,
    SpreadsheetBenchPythonOJAdapter,
    TransactionalServiceAdapter,
)


ADAPTERS = {
    "database_migration.sqlite.v1": DatabaseMigrationAdapter,
    "formal_proof.lean4.v1": FormalProofAdapter,
    "formal_proof.lean4.v2": FormalProofV2Adapter,
    FORMAL_COORDINATION_V2_ID: FormalCoordinationV2Adapter,
    "transactional_service.v1": TransactionalServiceAdapter,
    "structured_data_processing.v1": StructuredDataProcessingAdapter,
    "spreadsheetbench.python_oj.v1": SpreadsheetBenchPythonOJAdapter,
    TABLE_QA_ADAPTER_ID: TableQAAdapter,
    TABLE_QA_V2_ADAPTER_ID: TableQAV2Adapter,
    TABLE_QA_V21_ADAPTER_ID: TableQAV21Adapter,
    TABLE_QA_V22_ADAPTER_ID: TableQAV22Adapter,
    TABLE_QA_V23_ADAPTER_ID: TableQAV23Adapter,
    TABLE_QA_V24_ADAPTER_ID: TableQAV24Adapter,
    "cross_app_workflow.v1": CrossAppWorkflowAdapter,
    "code_debugging.v1": CodeDebuggingAdapter,
    "code_debugging.external.v1": ExternalCodeDebuggingAdapter,
    "personal_device_tool.v1": PersonalDeviceToolAdapter,
    "scientific_procedure.v1": ScientificProcedureAdapter,
    "document_media_processing.v1": DocumentMediaProcessingAdapter,
    "resource_constrained_workflow.v1": ResourceConstrainedWorkflowAdapter,
}

# Only adapters backed by their authoritative domain runtime may be used by the
# live benchmark entry point. Synthetic v4 adapters remain registered for
# historical tracks, but are not silently promoted to live evaluation.
LIVE_ADAPTER_IDS = frozenset(
    {
        "database_migration.sqlite.v1",
        "formal_proof.lean4.v1",
        "formal_proof.lean4.v2",
        FORMAL_COORDINATION_V2_ID,
        "spreadsheetbench.python_oj.v1",
        TABLE_QA_ADAPTER_ID,
        TABLE_QA_V2_ADAPTER_ID,
        TABLE_QA_V21_ADAPTER_ID,
        TABLE_QA_V22_ADAPTER_ID,
        TABLE_QA_V23_ADAPTER_ID,
        TABLE_QA_V24_ADAPTER_ID,
        "code_debugging.external.v1",
    }
)


def adapter_for_manifest(manifest: ArtifactManifest):
    try:
        return ADAPTERS[manifest.adapter_id]()
    except KeyError as error:
        raise ValueError(f"No execution adapter registered for {manifest.adapter_id}") from error


def live_adapter_for_manifest(manifest: ArtifactManifest):
    if manifest.adapter_id not in LIVE_ADAPTER_IDS:
        raise ValueError(
            f"Adapter {manifest.adapter_id} is registered but is not enabled for live trajectories"
        )
    return adapter_for_manifest(manifest)
