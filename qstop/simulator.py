"""全程模拟观察事件的剧本与两种制度的平行运行。

数据全部虚构。案件之间互不串味：
* 案件 L：维修线 L1/L2 共用同批底座，附件 L 跨两个原组合重复致失败；
* 案件 K：普通单，共同检查机已对拆开的附件单独给出坏件结论；
* 压力单 UO-1（原封返厂）、UO-2（基座急领）挂在案件 L 上。
"""
from dataclasses import dataclass, field

from .events import EventStore
from .model import ReadModel
from . import commands as cmd
from .commands import SealWhole, LocalRetest
from .domain import boundary_by_batch, candidate_serials, single_fault_attachment

CASE_L = "CASE-L"   # 重复真配对、无法直接指认单件的主案
CASE_K = "CASE-K"   # 已有单件拆检结论的普通单

# ---- 虚构零件与库位 -------------------------------------------------------
PARTS = [
    # 序列号, 角色, 批次, 维修线, 库位格
    ("BASE-001", "base",       "B-BASE-1", "L1", "C-L1-01"),
    ("BASE-002", "base",       "B-BASE-1", "L1", "C-L1-02"),
    ("BASE-003", "base",       "B-BASE-2", "L2", "C-L2-01"),
    ("BASE-004", "base",       "B-GOLD-1", "RT", "C-RT-01"),  # 复测台金样基座
    ("L-11",     "attachment", "B-ATT-L",  "L1", "C-L1-11"),  # 含附件 L 的失败件
    ("L-12",     "attachment", "B-ATT-L",  "L1", "C-L1-12"),
    ("ATT-21",   "attachment", "B-ATT-A",  "L2", "C-L2-11"),  # 普通单坏附件
    ("M-01",     "attachment", "B-ATT-M",  "RT", "C-RT-11"),  # 合格对照片 M
    ("L-91",     "attachment", "B-ATT-SAFE", "WH", "C-SAFE-01"),  # 安全新件（L 型）
    ("A-91",     "attachment", "B-ATT-SAFE", "WH", "C-SAFE-02"),  # 安全新件（A 型）
]


@dataclass
class World:
    store: EventStore
    model: ReadModel = field(default_factory=ReadModel)

    def __post_init__(self):
        self.store.subscribe(self.model)


def build_shared_prefix():
    """两条制度共用的事件前缀：入库、登记账、装配事实、自检、需求单。"""
    store = EventStore()
    world = World(store)
    for serial, kind, batch, line, cell in PARTS:
        cmd.receive_part(store, serial, kind, batch, line, cell)

    # 登记账上的虚构硬件与其质量停用功能（不占实体库位）
    cmd.register_virtual_hardware(store, "VH-DOCK-7", "DockCombo-7", "QS-DOCK-7")
    cmd.register_quality_stop(
        store, "QS-DOCK-7", "VH-DOCK-7",
        "仅按登记装配事实与重复真配对圈定嫌疑边界；无单件结论不得指认单件")

    # ---- 案件 L：同批底座 + 多批附件的组合 ----
    cmd.register_pairing(store, "P-01", "BASE-001", "L-11",
                         note="原组合甲", case_id=CASE_L)
    cmd.register_pairing(store, "P-02", "BASE-001", "L-12",
                         note="原组合甲换附件", case_id=CASE_L)
    cmd.register_pairing(store, "P-04", "BASE-002", "L-11",
                         note="原组合乙", case_id=CASE_L)
    cmd.register_pairing(store, "P-03", "BASE-003", "ATT-21",
                         note="L2 同型号组合（与本案 L 无关）", case_id="BG")

    # 已领取装配件：领取瞬间冻结配对快照
    cmd.issue_assembly(store, "ASM-1", "P-01")
    cmd.issue_assembly(store, "ASM-2", "P-04")
    cmd.issue_assembly(store, "ASM-3", "P-03")

    # 共同检查机只报告“实测组合在自检项目上失败”
    cmd.observe_self_check(store, "CK-01", "P-01", "joint-station", "FAIL",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-02", "P-02", "joint-station", "PASS",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-04", "P-04", "joint-station", "FAIL",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-03", "P-03", "joint-station", "PASS",
                           case_id="BG")

    # ---- 案件 K（普通单）：共同检查机对拆开的 ATT-21 单独给出坏件结论 ----
    cmd.register_pairing(store, "P-09", "BASE-003", "ATT-21",
                         note="普通单组合", case_id=CASE_K)
    cmd.observe_self_check(store, "CK-09", "P-09", "joint-station", "FAIL",
                           case_id=CASE_K)
    cmd.observe_component_test(store, "CT-21", "ATT-21", "bench-2", "FAIL",
                               case_id=CASE_K)

    # ---- 需求单 ----
    cmd.register_order(store, "UO-1", "L1", wanted="base-return",
                       pressure="原封返厂，证明不了单件坏也要实封")
    cmd.register_order(store, "UO-2", "L1", wanted="BASE-002",
                       pressure="账上挂着的基座急领单")
    cmd.register_order(store, "RO-3", "L2", wanted="attachment-A")
    return world


def run_regime_a(shared: World):
    store = shared.store.clone()
    model = store.replay(ReadModel())
    World(store, model)

    # 监督岗：从装配事实 + 重复真配对产出案件 L 的可核验边界
    cmd.conclude_isolation(
        store, "ISO-A1", model, case_id=CASE_L,
        reason="L-11 在 P-01/P-04 两个失败配对重复出现；共同检查机未拆检单件",
        regime="A")
    SealWhole.apply(store, model, "ISO-A1")

    # 普通单 K：ATT-21 已有单件坏件结论，只封这一件并拦旧发新
    cmd.conclude_isolation(
        store, "ISO-A2", model, case_id=CASE_K,
        reason="CT-21 单独判定 ATT-21 坏；边界收窄到该单件",
        regime="A", single_serial_blame="ATT-21")
    SealWhole.apply(store, model, "ISO-A2")
    cmd.issue_substitute(store, model, "RO-3", "A-91", "ISO-A2")

    # 压力单：原封返厂 => 暂停发料回单，不拆
    SealWhole.handle_pressure(store, model, "UO-1", "ISO-A1")
    # 制度 A 下 BASE-002 在封存批内，急领单无法兑现，只能暂停
    cmd.suspend_issue(store, model, "UO-2", "ISO-A1")
    return World(store, model)


def run_regime_b(shared: World):
    store = shared.store.clone()
    model = store.replay(ReadModel())
    World(store, model)

    # 初次隔离：与制度 A 同一事实边界，候选先全封
    cmd.conclude_isolation(
        store, "ISO-B1", model, case_id=CASE_L,
        reason="L-11 在 P-01/P-04 重复失败；先冻结全部候选，再本地复测",
        regime="B")
    LocalRetest.apply(store, model, "ISO-B1")

    # ---- 本地复测：实际替换 + 同条件对照 ----
    cmd.register_pairing(store, "P-05", "BASE-001", "M-01",
                         note="原基座换合格对照片 M", control_part=True,
                         case_id=CASE_L)
    cmd.register_pairing(store, "P-06", "BASE-002", "M-01",
                         note="另一基座换 M", control_part=True, case_id=CASE_L)
    cmd.register_pairing(store, "P-07", "BASE-001", "L-11", note="换回 L",
                         case_id=CASE_L)
    cmd.register_pairing(store, "P-08", "BASE-002", "L-11", note="换回 L",
                         case_id=CASE_L)
    cmd.observe_self_check(store, "CK-05", "P-05", "joint-station", "PASS",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-06", "P-06", "joint-station", "PASS",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-07", "P-07", "joint-station", "FAIL",
                           case_id=CASE_L)
    cmd.observe_self_check(store, "CK-08", "P-08", "joint-station", "FAIL",
                           case_id=CASE_L)

    # 单故障假设闭合：唯一共因 L-11；两个基座经 M 对照洗清
    culprit = single_fault_attachment(model, CASE_L)
    assert culprit == "L-11"
    cmd.conclude_isolation(
        store, "ISO-B2", model, case_id=CASE_L,
        reason="M 对照两配对成功、换回 L 两配对失败；单故障假设指向 L-11",
        regime="B", release_serials=["BASE-001", "BASE-002"])
    LocalRetest.apply(store, model, "ISO-B2")

    # 普通单 K：单件坏件结论，只封 ATT-21，拦旧发新
    cmd.conclude_isolation(
        store, "ISO-B3", model, case_id=CASE_K,
        reason="CT-21 单独判定 ATT-21 坏", regime="B",
        single_serial_blame="ATT-21")
    LocalRetest.apply(store, model, "ISO-B3")
    cmd.issue_substitute(store, model, "RO-3", "A-91", "ISO-B3")

    # 压力单：UO-1 原封返厂与本制度冲突，只能暂停
    cmd.suspend_issue(store, model, "UO-1", "ISO-B1")
    # UO-2：BASE-002 已在放行清单，急领单可兑现
    LocalRetest.handle_pressure(store, model, "UO-2", "BASE-002", "ISO-B2")
    return World(store, model)


def operation_upstream_repair(shared: World):
    """完整操作 U：改变上游实测配对（检查端事件，仓库不参与）。"""
    store = shared.store.clone()
    model = store.replay(ReadModel())
    store.subscribe(model)
    before = sorted(candidate_serials(model, CASE_L))
    cmd.conclude_isolation(store, "ISO-U1", model, case_id=CASE_L,
                           reason="操作U前边界", regime="B")
    # 上游 intake 重新配对：金样基座 BASE-004 + 同批未失败附件 L-12
    cmd.register_pairing(store, "P-10", "BASE-004", "L-12",
                         note="上游重新实测配对", case_id=CASE_L)
    cmd.observe_self_check(store, "CK-10", "P-10", "intake-station", "PASS",
                           case_id=CASE_L)
    after = sorted(candidate_serials(model, CASE_L))
    return store, model, before, after


def operation_downstream_substitution(regime_b_world: World):
    """完整操作 D：仅改变下游替代库存（仓库事件，无配对、无实测）。"""
    store = regime_b_world.store.clone()
    model = store.replay(ReadModel())
    store.subscribe(model)
    pairings_before = len(model.pairings)
    checks_before = len(model.self_checks)
    cmd.substitute_stock(
        store, model, cell="C-L1-11", old_serial="L-11",
        new_serial="L-91", reason_ref="ISO-B2")
    assert len(model.pairings) == pairings_before
    assert len(model.self_checks) == checks_before
    return store, model
