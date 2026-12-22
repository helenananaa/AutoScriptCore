"""The queue adapter and TUI fallback. No dependency on the planning engine."""

from autoscript_core.agent.demo import ExampleGame
from autoscript_core.agent.model import Profile
from autoscript_host.sdk_v2 import Console, Group, Resource, Workspace
from autoscript_host.sdk_v3 import GamePlugin


def demo(clock):
    return [(Profile("garden", "orchard3", "sample"), ExampleGame("garden", clock))]


def bind(node, keys, views, demo, settings):
    def read():
        return dict(
            note="离线样本 · 只读采摘规划",
            tasks=[],
            history=[],
            logs=[],
            metrics=[["地块", 12]],
            plots=[
                dict(name=name, cost=cost, yieldKg=kg)
                for name, cost, kg in [
                    ("青苹果", 3, 9),
                    ("水蜜桃", 5, 13),
                    ("青梨", 4, 11),
                    ("杏子", 2, 4),
                    ("甜橙", 4, 10),
                    ("牛油果", 6, 15),
                    ("柠檬", 2, 5),
                    ("青提", 3, 7),
                    ("樱桃", 5, 12),
                    ("脐橙", 4, 9),
                    ("枇杷", 3, 6),
                    ("西梅", 2, 3),
                ]
            ],
        )

    return Group(
        {
            key: Console(
                "示范园",
                read,
                device_label="模拟设备",
                workspace=lambda: Workspace(resources=[Resource("plots", "地块", 12, "块")]),
            )
            for key in keys
        }
    )


plugin = GamePlugin("orchard3", bind, demo)
