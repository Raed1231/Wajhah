// «قبل تبدأ»: how big the form is (as extension users saw it), a rough time from that, and what to have ready.
// Only what is known is said: no form seen, no field count; no prerequisites recorded, no list.
export function readyFacts(form, needs) {
  const fields = form?.fields || []
  const required = fields.filter((field) => field.required).length
  const titles = (needs || []).filter((item) => item.requirement_status !== 'NOT_APPLICABLE').map((item) => item.title).filter(Boolean).slice(0, 4)
  return { total: fields.length, required, minutes: fields.length ? Math.max(3, Math.round(fields.length * 0.6)) : 0, needs: titles }
}
