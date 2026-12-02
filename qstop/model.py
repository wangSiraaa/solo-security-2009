"""从事件流重建的只读投影。

投影不做政策判断，只提供事实查询：零件在哪格、哪个装配事实成立、
哪些配对失败、哪些单件/批次被封、需求单处于什么状态。
"""
from .events import (
    PART_RECEIVED, VIRTUAL_HARDWARE_REGISTERED, QUALITY_STOP_REGISTERED,
    ASSEMBLY_FACT_REGISTERED, ASSEMBLY_ISSUED, SELF_CHECK_OBSERVED,
    COMPONENT_TEST_OBSERVED, ISOLATION_CONCLUDED, ORDER_REGISTERED,
    BATCH_SEALED, SERIAL_SEALED, SERIAL_RELEASED, ISSUE_SUSPENDED,
    SUBSTITUTE_ISSUED, ORDER_FULFILLED, STOCK_SUBSTITUTED, ACTION_REJECTED,
)


class ReadModel:
    def __init__(self):
        self.parts = {}            # 序列号 -> 零件事实
        self.cells = {}            # 库位格 -> [序列号...]
        self.virtual_hardware = {}  # 虚构硬件号 -> 登记内容
        self.stop_functions = {}   # 停用功能号 -> 内容
        self.pairings = {}         # 装配事实号 -> 配对
        self.issued_pairings = {}  # 装配件编号 -> 领取时冻结的配对快照
        self.self_checks = []      # 自检观察
        self.component_tests = []  # 拆件单独结论
        self.isolations = []       # 监督岗隔离结论
        self.orders = {}           # 需求单号
        self.sealed_serials = set()
        self.sealed_batches = set()
        self.released_serials = set()
        self.substitutions = []
        self.rejections = []
        self.suspensions = []

    # ---- 投影 -------------------------------------------------------------
    def handle(self, event):
        p = event["payload"]
        kind = event["type"]
        if kind == PART_RECEIVED:
            self.parts[p["serial"]] = p
            self.cells.setdefault(p["cell"], []).append(p["serial"])
        elif kind == VIRTUAL_HARDWARE_REGISTERED:
            self.virtual_hardware[p["vh_id"]] = p
        elif kind == QUALITY_STOP_REGISTERED:
            self.stop_functions[p["stop_id"]] = p
        elif kind == ASSEMBLY_FACT_REGISTERED:
            self.pairings[p["pairing_id"]] = p
        elif kind == ASSEMBLY_ISSUED:
            # 领取瞬间冻结配对快照，后续任何复测/重组都改不动它
            pairing = self.pairings[p["pairing_id"]]
            self.issued_pairings[p["assembly_id"]] = {
                "assembly_id": p["assembly_id"],
                "pairing_snapshot": dict(pairing),
                "event_id": event["event_id"],
            }
        elif kind == SELF_CHECK_OBSERVED:
            self.self_checks.append(p)
        elif kind == COMPONENT_TEST_OBSERVED:
            self.component_tests.append(p)
        elif kind == ISOLATION_CONCLUDED:
            self.isolations.append(p)
        elif kind == ORDER_REGISTERED:
            self.orders[p["order_id"]] = dict(p, status="OPEN", receipts=[])
        elif kind == BATCH_SEALED:
            self.sealed_batches.add(p["batch"])
            for serial in self.serials_in_batch(p["batch"]):
                self.sealed_serials.add(serial)
        elif kind == SERIAL_SEALED:
            self.sealed_serials.add(p["serial"])
        elif kind == SERIAL_RELEASED:
            self.released_serials.add(p["serial"])
            self.sealed_serials.discard(p["serial"])
        elif kind == ISSUE_SUSPENDED:
            self.suspensions.append(p)
            self.orders[p["order_id"]]["status"] = "SUSPENDED"
            self.orders[p["order_id"]]["receipts"].append(event["event_id"])
        elif kind == SUBSTITUTE_ISSUED:
            self.substitutions.append(p)
            self.orders[p["order_id"]]["status"] = "FULFILLED_SUBSTITUTE"
            self.orders[p["order_id"]]["receipts"].append(event["event_id"])
        elif kind == ORDER_FULFILLED:
            self.orders[p["order_id"]]["status"] = "FULFILLED"
            self.orders[p["order_id"]]["receipts"].append(event["event_id"])
        elif kind == STOCK_SUBSTITUTED:
            self.substitutions.append(p)
        elif kind == ACTION_REJECTED:
            self.rejections.append(p)

    # ---- 查询 -------------------------------------------------------------
    def serials_in_batch(self, batch):
        return sorted(s for s, part in self.parts.items() if part["batch"] == batch)

    def cell_of(self, serial):
        return self.parts[serial]["cell"]

    def failed_pairings(self, case_id=None):
        return [c for c in self.self_checks
                if c["result"] == "FAIL" and (case_id is None or c["case_id"] == case_id)]

    def passed_pairings(self, case_id=None):
        return [c for c in self.self_checks
                if c["result"] == "PASS" and (case_id is None or c["case_id"] == case_id)]

    def is_sealed(self, serial):
        return serial in self.sealed_serials and serial not in self.released_serials

    def batch_sealed(self, batch):
        return batch in self.sealed_batches

    def component_tests_for(self, serial):
        return [c for c in self.component_tests if c["serial"] == serial]

    def pairing_of(self, check):
        return self.pairings[check["pairing_id"]]

    def issued_assembly(self, assembly_id):
        return self.issued_pairings[assembly_id]
