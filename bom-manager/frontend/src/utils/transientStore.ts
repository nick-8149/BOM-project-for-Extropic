import type { TransientProductEvaluation } from '../api/identityClient';

// RAM-only session store for transient DigiKey results (zero localStorage/sessionStorage/DB writes).
// Automatically cleared on logout / auth-unauthorized.
const _transientByPn = new Map<string, TransientProductEvaluation>();
const _transientByMfrPn = new Map<string, TransientProductEvaluation>();
const _transientByLineId = new Map<string, TransientProductEvaluation>();
const _ambiguousPnKeys = new Set<string>();

function _normPnKey(pn?: string | null): string {
  return (pn || '').trim().toUpperCase();
}

function _normMfrKey(mfr?: string | null): string {
  return (mfr || '').trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
}

function _mfrMatchesEv(ev: TransientProductEvaluation | null | undefined, canonicalManufacturer?: string | null): boolean {
  if (!ev) return false;
  const reqMfr = _normMfrKey(canonicalManufacturer);
  if (!reqMfr) return true;
  const evMfr = _normMfrKey(ev.canonical_manufacturer || ev.manufacturer);
  if (!evMfr) return true;
  return evMfr === reqMfr || evMfr.includes(reqMfr) || reqMfr.includes(evMfr);
}

function _setUnscopedPn(key: string, ev: TransientProductEvaluation): void {
  if (!key) return;
  if (_ambiguousPnKeys.has(key)) return;
  const existing = _transientByPn.get(key);
  const newMfr = _normMfrKey(ev.canonical_manufacturer || ev.manufacturer);
  if (existing) {
    const oldMfr = _normMfrKey(existing.canonical_manufacturer || existing.manufacturer);
    if (oldMfr && newMfr && oldMfr !== newMfr) {
      _ambiguousPnKeys.add(key);
      _transientByPn.delete(key);
      return;
    }
  }
  _transientByPn.set(key, ev);
}

export function recordTransientVerification(ev: TransientProductEvaluation): void {
  if (!ev || ev.execution_type === 'BLOCKED_BY_GATEKEEPER' || ev.execution_type === 'BOUND_LIMIT_SKIPPED') {
    return;
  }
  const hasPayload = Boolean(
    ev.digikey_product_number || ev.lifecycle_status || ev.rohs_status || ev.unit_price || ev.datasheet_url
  );
  if (!hasPayload && ev.execution_type === 'FAILED') return;
  const pnKey = _normPnKey(ev.part_number);
  const mpnKey = _normPnKey(ev.manufacturer_part_number);
  const mfrKey = _normMfrKey(ev.canonical_manufacturer || ev.manufacturer);
  if (mfrKey) {
    if (pnKey) _transientByMfrPn.set(`${mfrKey}::${pnKey}`, ev);
    if (mpnKey) _transientByMfrPn.set(`${mfrKey}::${mpnKey}`, ev);
  }
  _setUnscopedPn(pnKey, ev);
  _setUnscopedPn(mpnKey, ev);
  for (const lid of ev.bom_line_ids || []) {
    if (lid) _transientByLineId.set(lid, ev);
  }
}

export function getTransientVerification(
  partNumber?: string | null,
  bomLineId?: string | null,
  resolvedMpn?: string | null,
  canonicalManufacturer?: string | null
): TransientProductEvaluation | null {
  const mfrKey = _normMfrKey(canonicalManufacturer);
  const pnKey = _normPnKey(partNumber);
  const mpnKey = _normPnKey(resolvedMpn);
  if (mfrKey) {
    if (pnKey && _transientByMfrPn.has(`${mfrKey}::${pnKey}`)) {
      return _transientByMfrPn.get(`${mfrKey}::${pnKey}`) || null;
    }
    if (mpnKey && _transientByMfrPn.has(`${mfrKey}::${mpnKey}`)) {
      return _transientByMfrPn.get(`${mfrKey}::${mpnKey}`) || null;
    }
  }
  if (bomLineId && _transientByLineId.has(bomLineId)) {
    const ev = _transientByLineId.get(bomLineId);
    if (_mfrMatchesEv(ev, canonicalManufacturer)) return ev || null;
  }
  if (!mfrKey && pnKey && !_ambiguousPnKeys.has(pnKey) && _transientByPn.has(pnKey)) {
    return _transientByPn.get(pnKey) || null;
  }
  if (!mfrKey && mpnKey && !_ambiguousPnKeys.has(mpnKey) && _transientByPn.has(mpnKey)) {
    return _transientByPn.get(mpnKey) || null;
  }
  return null;
}

export function getAllTransientVerifications(): TransientProductEvaluation[] {
  const unique = new Map<string, TransientProductEvaluation>();
  for (const ev of _transientByMfrPn.values()) {
    const k = `${_normMfrKey(ev.canonical_manufacturer || ev.manufacturer)}::${_normPnKey(ev.manufacturer_part_number || ev.part_number)}`;
    if (!unique.has(k)) unique.set(k, ev);
  }
  for (const ev of _transientByPn.values()) {
    const k = `${_normMfrKey(ev.canonical_manufacturer || ev.manufacturer)}::${_normPnKey(ev.manufacturer_part_number || ev.part_number)}`;
    if (!unique.has(k)) unique.set(k, ev);
  }
  return Array.from(unique.values());
}

export function clearTransientVerifications(): void {
  _transientByPn.clear();
  _transientByMfrPn.clear();
  _transientByLineId.clear();
  _ambiguousPnKeys.clear();
}

export function setTransientLineEvaluation(lineId: string, ev: TransientProductEvaluation): void {
  if (lineId && ev) {
    _transientByLineId.set(lineId, ev);
  }
}
