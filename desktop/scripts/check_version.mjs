#!/usr/bin/env node
/**
 * 校验版本号在五处一致：
 *   package.json / src-tauri/Cargo.toml / src-tauri/tauri.conf.json
 *   CHANGELOG.md / VERSIONING.md / git tag
 *
 *   node scripts/check_version.mjs
 */
import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

function read(rel) {
  return readFileSync(join(ROOT, rel), 'utf8')
}

function fromPackageJson() {
  return JSON.parse(read('package.json')).version
}

function fromCargo() {
  const m = read('src-tauri/Cargo.toml').match(/^version\s*=\s*"([^"]+)"/m)
  return m?.[1] ?? ''
}

function fromTauriConf() {
  return JSON.parse(read('src-tauri/tauri.conf.json')).version
}

function changelogHas(v) {
  return read('CHANGELOG.md').includes(`## [${v}]`)
}

function versioningHas(v) {
  return read('VERSIONING.md').includes(`| \`${v}\` |`)
}

function tagExists(v) {
  try {
    const out = execSync(`git tag -l v${v}`, { cwd: ROOT, encoding: 'utf8' })
    return out.trim().length > 0
  } catch {
    return false
  }
}

const version = fromPackageJson()
if (!version) {
  console.error('✗ 读不到 package.json 的 version')
  process.exit(1)
}

console.log(`版本: ${version}`)

const checks = [
  ['package.json', true],
  ['src-tauri/Cargo.toml', fromCargo() === version],
  ['src-tauri/tauri.conf.json', fromTauriConf() === version],
  ['CHANGELOG 顶部条目', changelogHas(version)],
  ['VERSIONING 已发布表', versioningHas(version)],
  ['git tag', tagExists(version)],
]

let bad = 0
for (const [name, ok] of checks) {
  console.log(`  ${ok ? '✓' : '✗'} ${name}`)
  if (!ok) bad += 1
}

if (bad > 0) {
  console.error(`\n${bad} 项不一致：先补齐再提交`)
  process.exit(1)
}
console.log('\n一切一致')
