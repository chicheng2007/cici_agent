/**
 * 一个设置分区：自己画控件，自己把值写回 draft。
 *
 * 加一个新设置项 = 写一个 section + 在 settings/index.ts 里注册一行。
 */
export interface Section {
  /** 分区标题（用于折叠/搜索，也给测试断言用） */
  readonly title: string
  /** 分区的 DOM */
  readonly el: HTMLElement
  /** 把 UI 上的当前值写回 draft（保存时调用） */
  commit(draft: unknown): void
}

export interface SectionDeps {
  /** 读当前草稿（切引擎时要回填根目录） */
  draft: unknown
}
