"""
Compliance Evidence & Truthfulness Policy.

Ensures evidenceless default or seeded ComplianceInfo rows (e.g. rohs_status='Compliant'
with NULL directive_ref, certificate_link, notes, and updated_at) are never presented
or scored as verified RoHS compliance.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.models.models import ComplianceInfo


def has_verified_compliance_evidence(ci: Optional[ComplianceInfo]) -> bool:
    """
    Return True only when ComplianceInfo includes at least one concrete piece of
    supporting evidence (directive reference, certificate link, or verification note)
    and is not marked unverified/seed. Auto-populated ORM updated_at alone is not evidence.
    """
    if ci is None:
        return False
    notes_str = (getattr(ci, "notes", None) or "").strip()
    if "unverified" in notes_str.lower() or "seed" in notes_str.lower():
        return False
    return any([
        bool((getattr(ci, "rohs_directive_ref", None) or "").strip()),
        bool((getattr(ci, "certificate_link", None) or "").strip()),
        bool(notes_str),
    ])


def resolve_compliance_record(ci: Optional[ComplianceInfo]) -> Dict[str, Any]:
    """
    Normalize a ComplianceInfo record for API display, export, and risk scoring.
    Never treats missing or evidenceless default rows as verified Compliant.
    """
    if ci is None:
        return {
            "raw_rohs_status": None,
            "effective_rohs_status": "Unknown",
            "evidence_status": "MISSING",
            "is_verified": False,
            "evidence_source": "No compliance record",
            "directive_ref": None,
            "certificate_link": None,
            "verified_at": None,
        }

    raw_status = (getattr(ci, "rohs_status", None) or "").strip()
    raw_up = raw_status.upper()
    directive_ref = (getattr(ci, "rohs_directive_ref", None) or "").strip() or None
    cert_link = (getattr(ci, "certificate_link", None) or "").strip() or None
    notes_str = (getattr(ci, "notes", None) or "").strip() or None
    updated_at = getattr(ci, "updated_at", None)
    evidence_ok = has_verified_compliance_evidence(ci)

    source_parts = []
    if directive_ref:
        source_parts.append(directive_ref)
    if cert_link:
        source_parts.append("Certificate attached")
    if notes_str:
        source_parts.append(notes_str)
    evidence_source = " • ".join(source_parts) if source_parts else "Unverified default database entry (no supporting evidence)"

    if not raw_status or raw_up == "UNKNOWN":
        return {
            "raw_rohs_status": raw_status or None,
            "effective_rohs_status": "Unknown",
            "evidence_status": "UNKNOWN",
            "is_verified": False,
            "evidence_source": evidence_source if source_parts else "No compliance evidence",
            "directive_ref": directive_ref,
            "certificate_link": cert_link,
            "verified_at": updated_at.isoformat() if updated_at else None,
        }

    if "NON-COMPLIANT" in raw_up or "NON COMPLIANT" in raw_up:
        return {
            "raw_rohs_status": raw_status,
            "effective_rohs_status": "Non-Compliant",
            "evidence_status": "VERIFIED" if evidence_ok else "UNVERIFIED_FLAG",
            "is_verified": evidence_ok,
            "evidence_source": evidence_source,
            "directive_ref": directive_ref,
            "certificate_link": cert_link,
            "verified_at": updated_at.isoformat() if updated_at else None,
        }

    if "NOT APPLICABLE" in raw_up or raw_up in {"N/A", "NA"}:
        return {
            "raw_rohs_status": raw_status,
            "effective_rohs_status": "Not Applicable",
            "evidence_status": "NOT_APPLICABLE",
            "is_verified": True,
            "evidence_source": evidence_source if source_parts else "Exempt / mechanical part (RoHS N/A)",
            "directive_ref": directive_ref,
            "certificate_link": cert_link,
            "verified_at": updated_at.isoformat() if updated_at else None,
        }

    if "COMPLIANT" in raw_up:
        if evidence_ok:
            return {
                "raw_rohs_status": raw_status,
                "effective_rohs_status": "Compliant",
                "evidence_status": "VERIFIED",
                "is_verified": True,
                "evidence_source": evidence_source,
                "directive_ref": directive_ref,
                "certificate_link": cert_link,
                "verified_at": updated_at.isoformat() if updated_at else None,
            }
        return {
            "raw_rohs_status": raw_status,
            "effective_rohs_status": "Unknown (Unverified)",
            "evidence_status": "UNVERIFIED_DEFAULT",
            "is_verified": False,
            "evidence_source": "Unverified default 'Compliant' entry — missing directive reference, certificate, and verification date",
            "directive_ref": None,
            "certificate_link": None,
            "verified_at": None,
        }

    return {
        "raw_rohs_status": raw_status,
        "effective_rohs_status": "Unknown",
        "evidence_status": "UNRECOGNIZED",
        "is_verified": False,
        "evidence_source": evidence_source,
        "directive_ref": directive_ref,
        "certificate_link": cert_link,
        "verified_at": updated_at.isoformat() if updated_at else None,
    }
