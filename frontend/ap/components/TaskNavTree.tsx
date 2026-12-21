/* Adapted from wess09/AzurPilot frontend/src/components/TaskNavTree.tsx · GPL-3.0-only · AutoScript, 2026-12-21. See frontend/UPSTREAM.md. */
import { useState } from 'react'
import { MarqueeText } from './MarqueeText'
import {
  Anchor,
  CalendarDays,
  ChevronDown,
  Compass,
  Gift,
  Search,
  Settings2,
  Sprout,
  Swords,
  Wrench,
  ClipboardList,
  type LucideIcon,
} from 'lucide-react'

type Panel = {
  title: string
  name: string
  category?: string
  groups: { group_title: string; items: { title: string }[] }[]
}
type Props = { panels: Panel[]; active?: string; onNavigate: (id: string) => void }
const groupIcons: Record<string, LucideIcon> = {
  控制台: Settings2,
  状态检查: ClipboardList,
  家园: Sprout,
  出击: Swords,
  自动收获: Gift,
  每日任务: CalendarDays,
  大世界: Compass,
  通用设置: Wrench,
  系统: Settings2,
}
export function TaskNavTree({ panels, active, onNavigate }: Props) {
  const groups = new Map<string, Panel[]>()
  for (const panel of panels) {
    const key = panel.category || '通用设置'
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(panel)
  }
  const defaultOpenKey = groups.keys().next().value
  const location = { pathname: active || '' }
  const [search, setSearch] = useState('')
  const [openKeys, setOpenKeys] = useState<string[]>(() => (defaultOpenKey ? [defaultOpenKey] : []))
  // 手动收起的大类，记录收起时所在的页面路径。
  const [collapsed, setCollapsed] = useState<{ key: string; from: string }>()

  function toggle(key: string) {
    setOpenKeys((keys) => (keys.includes(key) ? keys.filter((item) => item !== key) : [...keys, key]))
  }

  /** 收起当前所在的大类：收起状态与 openKeys 同时清掉该组。 */
  function collapseActive(key: string, isCollapsedHere: boolean) {
    setCollapsed(isCollapsedHere ? undefined : { key, from: location.pathname })
    setOpenKeys((keys) => keys.filter((item) => item !== key))
  }

  const keyword = search.trim().toLowerCase()

  const matches = (task: Panel) =>
    [
      task.category,
      task.title,
      task.name,
      ...task.groups.flatMap((g) => [g.group_title, ...g.items.map((i) => i.title)]),
    ].some((t) => t?.toLowerCase().includes(keyword))
  return (
    <>
      <h2>任务配置</h2>
      <label className="search">
        <Search size="1rem" />
        <input
          id="search"
          type="search"
          value={search}
          placeholder="搜索任务…"
          aria-label="搜索任务或字段"
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>
      <div id="categories" className="task-nav">
        {keyword && !panels.some(matches) && <small>未找到匹配的任务</small>}
        {[...groups].map(([key, items], index) => {
          const tasks = keyword ? items.filter(matches) : items
          if (!tasks.length) return null
          const isGroupActive = items.some((task) => task.name === active)
          const collapsedHere = collapsed?.key === key && collapsed.from === location.pathname
          const isExpanded = Boolean(keyword) || (isGroupActive ? !collapsedHere : openKeys.includes(key))
          const GroupIcon = Object.hasOwn(groupIcons, key) ? groupIcons[key] : Anchor

          return (
            <div className="task-group" key={key}>
              <button
                type="button"
                className={['task-group-button', isExpanded && 'expanded', isGroupActive && 'active']
                  .filter(Boolean)
                  .join(' ')}
                onClick={() => (isGroupActive ? collapseActive(key, collapsedHere) : toggle(key))}
                aria-expanded={isExpanded}
                aria-controls={`task-group-${index}`}
              >
                <GroupIcon size={18} className="task-group-icon" />
                <MarqueeText className="task-group-title" text={key} />
                <ChevronDown size={13} className="task-group-arrow" />
              </button>
              <div
                className={'task-submenu-list' + (isExpanded ? ' expanded' : '')}
                id={`task-group-${index}`}
              >
                <div className="task-submenu-inner">
                  {isExpanded &&
                    tasks.map((task) => (
                      <button
                        key={task.name}
                        type="button"
                        className="task-submenu-item"
                        aria-current={active === task.name ? 'page' : undefined}
                        onClick={() => {
                          if (window.matchMedia('(max-width:900px)').matches) setSearch('')
                          onNavigate(task.name)
                        }}
                      >
                        <MarqueeText className="task-submenu-item-text" text={task.title} />
                      </button>
                    ))}
                </div>
              </div>
            </div>
          )
        })}
      </div>
    </>
  )
}
