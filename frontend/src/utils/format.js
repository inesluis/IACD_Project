// Dates travel as 'YYYY-MM-DD' strings (UTC, like the backend). These helpers
// never go through local time, so a day never shifts by one.

export const WEEKDAYS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']

function parse(iso) {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d))
}

export function weekday(iso) {
  return WEEKDAYS[(parse(iso).getUTCDay() + 6) % 7]
}

export function shortDate(iso) {
  const [, m, d] = iso.split('-')
  return `${d}/${m}`
}

export function longDate(iso) {
  const [y, m, d] = iso.split('-')
  return `${d}/${m}/${y}`
}

export function addDays(iso, n) {
  const date = parse(iso)
  date.setUTCDate(date.getUTCDate() + n)
  return date.toISOString().slice(0, 10)
}

export function todayIso() {
  return new Date().toISOString().slice(0, 10)
}

export function hourLabel(hour) {
  return `${String(Math.floor(hour)).padStart(2, '0')}h`
}

const number = new Intl.NumberFormat('pt-PT', { maximumFractionDigits: 2 })
const euro = new Intl.NumberFormat('pt-PT', { style: 'currency', currency: 'EUR' })

export function kwh(value) {
  return `${number.format(value)} kWh`
}

export function eur(value) {
  return euro.format(value)
}

export function percent(value) {
  return `${Math.round(value * 100)}%`
}
