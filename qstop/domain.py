"""故障嫌疑边界与单故障假设推断。

边界只允许来自两类登记事实：
1. 登记账里的装配事实（基座与附件如何配对）；
2. 同一实测组合重复参测的真配对（自检观察）。

共同检查机没有对拆开的单件给出结论时，边界内的任何单件都只能叫
“候选”，不能被宣布为故障源。所有推断都在指定案件（case_id）内进行，
不同案件的失败观察互不串味。
"""
from .events import EventError


def candidate_serials(model, case_id):
    """该案件所有失败真配对中出现过的全部候选部件序列号。"""
    candidates = set()
    for check in model.failed_pairings(case_id):
        pairing = model.pairing_of(check)
        candidates.add(pairing["base_serial"])
        candidates.add(pairing["attachment_serial"])
    return candidates


def boundary_by_batch(model, case_id):
    """把候选序列号折叠成可供仓库核验的（批次, 角色）边界。"""
    boundary = set()
    for serial in candidate_serials(model, case_id):
        part = model.parts[serial]
        boundary.add((part["batch"], part["kind"]))
    return sorted(boundary)


def candidate_lines(model, case_id):
    """候选部件落在哪些维修线（按登记的生产线）。"""
    return sorted({
        model.parts[s]["line"] for s in candidate_serials(model, case_id)
    })


def common_attachment_failures(model, case_id):
    """在每个失败配对中都出现、且从未出现在同案通过配对中的附件。"""
    failed = model.failed_pairings(case_id)
    if not failed:
        return {}
    passed_attachments = {
        model.pairing_of(c)["attachment_serial"]
        for c in model.passed_pairings(case_id)
    }
    per_check = []
    for check in failed:
        serial = model.pairing_of(check)["attachment_serial"]
        if serial in passed_attachments:
            continue  # 同一附件在通过配对里出现过，不能判为唯一坏件
        per_check.append((serial, check["check_id"]))
    common_serials = set.intersection(*[{serial} for serial, _ in per_check]) \
        if per_check else set()
    result = {}
    for serial, check_id in per_check:
        if serial in common_serials:
            result.setdefault(serial, []).append(check_id)
    return result


def exonerated_serials(model, case_id):
    """装回合格对照片 M 后通过 => 基座被对照洗清。"""
    return {
        model.pairing_of(check)["base_serial"]
        for check in model.passed_pairings(case_id)
        if model.pairing_of(check).get("control_part")
    }


def single_fault_attachment(model, case_id):
    """本地约定的单故障假设：唯一共因附件，且全部失败基座已被对照洗清。"""
    common = common_attachment_failures(model, case_id)
    if len(common) != 1:
        return None
    failed_bases = {
        model.pairing_of(c)["base_serial"]
        for c in model.failed_pairings(case_id)
        if not model.pairing_of(c).get("control_part")
    }
    if not failed_bases or not failed_bases.issubset(
            exonerated_serials(model, case_id)):
        return None
    serial = next(iter(common))
    # 必须有“换回 L 又失败”的闭合证据：每个失败基座都带着该附件失败过
    re_fail_bases = {
        model.pairing_of(c)["base_serial"]
        for c in model.failed_pairings(case_id)
        if model.pairing_of(c)["attachment_serial"] == serial
    }
    if not failed_bases.issubset(re_fail_bases):
        return None
    return serial


def assert_no_single_blame_without_component_test(model, serial):
    """仓库不得拿组合里单件的库存卡自行宣布故障源。"""
    if not model.component_tests_for(serial):
        raise EventError(
            f"共同检查机未对 {serial} 单独给出结论，不得宣布该单件为故障源"
        )
