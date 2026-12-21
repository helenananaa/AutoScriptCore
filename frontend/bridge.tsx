/** Mount AP presentation components without granting access to native game clients. */
import { createRoot, type Root } from 'react-dom/client'
import { type ComponentProps, type ReactNode } from 'react'
import { Terminal, FileClock, LandPlot, BookOpenText } from 'lucide-react'
import { SidebarResizeHandle } from './ap/app/SidebarResizeHandle'
import { getLayout, subscribeLayout, setSidebarCollapsed } from './ap/app/layout'
import {
  readSchedulerPosition,
  setSchedulerPosition,
  subscribeSchedulerPosition,
} from './ap/app/schedulerPositionPrefs'
import { ModernRailResizeHandle } from './ap/components/ModernRailResizeHandle'
import { SegmentedControl } from './ap/components/SegmentedControl'
import { TaskQueue } from './ap/components/TaskQueue'
import { TaskNavTree } from './ap/components/TaskNavTree'
import { InstanceTabs } from './ap/components/InstanceTabs'

const roots = new Map<HTMLElement, Root>()
function render(node: HTMLElement, contents: ReactNode) {
  let root = roots.get(node)
  if (!root) {
    root = createRoot(node)
    roots.set(node, root)
  }
  root.render(contents)
}
export function unmount(parent: HTMLElement) {
  for (const [node, root] of roots) {
    if (!parent.contains(node)) continue
    root.unmount()
    roots.delete(node)
  }
}
export function layout(node: HTMLElement) {
  function apply() {
    const state = getLayout()
    const root = document.documentElement
    root.style.setProperty('--custom-sidebar', state.sidebarWidth ? state.sidebarWidth + 'px' : '')
    root.style.setProperty('--custom-rail', state.railWidth ? state.railWidth + 'px' : '')
    root.dataset.side = readSchedulerPosition()
    root.toggleAttribute('data-collapsed', state.sidebarCollapsed)
  }
  subscribeLayout(apply)
  subscribeSchedulerPosition(apply)
  apply()
  render(node, <SidebarResizeHandle />)
}
export function flipRail() {
  setSchedulerPosition(readSchedulerPosition() === 'left' ? 'right' : 'left')
}
export function toggleSidebar() {
  setSidebarCollapsed(!getLayout().sidebarCollapsed)
}
export function railHandle(node: HTMLElement) {
  render(node, <ModernRailResizeHandle />)
}
export function queue(node: HTMLElement, props: ComponentProps<typeof TaskQueue>) {
  render(node, <TaskQueue {...props} />)
}
export function taskTree(node: HTMLElement, id: string, props: ComponentProps<typeof TaskNavTree>) {
  render(node, <TaskNavTree key={id} {...props} />)
}
export function instances(node: HTMLElement, props: ComponentProps<typeof InstanceTabs>) {
  render(node, <InstanceTabs {...props} />)
}
export function monitorTabs(
  node: HTMLElement,
  options: [string, string, string][],
  value: string,
  onChange: (key: string) => void,
) {
  const symbols: Record<string, typeof Terminal> = { Terminal, FileClock, LandPlot, BookOpenText }
  render(
    node,
    <SegmentedControl
      label="监控内容"
      className="segmented"
      value={value}
      onChange={onChange}
      options={options.map(([key, text, symbol]) => {
        const Icon = symbols[symbol]
        return {
          value: key,
          label: (
            <>
              <Icon size="1rem" />
              {text}
            </>
          ),
        }
      })}
    />,
  )
}
