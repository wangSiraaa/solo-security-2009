"""两个权威各自能下的命令。

检查端（监督岗）：登记虚构硬件/停用功能/装配事实、记录观察、出隔离结论。
仓库班组：管库位、封封存、发料回单。仓库只能消费监督岗的隔离结论，
不能自产故障结论。
"""
from .events import (
    EventStore, INSPECTION, WAREHOUSE,
    PART_RECEIVED, VIRTUAL_HARDWARE_REGISTERED, QUALITY_STOP_REGISTERED,
    ASSEMBLY_FACT_REGISTERED, ASSEMBLY_ISSUED, SELF_CHECK_OBSERVED,
    COMPONENT_TEST_OBSERVED, ISOLATION_CONCLUDED, ORDER_REGISTERED,
    BATCH_SEALED, SERIAL_SEALED, SERIAL_RELEASED, ISSUE_SUSPENDED,
    SUBSTITUTE_ISSUED, ORDER_FULFILLED, STOCK_SUBSTITUTED, ACTION_REJECTED,
    EventError,
)
from .domain import (
    candidate_serials, boundary_by_batch, candidate_lines,
    single_fault_attachment, assert_no_single_blame_without_component_test,
)


# ---- 检查端命令 -----------------------------------------------------------
def register_virtual_hardware(store, vh_id, model_family, stop_function):
    return store.append(VIRTUAL_HARDWARE_REGISTERED, INSPECTION, {
        "vh_id": vh_id,
        "model_family": model_family,
        "description": "登记账虚构硬件：质量停用功能的承载项，不占实体库位",
        "stop_function_ref": stop_function,
    })


def register_quality_stop(store, stop_id, vh_id, scope_rule):
    return store.append(QUALITY_STOP_REGISTERED, INSPECTION, {
        "stop_id": stop_id,
        "vh_id": vh_id,
        "scope_rule": scope_rule,
    })


def register_pairing(store, pairing_id, base_serial, attachment_serial, note="",
                     control_part=False, case_id=None):
    payload = {
        "pairing_id": pairing_id,
        "base_serial": base_serial,
        "attachment_serial": attachment_serial,
        "control_part": control_part,
        "case_id": case_id,
        "note": note,
    }
    return store.append(ASSEMBLY_FACT_REGISTERED, INSPECTION, payload)


def observe_self_check(store, check_id, pairing_id, station, result, case_id=None):
    assert result in ("PASS", "FAIL")
    return store.append(SELF_CHECK_OBSERVED, INSPECTION, {
        "check_id": check_id,
        "pairing_id": pairing_id,
        "station": station,
        "check_item": "self-check",
        "result": result,
        "case_id": case_id,
    })


def observe_component_test(store, test_id, serial, station, result, case_id=None):
    assert result in ("PASS", "FAIL")
    return store.append(COMPONENT_TEST_OBSERVED, INSPECTION, {
        "test_id": test_id,
        "serial": serial,
        "station": station,
        "result": result,
        "case_id": case_id,
    })


def conclude_isolation(store, conclusion_id, model, reason, regime, case_id,
                       release_serials=(), single_serial_blame=None):
    """监督岗把可核验的嫌疑边界写成隔离结论交给仓库。

    single_serial_blame 仅在共同检查机对该单件单独给出结论时允许填写，
    表示边界可收窄到这一件；否则边界保持为候选集合。
    """
    if single_serial_blame is not None:
        assert_no_single_blame_without_component_test(model, single_serial_blame)
    return store.append(ISOLATION_CONCLUDED, INSPECTION, {
        "conclusion_id": conclusion_id,
        "case_id": case_id,
        "candidate_serials": sorted(candidate_serials(model, case_id)),
        "boundary_by_batch": boundary_by_batch(model, case_id),
        "lines": candidate_lines(model, case_id),
        "release_serials": sorted(release_serials),
        "single_serial_blame": single_serial_blame,
        "reason": reason,
        "regime": regime,
    })


# ---- 仓库班组命令 ---------------------------------------------------------
def receive_part(store, serial, kind, batch, line, cell):
    return store.append(PART_RECEIVED, WAREHOUSE, {
        "serial": serial, "kind": kind, "batch": batch,
        "line": line, "cell": cell,
    })


def register_order(store, order_id, line, wanted, pressure=None):
    return store.append(ORDER_REGISTERED, WAREHOUSE, {
        "order_id": order_id, "line": line, "wanted": wanted,
        "pressure": pressure,
    })


def issue_assembly(store, assembly_id, pairing_id):
    return store.append(ASSEMBLY_ISSUED, WAREHOUSE, {
        "assembly_id": assembly_id, "pairing_id": pairing_id,
    })


def _latest_isolation(model):
    if not model.isolations:
        raise EventError("没有监督岗隔离结论，仓库不得自行封存")
    return model.isolations[-1]


def seal_batch(store, model, batch, reason_ref):
    isolation = _latest_isolation(model)
    if not any(b == batch for b, _ in isolation["boundary_by_batch"]):
        return _reject(store, f"批次 {batch} 不在隔离结论边界内", reason_ref)
    return store.append(BATCH_SEALED, WAREHOUSE, {
        "batch": batch, "conclusion_ref": isolation["conclusion_id"],
        "reason_ref": reason_ref,
    })


def seal_serial(store, model, serial, reason_ref, require_component_test=False):
    isolation = _latest_isolation(model)
    if serial not in isolation["candidate_serials"]:
        return _reject(store, f"{serial} 不在隔离结论候选集内", reason_ref)
    if require_component_test:
        assert_no_single_blame_without_component_test(model, serial)
    return store.append(SERIAL_SEALED, WAREHOUSE, {
        "serial": serial, "conclusion_ref": isolation["conclusion_id"],
        "reason_ref": reason_ref,
    })


def release_serial(store, model, serial, reason_ref):
    isolation = _latest_isolation(model)
    if serial not in isolation.get("release_serials", []):
        return _reject(
            store, f"{serial} 不在经对照验证的放行清单内，禁止解封", reason_ref)
    return store.append(SERIAL_RELEASED, WAREHOUSE, {
        "serial": serial, "conclusion_ref": isolation["conclusion_id"],
        "reason_ref": reason_ref,
    })


def suspend_issue(store, model, order_id, reason_ref):
    order = model.orders[order_id]
    return store.append(ISSUE_SUSPENDED, WAREHOUSE, {
        "order_id": order_id, "line": order["line"],
        "wanted": order["wanted"], "reason_ref": reason_ref,
    })


def issue_substitute(store, model, order_id, substitute_serial, reason_ref):
    """从安全新件库位发替用件；旧件若可发即违反“拦旧发新”。"""
    if not model.is_sealed(substitute_serial) and model.parts[substitute_serial]["batch"] \
            in model.sealed_batches:
        return _reject(store, "替用件来自封存批次，禁止发旧", reason_ref)
    order = model.orders[order_id]
    return store.append(SUBSTITUTE_ISSUED, WAREHOUSE, {
        "order_id": order_id, "line": order["line"],
        "substitute_serial": substitute_serial,
        "from_cell": model.cell_of(substitute_serial),
        "batch": model.parts[substitute_serial]["batch"],
        "reason_ref": reason_ref,
    })


def fulfill_order(store, model, order_id, serial, reason_ref):
    if model.is_sealed(serial):
        return _reject(store, f"{serial} 处于封存状态，禁止发料", reason_ref)
    order = model.orders[order_id]
    return store.append(ORDER_FULFILLED, WAREHOUSE, {
        "order_id": order_id, "line": order["line"],
        "serial": serial, "from_cell": model.cell_of(serial),
        "reason_ref": reason_ref,
    })


def substitute_stock(store, model, cell, old_serial, new_serial, reason_ref):
    """仅改变下游替代库存：不动任何装配事实，也不产生实测。"""
    return store.append(STOCK_SUBSTITUTED, WAREHOUSE, {
        "cell": cell, "removed_serial": old_serial,
        "installed_serial": new_serial,
        "new_serial_cell": model.cell_of(new_serial),
        "reason_ref": reason_ref,
    })


def _reject(store, reason, reason_ref):
    return store.append(ACTION_REJECTED, WAREHOUSE, {
        "reason": reason, "reason_ref": reason_ref,
    })


# ---- 两套封存制度 ---------------------------------------------------------
class SealWhole:
    """制度 A：停用批整体封存，原装链不拆，原封返厂。"""

    name = "A-整体封存（原封返厂）"

    @staticmethod
    def apply(store, model, reason_ref):
        isolation = _latest_isolation(model)
        events = []
        blame = isolation.get("single_serial_blame")
        if blame is not None:
            # 已明确报出唯一下坏附件：只封这一件，其余候选不动
            events.append(seal_serial(store, model, blame, reason_ref,
                                      require_component_test=True))
            return events
        for batch, kind in isolation["boundary_by_batch"]:
            events.append(seal_batch(store, model, batch, reason_ref))
        return events

    @staticmethod
    def handle_pressure(store, model, order_id, reason_ref):
        """压力单要求原封返厂：无法证明单件坏也要实封，只能暂停发料。"""
        return [suspend_issue(store, model, order_id, reason_ref)]

    @staticmethod
    def allow_disassembly():
        return False


class LocalRetest:
    """制度 B：可拆组合本地复测，用对照片区分部件贡献。"""

    name = "B-本地复测对照（局部解封）"

    @staticmethod
    def apply(store, model, reason_ref):
        isolation = _latest_isolation(model)
        events = []
        blame = isolation.get("single_serial_blame")
        if blame is not None:
            events.append(seal_serial(store, model, blame, reason_ref,
                                      require_component_test=True))
            return events
        culprit = single_fault_attachment(model, isolation["case_id"])
        for serial in isolation["candidate_serials"]:
            if serial == culprit or culprit is None:
                events.append(seal_serial(store, model, serial, reason_ref))
        for serial in isolation.get("release_serials", []):
            events.append(release_serial(store, model, serial, reason_ref))
        return events

    @staticmethod
    def handle_pressure(store, model, order_id, wanted_serial, reason_ref):
        """单故障假设成立后，通过 M 复测的基座可兑现急领单。"""
        if wanted_serial not in model.released_serials:
            return [_reject(
                store, f"{wanted_serial} 未经 M 对照复测放行，不能兑现压力单",
                reason_ref)]
        return [fulfill_order(store, model, order_id, wanted_serial, reason_ref)]

    @staticmethod
    def allow_disassembly():
        return True
