"""规则单元测试：python3 -m unittest qstop.test_qstop -v"""
import unittest

from .events import EventStore, EventError, INSPECTION, WAREHOUSE, AUTHORITY_EVENTS
from .model import ReadModel
from . import simulator as sim
from .simulator import CASE_L, CASE_K, World
from . import commands as cmd
from .domain import (
    candidate_serials, boundary_by_batch, single_fault_attachment,
    exonerated_serials, common_attachment_failures,
)


class QStopTests(unittest.TestCase):
    def setUp(self):
        self.shared = sim.build_shared_prefix()

    def test_boundary_comes_only_from_failed_real_pairings(self):
        m = self.shared.model
        self.assertEqual(
            sorted(candidate_serials(m, CASE_L)),
            ["BASE-001", "BASE-002", "L-11"],
        )
        self.assertEqual(
            boundary_by_batch(m, CASE_L),
            [("B-ATT-L", "attachment"), ("B-BASE-1", "base")],
        )
        # 普通单案件 K 的失败观察不串进案件 L
        self.assertNotIn("ATT-21", candidate_serials(m, CASE_L))
        # 通过的组合（P-02、P-03）不产生候选
        self.assertNotIn("L-12", candidate_serials(m, CASE_L))

    def test_no_single_blame_without_component_test(self):
        store = self.shared.store.clone()
        model = store.replay(ReadModel())
        store.subscribe(model)
        with self.assertRaises(EventError):
            cmd.conclude_isolation(
                store, "ISO-X", model, case_id=CASE_L, reason="x",
                regime="B", single_serial_blame="BASE-001")
        # ATT-21 有拆检结论，允许收窄
        cmd.conclude_isolation(
            store, "ISO-Y", model, case_id=CASE_K, reason="x",
            regime="B", single_serial_blame="ATT-21")
        self.assertEqual(model.isolations[-1]["single_serial_blame"], "ATT-21")

    def test_regime_a_seals_whole_batches_and_preserves_chain(self):
        world = sim.run_regime_a(self.shared)
        m = world.model
        self.assertEqual(m.sealed_batches, {"B-ATT-L", "B-BASE-1"})
        # 整批封存覆盖同批全部序列号，含未失败的 L-12
        self.assertTrue(m.is_sealed("L-12"))
        self.assertTrue(m.is_sealed("BASE-002"))
        # 没有任何复测/重组事件，原装链完整
        self.assertFalse(any(e["type"] == "SerialReleased" for e in world.store.events))
        # 普通单只封单件，不封 B-ATT-A 批
        self.assertNotIn("B-ATT-A", m.sealed_batches)
        self.assertTrue(m.is_sealed("ATT-21"))

    def test_regime_b_single_fault_identification(self):
        world = sim.run_regime_b(self.shared)
        m = world.model
        self.assertEqual(single_fault_attachment(m, CASE_L), "L-11")
        self.assertEqual(
            exonerated_serials(m, CASE_L), {"BASE-001", "BASE-002"})
        self.assertTrue(m.is_sealed("L-11"))
        self.assertFalse(m.is_sealed("BASE-001"))
        self.assertFalse(m.is_sealed("BASE-002"))
        self.assertIn("BASE-002", m.released_serials)

    def test_urgent_order_fulfillment_differs_by_regime(self):
        a = sim.run_regime_a(self.shared).model
        b = sim.run_regime_b(self.shared).model
        self.assertEqual(a.orders["UO-1"]["status"], "SUSPENDED")
        self.assertEqual(a.orders["UO-2"]["status"], "SUSPENDED")
        self.assertEqual(b.orders["UO-1"]["status"], "SUSPENDED")
        self.assertEqual(b.orders["UO-2"]["status"], "FULFILLED")
        # 兑现回单必须写明实际库位格
        fulfilled = [e for e in sim.run_regime_b(self.shared).store.events
                     if e["type"] == "OrderFulfilled"][0]
        self.assertEqual(fulfilled["payload"]["from_cell"], "C-L1-02")

    def test_both_regimes_block_old_and_issue_safe_new(self):
        for world in (sim.run_regime_a(self.shared),
                      sim.run_regime_b(self.shared)):
            m = world.model
            self.assertTrue(m.is_sealed("ATT-21"))
            sub = [s for s in m.substitutions if s.get("order_id") == "RO-3"][0]
            self.assertEqual(sub["substitute_serial"], "A-91")
            self.assertEqual(sub["from_cell"], "C-SAFE-02")

    def test_issued_pairing_snapshot_is_immutable(self):
        world = sim.run_regime_b(self.shared)
        issued = world.model.issued_assembly("ASM-1")
        self.assertEqual(
            (issued["pairing_snapshot"]["base_serial"],
             issued["pairing_snapshot"]["attachment_serial"]),
            ("BASE-001", "L-11"),
        )
        # 后来有 P-05/P-07 等重组配对，快照仍指向 P-01
        self.assertEqual(issued["pairing_snapshot"]["pairing_id"], "P-01")
        self.assertEqual(len(world.model.pairings), 9)  # 新配对只增不改

    def test_warehouse_cannot_seal_outside_isolation_boundary(self):
        store = self.shared.store.clone()
        model = store.replay(ReadModel())
        store.subscribe(model)
        cmd.conclude_isolation(store, "ISO-Z", model, case_id=CASE_L,
                               reason="x", regime="B")
        event = cmd.seal_serial(store, model, "BASE-003", "越权")
        self.assertEqual(event["type"], "ActionRejected")
        self.assertFalse(model.is_sealed("BASE-003"))

    def test_warehouse_cannot_act_without_isolation(self):
        store = self.shared.store.clone()
        model = store.replay(ReadModel())
        store.subscribe(model)
        with self.assertRaises(EventError):
            cmd.seal_batch(store, model, "B-ATT-L", "无结论封存")

    def test_authority_separation(self):
        self.assertNotIn("BatchSealed", AUTHORITY_EVENTS[INSPECTION])
        self.assertNotIn("SelfCheckObserved", AUTHORITY_EVENTS[WAREHOUSE])
        store = EventStore()
        with self.assertRaises(EventError):
            store.append("BatchSealed", INSPECTION, {"batch": "X"})
        with self.assertRaises(EventError):
            store.append("SelfCheckObserved", WAREHOUSE, {})

    def test_event_idempotency_and_rewrite_rejection(self):
        store = self.shared.store.clone()
        original = store.events[0]
        again = store.append(original["type"], original["authority"],
                             original["payload"], event_id=original["event_id"])
        self.assertEqual(again["seq"], original["seq"])
        with self.assertRaises(EventError):
            store.append(original["type"], original["authority"],
                         {"serial": "TAMPERED"}, event_id=original["event_id"])

    def test_operation_u_changes_pairings_operation_d_changes_only_stock(self):
        u_store, u_model, before, after = sim.operation_upstream_repair(self.shared)
        self.assertEqual(before, after)
        self.assertIn("P-10", u_model.pairings)
        self.assertTrue(any(e["type"] == "SelfCheckObserved"
                            for e in u_store.events))
        d_store, d_model = sim.operation_downstream_substitution(
            sim.run_regime_b(self.shared))
        pairings = sum(e["type"] == "AssemblyFactRegistered"
                       for e in d_store.events)
        checks = sum(e["type"] == "SelfCheckObserved" for e in d_store.events)
        sub = [e for e in d_store.events if e["type"] == "StockSubstituted"][0]
        self.assertEqual(sub["payload"]["cell"], "C-L1-11")
        self.assertEqual(sub["payload"]["installed_serial"], "L-91")
        self.assertEqual(sub["payload"]["new_serial_cell"], "C-SAFE-01")
        # 操作 D 后配对数与自检数与制度 B 末尾一致
        b_events = sim.run_regime_b(self.shared).store.events
        self.assertEqual(
            pairings,
            sum(e["type"] == "AssemblyFactRegistered" for e in b_events))
        self.assertEqual(
            checks,
            sum(e["type"] == "SelfCheckObserved" for e in b_events))

    def test_common_attachment_logic_needs_closed_evidence(self):
        # 若只有一个失败配对，单故障假设不闭合
        store = EventStore()
        model = store.replay(ReadModel())
        store.subscribe(model)
        cmd.receive_part(store, "B1", "base", "BB", "L1", "C1")
        cmd.receive_part(store, "A1", "attachment", "BA", "L1", "C2")
        cmd.register_pairing(store, "Q1", "B1", "A1", case_id="C")
        cmd.observe_self_check(store, "K1", "Q1", "s", "FAIL", case_id="C")
        self.assertEqual(common_attachment_failures(model, "C"), {"A1": ["K1"]})
        self.assertIsNone(single_fault_attachment(model, "C"))


if __name__ == "__main__":
    unittest.main()
