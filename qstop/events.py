"""只增不改的模拟观察事件存储。

设计约束：
* 事件只能追加；同一事件号原样重放允许（幂等），同号不同内容一律拒绝。
* 每类事件都有唯一合法权威，检查端碰不到库位，仓库班组改不了配对和实测。
"""
from copy import deepcopy

# ---- 事件类型 -------------------------------------------------------------
PART_RECEIVED = "PartReceived"                # 仓库：零件入库到库位格
VIRTUAL_HARDWARE_REGISTERED = "VirtualHardwareRegistered"  # 检查端：登记账虚构硬件
QUALITY_STOP_REGISTERED = "QualityStopRegistered"          # 检查端：质量停用功能
ASSEMBLY_FACT_REGISTERED = "AssemblyFactRegistered"        # 检查端：登记的装配事实（配对）
ASSEMBLY_ISSUED = "AssemblyIssued"            # 仓库：装配件已领取（冻结当时配对）
SELF_CHECK_OBSERVED = "SelfCheckObserved"     # 检查端：组合自检观察
COMPONENT_TEST_OBSERVED = "ComponentTestObserved"  # 检查端：拆件单独结论
ISOLATION_CONCLUDED = "IsolationConcluded"    # 检查端：监督岗隔离结论
ORDER_REGISTERED = "OrderRegistered"          # 仓库：维修线需求单登记
BATCH_SEALED = "BatchSealed"                  # 仓库：整批封存
SERIAL_SEALED = "SerialSealed"                # 仓库：单件封存
SERIAL_RELEASED = "SerialReleased"            # 仓库：凭验证结论解封
ISSUE_SUSPENDED = "IssueSuspended"            # 仓库：暂停发料回单
SUBSTITUTE_ISSUED = "SubstituteIssued"        # 仓库：替用发料回单
ORDER_FULFILLED = "OrderFulfilled"            # 仓库：需求单兑现
STOCK_SUBSTITUTED = "StockSubstituted"        # 仓库：下游库位替代（不碰配对）
ACTION_REJECTED = "ActionRejected"            # 仓库：越权/无依据动作被拒绝留痕

INSPECTION = "inspection"   # 检查端 / 监督岗
WAREHOUSE = "warehouse"     # 另一班组：库位与发料计划

AUTHORITY_EVENTS = {
    INSPECTION: {
        VIRTUAL_HARDWARE_REGISTERED,
        QUALITY_STOP_REGISTERED,
        ASSEMBLY_FACT_REGISTERED,
        SELF_CHECK_OBSERVED,
        COMPONENT_TEST_OBSERVED,
        ISOLATION_CONCLUDED,
    },
    WAREHOUSE: {
        PART_RECEIVED,
        ASSEMBLY_ISSUED,
        ORDER_REGISTERED,
        BATCH_SEALED,
        SERIAL_SEALED,
        SERIAL_RELEASED,
        ISSUE_SUSPENDED,
        SUBSTITUTE_ISSUED,
        ORDER_FULFILLED,
        STOCK_SUBSTITUTED,
        ACTION_REJECTED,
    },
}


class EventError(ValueError):
    """事件被规则拒绝。"""


class Clock:
    """模拟时钟，只产生可复现的观察时刻标记。"""

    def __init__(self, start=0):
        self.n = start

    def tick(self):
        self.n += 1
        return f"t{self.n:02d}"


class EventStore:
    def __init__(self, clock=None):
        self.clock = clock or Clock()
        self.events = []
        self._index = {}
        self._listeners = []

    def subscribe(self, listener):
        self._listeners.append(listener)
        return listener

    def append(self, event_type, authority, payload, event_id=None):
        allowed = AUTHORITY_EVENTS.get(authority)
        if allowed is None:
            raise EventError(f"未知权威：{authority}")
        if event_type not in allowed:
            raise EventError(f"{authority} 无权发出 {event_type} 事件")
        event_id = event_id or f"EV-{len(self.events) + 1:04d}"
        if event_id in self._index:
            previous = self._index[event_id]
            if (previous["type"] == event_type
                    and previous["authority"] == authority
                    and previous["payload"] == payload):
                return previous  # 原样重试：幂等读回
            raise EventError(f"事件号 {event_id} 已指向另一条记录，禁止改写")
        event = {
            "event_id": event_id,
            "seq": len(self.events) + 1,
            "ts": self.clock.tick(),
            "type": event_type,
            "authority": authority,
            "payload": deepcopy(payload),
        }
        self.events.append(event)
        self._index[event_id] = event
        for listener in self._listeners:
            listener.handle(event)
        return event

    def clone(self):
        """分叉出平行世界（两种制度共用同一前缀事件）。"""
        fork = EventStore(Clock(start=self.clock.n))
        for event in self.events:
            copied = deepcopy(event)
            fork.events.append(copied)
            fork._index[copied["event_id"]] = copied
        return fork

    def replay(self, model):
        for event in self.events:
            model.handle(event)
        return model
