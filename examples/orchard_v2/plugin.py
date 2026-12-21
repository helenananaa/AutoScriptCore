"""No game dependencies, HTML or device access. Works with the contract harness."""

from autoscript_core.agent.demo import ExampleGame
from autoscript_core.agent.model import Profile
from autoscript_host.sdk_v2 import (
    Action,
    Cell,
    Column,
    Console,
    Event,
    Facts,
    GamePlugin,
    Grid,
    Group,
    Page,
    Resource,
    Settings,
    Table,
    Timeline,
    Workspace,
)

PATH = "Check.Plan.Amount"


def demo(clock):
    return [(Profile("demo-v2", "orchard2", "local", enabled=True), ExampleGame("demo-v2", clock))]


def bind(node, keys, views, demo, settings):
    (key,) = keys
    store = Settings(
        [
            {
                "name": "Check",
                "title": "果园巡检",
                "category": "果园",
                "groups": [
                    {
                        "group_name": "Plan",
                        "group_title": "试算",
                        "items": [
                            {
                                "path": PATH,
                                "title": "预计采摘数",
                                "type": "integer",
                                "value": 3,
                                "min": 0,
                                "max": 9,
                            }
                        ],
                    }
                ],
            }
        ]
    )

    def read():
        return {
            "metrics": [["成熟", 9]],
            "note": "模拟果园",
            "tasks": [
                {"name": "Check", "title": "果园巡检", "enabled": True, "state": "waiting", "nextRun": ""}
            ],
            "logs": [{"level": "INFO", "text": "果园数据就绪"}],
            "history": [],
        }

    def workspace():
        with node.synchronized():
            events = [Event(int(at), "已启动") for at in reversed(node.drivers[key].starts)]
        return Workspace(
            resources=[Resource("ripe", "成熟", 9, "颗", "Sprout")],
            pages=[
                Page(
                    "orchard",
                    "果园",
                    [
                        Grid("plots", "地块", [Cell("plot-1", "苹果", "已成熟", "ok")]),
                        Table(
                            "stock",
                            "库存",
                            [Column("name", "品种"), Column("count", "数量")],
                            [{"name": "苹果", "count": 9}],
                        ),
                        Timeline("recent", "运行记录", events),
                    ],
                )
            ],
            actions=[Action("pause", "", "", reason="仅由公共模拟队列管理")],
            preview=True,
        )

    def preview(revision, changes):
        amount = next((c["value"] for c in changes if c["path"] == PATH), store[PATH])
        return Page("plan", "试算结果", [Facts("result", "产量", [Resource("remain", "剩余", 9 - amount)])])

    return Group(
        {
            key: Console(
                "果园示例",
                read,
                store.describe,
                store.save,
                device_label="演示设备",
                workspace=workspace,
                preview=preview,
            )
        }
    )


plugin = GamePlugin("orchard2", bind, demo)
