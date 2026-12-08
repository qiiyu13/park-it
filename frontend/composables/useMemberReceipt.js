/**
 * Member payment receipt (nota): one HTML document for the on-screen preview
 * (iframe srcdoc) and for printing. Sized for 80 mm thermal paper; on A4 it
 * prints as a narrow strip at the top, which is fine for a copy.
 */

const esc = (v) => String(v ?? '-').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const rp = (v) => `Rp ${(v ?? 0).toLocaleString('id-ID')}`
const day = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '-')

export function memberReceiptDoc(r) {
  const row = (k, v) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(r.receipt_no)}</title><style>
@page{size:80mm auto;margin:0}
body{width:72mm;margin:0 auto;padding:4mm 0;font:12px/1.35 monospace;color:#000;background:#fff}
h1{font-size:14px;margin:0;text-align:center}.c{text-align:center}
hr{border:0;border-top:1px dashed #000;margin:6px 0}
table{width:100%;border-collapse:collapse}td{vertical-align:top;padding:1px 0}td:first-child{width:38%}
.total td{font-weight:bold;font-size:14px}.void{text-align:center;font-weight:bold;border:2px solid #000;padding:2px;margin:6px 0}
</style></head><body>
<h1>${esc(r.site_name)}</h1>
${r.site_address ? `<div class="c">${esc(r.site_address)}</div>` : ''}
${r.site_phone ? `<div class="c">Telp ${esc(r.site_phone)}</div>` : ''}
<hr><div class="c"><b>NOTA PEMBAYARAN MEMBER</b></div><hr>
<table>
${row('No. Nota', r.receipt_no)}
${row('Tanggal', new Date(r.paid_at).toLocaleString('id-ID'))}
${row('Nama', r.member_name)}
${row('No. Kartu', r.card_number)}
${row('Plat', r.plate_number)}
${row('Jenis', r.vehicle_type)}
${row('Periode', `${day(r.period_from)} s/d ${day(r.period_to)}`)}
${row('Lama', `${r.months} bulan`)}
${row('Petugas', r.operator_name)}
${r.notes ? row('Catatan', r.notes) : ''}
</table><hr>
<table><tr class="total"><td>TOTAL</td><td>${rp(r.amount)}</td></tr>${row('Bayar', 'Tunai')}</table>
${r.is_void ? '<div class="void">DIBATALKAN</div>' : ''}
<hr><div class="c">Terima kasih.<br>Simpan nota ini sebagai bukti pembayaran.</div>
</body></html>`
}

// Hidden iframe: no popup window, so printing after an awaited save is not blocked.
export function printMemberReceipt(r) {
  const frame = document.createElement('iframe')
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0'
  frame.srcdoc = memberReceiptDoc(r)
  frame.onload = () => {
    const win = frame.contentWindow
    win.addEventListener('afterprint', () => frame.remove())
    setTimeout(() => frame.remove(), 60000)
    win.focus()
    win.print()
  }
  document.body.appendChild(frame)
}
