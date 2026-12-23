// Small category marks share the cover illustration's ink and paper palette.
const drawings = {
  coffee: `<path d="M19 53h61q-2 9-17 11H34q-12-1-15-11Z" fill="#fff9ed"/>
 <path d="M65 31q15-5 14 6T65 48m0-12q9-4 9 2t-10 6" fill="#fff9ed"/>
 <path d="M25 28h44q-1 24-16 27H41Q25 49 25 28Z" fill="#fffaf1"/>
 <ellipse cx="47" cy="28" rx="22" ry="5" fill="#d79257"/>
 <path d="M36 27q5-3 11 0 4-4 10-1-3 4-10 5-6-1-11-4Z" fill="#fff4ce" stroke="none"/>
 <path d="M32 36q1 7 8 11M43 19q4-3 0-6t0-6m9 12q4-4 0-7" />`,
  cocktail: `<path d="M23 20h49L50 44v17l12 3H34l12-3V44L23 20Z" fill="#fffbf0"/>
 <path d="M31 27h34L48 44Z" fill="#e9996c"/>
 <path d="M44 36 64 8" stroke-width="2.4"/>
 <circle cx="52" cy="25" r="5.4" fill="#bf624b"/>
 <circle cx="60" cy="14" r="4.8" fill="#e6a25a"/>
 <path d="M51 23v1m8-11v1" stroke="#fffdf1"/>`,
  tea: `<path d="M33 33Q21 25 23 17q15 0 17 15M44 27Q41 11 60 8q0 13-16 19Z" fill="#82a681"/>
 <path d="M30 24l9 9m15-20L42 29"/>
 <path d="M63 34q20-7 14 7-2 6-16 7" fill="#fffdf1"/>
 <path d="M20 55h58Q54 69 20 55Z" fill="#f9f4df"/>
 <path d="M25 33h43q0 21-20 23-23-2-23-23Z" fill="#fffdf1"/>
 <ellipse cx="46.5" cy="33" rx="21.5" ry="5" fill="#caa85e"/>
 <path d="m56 34 8-1 5 12-5 4-4-5 4-4 5 5"/>`,
  other: `<path d="M31 18h36l-5 45H36Z" fill="#fffdf0"/>
 <path d="M36 31h26l-4 27H40Z" fill="#deaa60"/>
 <path d="m50 39 9-28h12" stroke-width="3"/>
 <circle cx="33" cy="20" r="11" fill="#f2c881"/>
 <path d="M33 13v14m-7-7h14m-12-5 10 10m0-10L28 25" stroke="#fffdf1"/>
 <path d="M42 34v13" stroke="white"/>`,
}
export function illustration(category) {
  const key = Object.hasOwn(drawings, category) ? category : 'other'
  const paper = { tea: '#e5ecde', coffee: '#f4e6d2', cocktail: '#f6e4d8', other: '#f6edcc' }[key]
  return `<svg class="art" viewBox="0 0 96 78" fill="none" stroke="#2e5448" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.8" aria-hidden="true">
 <path d="M19 53Q6 19 38 12T80 32Q95 69 49 67 23 70 19 53Z" fill="${paper}" stroke="none"/>
 <path d="M12 65q32 5 72 0M14 29h8m-4-4v8m60-13h6m-3-3v6" stroke-width="1.2"/>
 ${drawings[key]}</svg>`
}
