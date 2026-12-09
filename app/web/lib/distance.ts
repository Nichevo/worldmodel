// Distance on the globe, shared by every map and list. Points are [lng, lat], as MapLibre and
// GeoJSON give them (the Python side's worldmodel_contract.geo takes lat first instead).
export const R_KM = 6371.0088;
const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;

// Great-circle distance in km between two [lng, lat] points (haversine).
export function distanceKm(a: [number, number], b: [number, number]): number {
  const [lo1, la1] = a.map(rad);
  const [lo2, la2] = b.map(rad);
  const h = Math.sin((la2 - la1) / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin((lo2 - lo1) / 2) ** 2;
  return 2 * R_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

// The initial bearing from a to b, degrees clockwise from true north (0-359).
export function bearing(a: [number, number], b: [number, number]): number {
  const [lo1, la1] = a.map(rad);
  const [lo2, la2] = b.map(rad);
  const y = Math.sin(lo2 - lo1) * Math.cos(la2);
  const x = Math.cos(la1) * Math.sin(la2) - Math.sin(la1) * Math.cos(la2) * Math.cos(lo2 - lo1);
  return (deg(Math.atan2(y, x)) + 360) % 360;
}

// Points along the great circle from a to b, with longitudes kept continuous (no jump at
// the date line) so the line draws as one smooth curve on the Pacific-centred map.
export function greatCircle(a: [number, number], b: [number, number], steps = 64): [number, number][] {
  const [lo1, la1] = a.map(rad);
  const [lo2, la2] = b.map(rad);
  const d = distanceKm(a, b) / R_KM;
  if (d < 1e-9) return [a, b];
  const out: [number, number][] = [];
  let prev = a[0];
  for (let i = 0; i <= steps; i++) {
    const f = i / steps;
    const A = Math.sin((1 - f) * d) / Math.sin(d), B = Math.sin(f * d) / Math.sin(d);
    const x = A * Math.cos(la1) * Math.cos(lo1) + B * Math.cos(la2) * Math.cos(lo2);
    const y = A * Math.cos(la1) * Math.sin(lo1) + B * Math.cos(la2) * Math.sin(lo2);
    const z = A * Math.sin(la1) + B * Math.sin(la2);
    let lng = deg(Math.atan2(y, x));
    while (lng - prev > 180) lng -= 360;
    while (lng - prev < -180) lng += 360;
    prev = lng;
    out.push([lng, deg(Math.atan2(z, Math.sqrt(x * x + y * y)))]);
  }
  return out;
}
