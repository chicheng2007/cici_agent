/** 分组名 → 安全的目录名（Windows 不允许 \ / : * ? " < > |） */
export function safeDirName(name: string): string {
  const banned = new Set(['/', '\\', ':', '*', '?', '"', '<', '>', '|'])
  let out = ''
  for (const ch of name) out += banned.has(ch) ? '-' : ch
  return out
    .replace(/\s+/g, '-')
    .replace(/^[.\-]+|[.\-]+$/g, '')
    || 'group'
}

/** 分组的工作区：全局工作目录下的同名子目录。 */
export function groupWorkdir(base: string, groupName: string): string {
  return base.replace(/[\\/]+$/, '') + '/' + safeDirName(groupName)
}
