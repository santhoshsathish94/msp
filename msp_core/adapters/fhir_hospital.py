"""HL7 FHIR R4 Nested Hospital EHR Adapter (Synthetic Local Data Only).

Demonstrates MSP's recursive per-leaf sensitivity:
- Patient.address.city -> public_meta (queryable, k-anonymous safeProfile)
- Patient.address.line -> pii_direct (BLOCKED -> CONSENT_REQUIRED)
- Patient.name.family  -> pii_direct (BLOCKED -> CONSENT_REQUIRED)
- Encounter.class.code -> public_meta (OPD / IPD / EMER)
- Encounter.serviceType.text -> public_meta (Cardiology / Orthopedics / ...)
- Observation.note.text -> phi_clinical (BLOCKED -> CONSENT_REQUIRED)
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, List

from ..ast_engine import execute_ast_local, verify_ast_plan
from ..egress_gate import bucket_row_count, validate_egress


def _generate_synthetic_fhir_bundle() -> Dict[str, List[Dict[str, Any]]]:
    """Generate 120 purely synthetic HL7 FHIR R4 Patient & Encounter records locally."""
    cities = ["Chennai", "Coimbatore", "Madurai"]
    depts = ["Cardiology", "Orthopedics", "Pediatrics", "Oncology"]
    classes = ["IPD", "OPD", "EMER"]
    patients = []
    encounters = []
    for i in range(120):
        city = cities[i % len(cities)]
        dept = depts[i % len(depts)]
        cls = classes[i % len(classes)]
        patients.append(
            {
                "resourceType": "Patient",
                "id": f"SYN-PAT-{1000 + i}",
                "gender": "female" if i % 2 == 0 else "male",
                "name": [{"family": f"SyntheticSurname{i}", "given": [f"SyntheticGiven{i}"]}],
                "address": [{"line": [f"{10 + i} Synthetic Street"], "city": city, "state": "Tamil Nadu"}],
            }
        )
        encounters.append(
            {
                "resourceType": "Encounter",
                "id": f"SYN-ENC-{5000 + i}",
                "subjectId": f"SYN-PAT-{1000 + i}",
                "status": "finished" if i % 5 != 0 else "in-progress",
                "class": {"code": cls},
                "serviceType": {"text": dept},
                "locationCity": city,
                "lengthOfStayDays": (i % 7) + 1,
                "billedAmountInr": 12000 + (i % 10) * 4500,
                "clinicalNote": f"Synthetic clinical note #{i}: {'hypertension follow-up' if i % 3 == 0 else 'post-op recovery stable'} — NEVER leaves hospital firewall",
            }
        )
    return {"Patient": patients, "Encounter": encounters}


class FHIRHospitalAdapter:
    source_id = "hospital_fhir_r4"

    def __init__(self, results_dir: Path) -> None:
        self.results_dir = results_dir
        self.records = _generate_synthetic_fhir_bundle()

    def describe_structure(self) -> Dict[str, Any]:
        today = date.today().isoformat()
        return {
            "mspVersion": "0.2.1",
            "sourceId": self.source_id,
            "sourceKind": "hl7_fhir_r4",
            "dialect": "msp_ast_v1",
            "entities": [
                {
                    "name": "Patient",
                    "kind": "fhir_resource",
                    "description": "HL7 FHIR R4 Patient resource (nested per-leaf DPDP/HIPAA sensitivity)",
                    "rowCountBucket": bucket_row_count(len(self.records["Patient"])),
                    "capabilities": {"filterable": True, "sortable": True},
                    "fields": [
                        {"name": "id", "type": "utf8", "sensitivity": "internal_id"},
                        {"name": "subjectId", "type": "utf8", "sensitivity": "internal_id"},
                        {
                            "name": "gender",
                            "type": "utf8",
                            "sensitivity": "public_meta",
                            "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": today, "values": ["female", "male"]},
                        },
                        {
                            "name": "name",
                            "type": "json_object",
                            "sensitivity": "pii_direct",
                            "children": [
                                {"name": "family", "type": "utf8", "sensitivity": "pii_direct"},
                                {"name": "given", "type": "utf8", "sensitivity": "pii_direct"},
                            ],
                        },
                        {
                            "name": "address",
                            "type": "json_object",
                            "sensitivity": "restricted",
                            "children": [
                                {"name": "line", "type": "utf8", "sensitivity": "pii_direct"},
                                {
                                    "name": "city",
                                    "type": "utf8",
                                    "sensitivity": "public_meta",
                                    "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": today, "values": ["Chennai", "Coimbatore", "Madurai"]},
                                },
                                {"name": "state", "type": "utf8", "sensitivity": "public_meta"},
                            ],
                        },
                    ],
                },
                {
                    "name": "Encounter",
                    "kind": "fhir_resource",
                    "description": "HL7 FHIR R4 Hospital Encounter (OPD/IPD/Emergency visits, LOS, billing)",
                    "rowCountBucket": bucket_row_count(len(self.records["Encounter"])),
                    "capabilities": {"filterable": True, "sortable": True},
                    "fields": [
                        {"name": "id", "type": "utf8", "sensitivity": "internal_id"},
                        {"name": "subjectId", "type": "utf8", "sensitivity": "internal_id"},
                        {
                            "name": "status",
                            "type": "utf8",
                            "sensitivity": "public_meta",
                            "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": today, "values": ["finished", "in-progress"]},
                        },
                        {
                            "name": "class",
                            "type": "json_object",
                            "sensitivity": "public_meta",
                            "children": [
                                {
                                    "name": "code",
                                    "type": "utf8",
                                    "sensitivity": "public_meta",
                                    "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": today, "values": ["IPD", "OPD", "EMER"]},
                                }
                            ],
                        },
                        {
                            "name": "serviceType",
                            "type": "json_object",
                            "sensitivity": "public_meta",
                            "children": [
                                {
                                    "name": "text",
                                    "type": "utf8",
                                    "sensitivity": "public_meta",
                                    "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": today, "values": ["Cardiology", "Orthopedics", "Pediatrics", "Oncology"]},
                                }
                            ],
                        },
                        {"name": "locationCity", "type": "utf8", "sensitivity": "public_meta"},
                        {"name": "lengthOfStayDays", "type": "int64", "sensitivity": "internal_metric"},
                        {"name": "billedAmountInr", "type": "float64", "sensitivity": "internal_metric"},
                        {"name": "clinicalNote", "type": "utf8", "sensitivity": "phi_clinical"},
                    ],
                },
            ],
            "relations": [
                {"from": ["Encounter.subjectId"], "to": ["Patient.id"], "cardinality": "N:1", "joinType": "reference"},
                {"from": ["Encounter.locationCity"], "to": ["Patient.address.city"], "cardinality": "N:1", "joinType": "reference"},
            ],
            "capabilities": {
                "planLanguages": ["msp_ast_v1"],
                "operators": ["filter", "aggregate", "join", "sort", "limit"],
                "renderTargets": ["local_html"],
                "extensions": ["skills", "tasks", "elicitation"],
                "localAiOperators": ["local_extract_tags"],
            },
        }

    def verify_plan(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        ir = self.describe_structure()
        vr = verify_ast_plan(plan, ir)
        return validate_egress(
            "plan/verify",
            {
                "valid": vr.valid,
                "errorCode": vr.error_code,
                "policyReason": vr.policy_reason,
                "checkedEntities": vr.checked_entities,
                "outputSchema": vr.output_schema if vr.valid else [],
                "dataEgressBytes": 0,
            },
        )

    def execute_local(self, plan: Dict[str, Any], title: str = "Hospital FHIR Analytics") -> Dict[str, Any]:
        return execute_ast_local(plan, self.describe_structure(), self.records, self.results_dir, title=title)
