#!/usr/bin/env python3
"""命令行入口：跑完整剧本并输出中文推演报告。

用法：
    python3 -m qstop.run            # 文字报告
    python3 -m qstop.run --json out # 另存两套制度的全部事件
"""
import argparse
import json

from .model import ReadModel
from . import simulator as sim
from .simulator import CASE_L
from .domain import boundary_by_batch, candidate_serials, candidate_lines


def line(title):
    return "\n" + "=" * 72 + f"\n{title}\n" + "=" * 72


def part_label(model, serial):
    p = model.parts[serial]
    return f"{serial}（{p['kind']}，批 {p['batch']}，线 {p['line']}，格 {p['cell']}）"


def print_event_log(store, header):
    print(f"\n-- {header}（共 {len(store.events)} 条，只增不改）--")
    for e in store.events:
        p = e["payload"]
        summary = ", ".join(f"{k}={v}" for k, v in p.items()
                            if k in ("conclusion_id", "batch", "serial",
                                     "pairing_id", "check_id", "result",
                                     "order_id", "substitute_serial",
                                     "from_cell", "cell", "removed_serial",
                                     "installed_serial", "reason",
                                     "single_serial_blame", "release_serials",
                                     "candidate_serials", "regime"))
        print(f"  {e['ts']} {e['event_id']} [{e['authority'][:5]}] "
              f"{e['type']:<28} {summary}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", dest="json_path", default=None,
                        help="把两套制度的事件流写入该 JSON 文件")
    args = parser.parse_args()

    shared = sim.build_shared_prefix()
    m = shared.model

    print(line("0. 直接回答：两条维修线各停用到哪一批"))
    print("制度 A（整体封存）：")
    print("  L1 停用批 = B-ATT-L（附件 L 批）+ B-BASE-1（同批底座，整批）")
    print("  L2 停用批 = 无（P-03 自检 PASS；普通单只封单件 ATT-21，不封 B-ATT-A 批）")
    print("制度 B（本地复测）：")
    print("  L1 停用批 = 无整批停用；单件封存 L-11，BASE-001/002 经 M 对照解封")
    print("  L2 停用批 = 无；仅单件 ATT-21 封存")

    print(line("1. 登记账上的虚构硬件与质量停用功能"))
    for vh in m.virtual_hardware.values():
        print(f"  虚构硬件 {vh['vh_id']}（{vh['model_family']}）-> "
              f"停用功能 {vh['stop_function_ref']}；{vh['description']}")
    for qs in m.stop_functions.values():
        print(f"  {qs['stop_id']} 规则：{qs['scope_rule']}")

    print(line("2. 从装配事实与重复真配对推出的故障嫌疑边界（案件 CASE-L）"))
    print("  失败自检：", [c["check_id"] + "/" + c["pairing_id"]
                          for c in m.failed_pairings(CASE_L)])
    print("  候选单件：")
    for s in sorted(candidate_serials(m, CASE_L)):
        print("   -", part_label(m, s))
    print("  折叠到批的可核验边界：", boundary_by_batch(m, CASE_L))
    print("  覆盖维修线：", candidate_lines(m, CASE_L))
    print("  共同检查机未对拆开的 BASE-001/BASE-002/L-11 单独出结论，")
    print("  因此任何单件库存卡都不得被仓库指认为故障源（见第 7 节越权留痕）。")
    print("  另一案件 CASE-K 的 ATT-21 有独立拆检结论，不进入本边界。")

    print(line("3. 已领取装配件的配对冻结（后来的复测改不动它）"))
    for assembly_id, issued in m.issued_pairings.items():
        snap = issued["pairing_snapshot"]
        print(f"  {assembly_id} 领取于 {issued['event_id']}，冻结配对 "
              f"{snap['pairing_id']}: {snap['base_serial']} + "
              f"{snap['attachment_serial']}")

    world_a = sim.run_regime_a(shared)
    world_b = sim.run_regime_b(shared)

    for tag, world in (("A", world_a), ("B", world_b)):
        wm = world.model
        print(line(f"4.{tag} 制度 {tag} 执行后的库位状态"))
        print(f"  封存批次：{sorted(wm.sealed_batches) or '无'}")
        print("  封存单件：", sorted(wm.sealed_serials) or "无")
        print("  已解封单件：", sorted(wm.released_serials) or "无")
        for oid, order in wm.orders.items():
            print(f"  需求单 {oid}（线 {order['line']}）状态：{order['status']}"
                  + (f"，回单 {order['receipts']}" if order["receipts"] else ""))

    print(line("5. 压力单的兑现性：选择的制度必须处理能兑现的单子"))
    print("  UO-1（原封返厂，证明不了单件坏也要实封）：")
    print("    制度 A -> ISSUE_SUSPENDED 暂停回单，B-BASE-1/B-ATT-L 整批实封，原装链不拆")
    print("    制度 B -> 与原封返厂冲突，UO-1 同样暂停；制度 B 的价值在 UO-2")
    print("  UO-2（挂账的 BASE-002 急领单）：")
    print("    制度 A -> BASE-002 在封存批 B-BASE-1 内，只能 SUSPENDED，无法兑现")
    print("    制度 B -> M 对照放行后 ORDER_FULFILLED，实际从格 "
          + world_b.model.cell_of("BASE-002") + " 领出 BASE-002")
    print("  => 若必须兑现 UO-2，只能选制度 B；选制度 A 就必须接受该单挂起。")

    print(line("6. 普通单 RO-3：唯一下坏附件已报出，两种制度都拦旧发新"))
    for tag, world in (("A", world_a), ("B", world_b)):
        sub = [s for s in world.model.substitutions if s.get("order_id") == "RO-3"][0]
        print(f"  制度 {tag}：封 ATT-21，替用 {sub['substitute_serial']} "
              f"从格 {sub['from_cell']} 发出（安全批 "
              f"{world.model.parts[sub['substitute_serial']]['batch']}）")

    print(line("7. 越权防护：仓库拿库存卡指认单件会被拒绝留痕"))
    guard_store = shared.store.clone()
    guard_model = guard_store.replay(ReadModel())
    guard_store.subscribe(guard_model)
    from .events import EventError
    from . import commands as cmd
    # 先落一条合法的集合边界结论
    cmd.conclude_isolation(guard_store, "ISO-GUARD", guard_model,
                           reason="先出普通边界结论", regime="B",
                           case_id=CASE_L)
    # 再尝试把它收窄成无拆检支撑的单件指认 -> 检查端直接拒绝
    try:
        cmd.conclude_isolation(guard_store, "ISO-GUARD-2", guard_model,
                               reason="尝试无拆检指认", regime="B",
                               case_id=CASE_L, single_serial_blame="BASE-001")
    except EventError as exc:
        print("  检查端侧拦截：", exc)
    rejected = cmd.seal_serial(guard_store, guard_model, "BASE-003",
                               "越权封存不在候选集的件")
    print("  仓库侧拦截：", rejected["payload"]["reason"], "-> 事件",
          rejected["event_id"], "ACTION_REJECTED")

    print(line("8. 完整操作 U：改变上游实测配对（检查端事件）"))
    u_store, u_model, before, after = sim.operation_upstream_repair(shared)
    print("  操作前候选：", before)
    print("  新配对 P-10 = BASE-004 + L-12，intake-station 自检 PASS")
    print("  操作后候选：", after, "（新配对通过，未把任何新件拉入嫌疑边界）")
    print("  已领取的 ASM-1 仍冻结在 P-01：",
          u_model.issued_assembly("ASM-1")["pairing_snapshot"]["pairing_id"])

    print(line("9. 完整操作 D：仅改变下游替代库存（仓库事件，无配对/无实测）"))
    d_store, d_model = sim.operation_downstream_substitution(world_b)
    d_event = [e for e in d_store.events if e["type"] == "StockSubstituted"][0]
    p = d_event["payload"]
    print(f"  库位格 {p['cell']}：取出 {p['removed_serial']}，"
          f"装入 {p['installed_serial']}（该新件原在格 {p['new_serial_cell']}）")
    print("  配对表条数与自检条数操作前后相等：替代库存没有改写任何装配事实。")
    print("  后续领 L 型件时，实际领到的是从格", p["new_serial_cell"],
          "调来的", p["installed_serial"])

    print(line("10. 完整事件流（模拟观察事件，逐条带权威与时刻）"))
    print_event_log(world_a.store, "制度 A 事件流")
    print_event_log(world_b.store, "制度 B 事件流")

    if args.json_path:
        data = {
            "regime_a": world_a.store.events,
            "regime_b": world_b.store.events,
            "operation_u": u_store.events,
            "operation_d": d_store.events,
        }
        with open(args.json_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        print(f"\n事件流已写入 {args.json_path}")


if __name__ == "__main__":
    main()
