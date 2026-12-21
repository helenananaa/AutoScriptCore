/* Adapted from wess09/AzurPilot frontend/src/components/InstanceTabs.tsx · GPL-3.0-only · AutoScript, 2026-12-21. See frontend/UPSTREAM.md. */
import { useRef, useLayoutEffect, type ComponentType } from 'react'
import { Clock3, Moon, Pause, LoaderCircle, TriangleAlert } from 'lucide-react'
type StatusIconProps = { className?: string; size?: number; 'aria-hidden'?: boolean | 'true' | 'false' }
type StatusIconType = ComponentType<StatusIconProps>

/** 运行中状态的静态圆角三角形图标（与待命圆点同级体量，不触发逐帧动画重绘）。 */
function StatusRunning({ className, size = 14, ...props }: StatusIconProps) {
  return (
    <svg
      className={`lucide lucide-play ${className ?? ''}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      {...props}
    >
      <path d="M7.5 6.5a1.5 1.5 0 0 1 2.26-1.29l9.2 5.5a1.5 1.5 0 0 1 0 2.58l-9.2 5.5A1.5 1.5 0 0 1 7.5 17.5z" />
    </svg>
  )
}

/** 待命状态的小圆点图标。 */
function StatusDot({ className, size = 14, ...props }: StatusIconProps) {
  return (
    <svg
      className={`lucide lucide-dot ${className ?? ''}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      {...props}
    >
      <circle cx="12" cy="12" r="5" />
    </svg>
  )
}

/** 图标随状态换：运行用静态三角形，更新用圆弧加载，出错与停下的静态。 */

const STATUS_ICON: Record<string, StatusIconType> = {
  busy: StatusRunning,
  starting: LoaderCircle,
  draining: LoaderCircle,
  idle: StatusDot,
  queued: Clock3,
  sleeping: Moon,
  paused: Pause,
  failed: TriangleAlert,
  blocked: TriangleAlert,
}
type Instance = { id: string; phase: string; name: string; hint: string }
type Props = { instances: Instance[]; active: string; onSelect: (id: string) => void }
export function InstanceTabs({ instances, active, onSelect }: Props) {
  const tabs = useRef<HTMLDivElement>(null)
  const activeTab = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    if (!tabs.current || !activeTab.current) return
    const track = tabs.current.getBoundingClientRect()
    const tab = activeTab.current.getBoundingClientRect()
    if (tab.left < track.left) tabs.current.scrollLeft += tab.left - track.left
    if (tab.right > track.right) tabs.current.scrollLeft += tab.right - track.right
  }, [active, instances.length])
  return (
    <div className="instance-tabs" ref={tabs}>
      {instances.map((item) => {
        const current = active === item.id
        const StatusIcon = STATUS_ICON[item.phase] ?? StatusDot
        return (
          <button
            key={item.id}
            type="button"
            ref={current ? activeTab : undefined}
            data-phase={item.phase}
            aria-pressed={current}
            title={item.hint}
            className="instance-tab"
            onClick={() => onSelect(item.id)}
          >
            <StatusIcon className="instance-tab-icon" size={14} aria-hidden="true" />
            <span className="instance-tab-name">{item.name}</span>
          </button>
        )
      })}
    </div>
  )
}
