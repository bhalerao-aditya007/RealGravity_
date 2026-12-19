#!/usr/bin/env node
/**
 * R5 i18n verification script:
 * 1. Every key in en exists in te and hi (no missing, no empty).
 * 2. No extra keys in te/hi (ignoring top-level keys starting with '_').
 * 3. Every {{variable}} in en appears in te and hi.
 * 4. te/hi values are not identical to English (except allow-listed tokens).
 * 5. Every static t('...') key used in src/** exists in en.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const LOCALES_DIR = path.join(ROOT, 'public', 'locales');
const SRC_DIR = path.join(ROOT, 'src');

const LANGS = ['en', 'te', 'hi'];
const TARGET_LANGS = ['te', 'hi'];

const ALLOW_SAME = new Set([
  'RealGravity',
  'English',
  'pytest',
  'git',
  'PR',
  'CI',
  'PR / CI',
  'PDF',
  'ZIP',
  'JSON',
  'API',
  'LLM',
  'DAG',
  'Ed25519',
  '3D',
  'OTel',
  'UID',
  'PNG',
  'JPG',
  'DEV',
  'LIVE',
  'REPLAY',
  'you@example.com',
  '{{count}}',
  '{{val}}',
  '{{name}}',
  '{{id}}',
  '{{n}}',
  '{{f}}x',
  '{{percent}}%',
  '{{done}}/{{total}}',
  '{{used}}/{{limit}}',
  'PR #{{number}} · {{repo}}',
  'S{{stage}}',
  'S{{stage}} · {{percent}}%',
  'L{{start}}–{{end}}',
]);

function flatten(obj, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    if (!prefix && k.startsWith('_')) continue;
    const full = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      flatten(v, full, out);
    } else {
      out[full] = v;
    }
  }
  return out;
}

function extractVars(str) {
  if (typeof str !== 'string') return [];
  const matches = str.match(/\{\{\s*([^}\s]+)\s*\}\}/g) || [];
  return [...new Set(matches.map((m) => m.replace(/\{\{\s*|\s*\}\}/g, '')))].sort();
}

function stripVars(str) {
  return String(str).replace(/\{\{[^}]+\}\}/g, '').trim();
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function walkSource(dir, acc = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'tests' || entry.name === 'node_modules') continue;
      walkSource(full, acc);
    } else if (/\.(ts|tsx)$/.test(entry.name) && !/\.test\.(ts|tsx)$/.test(entry.name)) {
      acc.push(full);
    }
  }
  return acc;
}

const errors = [];
const allEnKeys = new Set();

const enDir = path.join(LOCALES_DIR, 'en');
if (!fs.existsSync(enDir)) {
  console.error(`Missing locales directory: ${enDir}`);
  process.exit(1);
}

const namespaces = fs
  .readdirSync(enDir)
  .filter((f) => f.endsWith('.json'))
  .map((f) => f.replace(/\.json$/, ''))
  .sort();

for (const ns of namespaces) {
  const enFile = path.join(LOCALES_DIR, 'en', `${ns}.json`);
  const enFlat = flatten(readJson(enFile));
  for (const k of Object.keys(enFlat)) {
    allEnKeys.add(`${ns}:${k}`);
  }

  for (const lng of TARGET_LANGS) {
    const targetFile = path.join(LOCALES_DIR, lng, `${ns}.json`);
    if (!fs.existsSync(targetFile)) {
      errors.push(`[${lng}/${ns}] Missing locale file: ${targetFile}`);
      continue;
    }
    const targetRaw = readJson(targetFile);
    if (typeof targetRaw._review !== 'string') {
      errors.push(`[${lng}/${ns}] Missing top-level "_review" marker (expected until native review completes)`);
    }
    const targetFlat = flatten(targetRaw);

    for (const [key, enVal] of Object.entries(enFlat)) {
      if (!(key in targetFlat)) {
        errors.push(`[${lng}/${ns}] Missing key: ${key}`);
        continue;
      }
      const val = targetFlat[key];
      if (typeof val !== 'string' || val.trim() === '') {
        errors.push(`[${lng}/${ns}] Empty or non-string value for key: ${key}`);
        continue;
      }

      const enVars = extractVars(String(enVal));
      const tVars = extractVars(val);
      for (const v of enVars) {
        if (!tVars.includes(v)) {
          errors.push(`[${lng}/${ns}] Missing variable {{${v}}} in key: ${key}`);
        }
      }

      if (
        val === enVal &&
        !ALLOW_SAME.has(val) &&
        stripVars(val).length > 0 &&
        /[A-Za-z]{2,}/.test(stripVars(val))
      ) {
        errors.push(`[${lng}/${ns}] Value identical to English for key "${key}": "${val}"`);
      }
    }

    for (const key of Object.keys(targetFlat)) {
      if (!(key in enFlat)) {
        errors.push(`[${lng}/${ns}] Extra key not in en: ${key}`);
      }
    }
  }
}

// Check static t('...') usages in src/**
const keyRefRegex = /\b(?:i18n\.)?t\(\s*['"]([a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?)['"]/g;
const nsDeclRegex = /useTranslation\(\s*(?:\[\s*)?['"]([a-zA-Z0-9_-]+)['"]/g;
const srcFiles = walkSource(SRC_DIR);
for (const file of srcFiles) {
  const rel = path.relative(ROOT, file);
  const content = fs.readFileSync(file, 'utf8');
  const fileNamespaces = new Set(['common']);
  let nm;
  while ((nm = nsDeclRegex.exec(content)) !== null) {
    fileNamespaces.add(nm[1]);
  }
  let m;
  while ((m = keyRefRegex.exec(content)) !== null) {
    const rawKey = m[1];
    // Skip dynamic prefixes or URL/event tokens
    if (rawKey.endsWith('.')) continue;
    const exists = (k) => allEnKeys.has(k) || allEnKeys.has(`${k}_one`) || allEnKeys.has(`${k}_other`);
    if (rawKey.includes(':')) {
      if (!exists(rawKey)) {
        errors.push(`[src] ${rel} references unknown i18n key: "${rawKey}"`);
      }
      continue;
    }
    const matched = [...fileNamespaces].some((ns) => exists(`${ns}:${rawKey}`));
    if (!matched) {
      errors.push(`[src] ${rel} references unknown i18n key: "${rawKey}" (namespaces: ${[...fileNamespaces].join(', ')})`);
    }
  }
}

if (errors.length > 0) {
  console.error(`\ni18n:check FAILED with ${errors.length} issue(s):\n`);
  for (const err of errors) console.error(`  - ${err}`);
  process.exit(1);
}

console.log(
  `i18n:check PASSED — ${namespaces.length} namespaces, ${allEnKeys.size} keys checked across ${LANGS.join(', ')} (${srcFiles.length} source files scanned).`,
);
