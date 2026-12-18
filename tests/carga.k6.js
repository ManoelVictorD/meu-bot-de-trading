/* global __ENV */
// Carga p95 (ESP-15): k6 run tests/carga.k6.js com BASE_URL do servico.
// Limiar reprova: p95 < 500ms e erro < 1%.
import http from 'k6/http';
import { check } from 'k6';
export const options = { vus: 10, duration: '30s',
  thresholds: { http_req_duration: ['p(95)<500'], http_req_failed: ['rate<0.01'] } };
export default function () {
  const base = __ENV.BASE_URL || 'http://localhost:3000';
  const r = http.get(`${base}/health`, { headers: { 'Accept-Encoding': 'gzip' } });
  check(r, { 'status 200': (x) => x.status === 200 });
}
