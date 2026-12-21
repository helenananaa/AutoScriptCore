"""A complete synthetic game plugin with no browser or terminal code."""

from autoscript_core.agent.demo import ExampleGame
from autoscript_core.agent.model import Profile
from autoscript_host.sdk import Console, GamePlugin, Group, Settings


def demo(clock):
    return [
        (
            Profile("orchard-1", "orchard", "demo", "queued", enabled=True),
            ExampleGame("orchard-1", clock, duration=5, period=90),
        )
    ]


def bind(node, keys, views, demo, settings):
    store = Settings(
        [
            {
                "name": "Check",
                "title": "果园巡检",
                "groups": [
                    {
                        "group_name": "Display",
                        "group_title": "显示设置",
                        "items": [
                            {
                                "path": "Check.Display.Label",
                                "title": "地块名称",
                                "type": "text",
                                "value": "一号果园",
                                "maxLength": 20,
                            },
                            {
                                "path": "Check.Display.Low",
                                "title": "低库存阈值",
                                "type": "integer",
                                "value": 5,
                                "min": 0,
                                "max": 100,
                            },
                        ],
                    }
                ],
            }
        ]
    )
    (key,) = keys

    def read():
        with node.synchronized():
            driver = node.drivers[key]
            starts = list(driver.starts)
            record = node.records[key]
            state = "running" if record.phase == "busy" else "waiting"
        return {
            "note": "模拟采样，无需设备",
            "metrics": [
                ["地块", store["Check.Display.Label"]],
                ["库存", 8],
                ["库存提示", "偏低" if store["Check.Display.Low"] >= 8 else "充足"],
            ],
            "tasks": [{"title": "果园巡检", "state": state, "enabled": True}],
            "history": [f"第 {i + 1} 轮启动" for i in reversed(range(len(starts)))],
            "logs": [{"level": "INFO", "text": f"累计启动 {len(starts)} 轮"}],
        }

    return Group({key: Console("果园 · 示例", read, store.describe, store.save)})


plugin = GamePlugin("orchard", bind, demo)
