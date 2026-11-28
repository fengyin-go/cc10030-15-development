"""投用核验业务流程测试：两项保养结果恢复投用、调度员并行申请、泊位受理与远洋复验。"""
from __future__ import annotations

import pytest

from app.services.commission import (
    CommissionService,
    check_commission_conflict,
    commission_ready,
    evaluate,
    evaluate_commission,
    vessel_commission_summary,
)
from app.services.berth import BerthService
from app.services.maintenance import MaintenanceService
from app.services.voyage import VoyageService
from app.store import store


SHORT_ID = 1
OCEAN_ID = 2
VOYAGE_ID = 4
BERTH_ID = 4


def _reset_rows(module: str, rows: list[dict]) -> None:
    table = store.rows(module)
    table.clear()
    table.extend(dict(row) for row in rows)


@pytest.fixture(autouse=True)
def restore_state():
    snapshot = {
        module: [dict(row) for row in store.rows(module)]
        for module in ("commission", "maintenance", "voyage", "berth", "vessel")
    }
    yield
    for module, rows in snapshot.items():
        _reset_rows(module, rows)


def _action(service, entry_id: int, action: str):
    return service.run_action(entry_id, action)


def _accept_short_move():
    """走完整条短程移泊办理：提交 → 送泊位经办员 → 泊位确认受理。"""
    commission_svc = CommissionService()
    entry, _ = _action(commission_svc, SHORT_ID, "提交投用")
    assert entry is not None and entry["status"] == "待送泊位"
    entry, _ = _action(commission_svc, SHORT_ID, "送泊位经办员")
    assert entry is not None and entry["status"] == "待受理"
    berth_svc = BerthService()
    entry, msg = _action(berth_svc, BERTH_ID, "确认泊位")
    assert entry is not None, msg
    return entry


def test_short_move_can_be_sent_while_ocean_recheck_pending():
    """短程移泊不依赖远洋复验，复验未到也能送泊位经办员。"""
    commission_svc = CommissionService()
    entry, msg = _action(commission_svc, SHORT_ID, "提交投用")
    assert entry["status"] == "待送泊位", msg
    assert entry["可受理"] is True
    entry, msg = _action(commission_svc, SHORT_ID, "送泊位经办员")
    assert entry["status"] == "待受理", msg

    # 同船远洋申请仍卡在待复验，说明短程与远洋是并行办理而非串行。
    ocean = evaluate_commission(OCEAN_ID)
    assert ocean["可受理"] is False
    assert ocean["等待远洋复验"] == ["码头复验"]


def test_ocean_request_waits_before_recheck_arrives():
    """码头复验未到：远洋申请提交后留在等待，且不能确认远洋投用。"""
    commission_svc = CommissionService()
    entry, msg = _action(commission_svc, OCEAN_ID, "提交投用")
    assert entry["status"] == "待复验", msg
    assert entry["可受理"] is False

    entry, msg = _action(commission_svc, OCEAN_ID, "确认投用")
    assert entry is None, "复验未齐备不应允许确认远洋投用"
    assert "码头复验" in msg

    voyage = store.find("voyage", VOYAGE_ID)
    assert voyage["status"] == "待复验", "远洋出航申请不应被提前放行"


def test_ocean_recheck_confirmed_moves_voyage_to_pending_signoff():
    """远洋复验到场并确认后，原远洋出航申请由待复验切到待签认。"""
    MaintenanceService().run_action(5, "核验保养")
    commission_svc = CommissionService()
    _action(commission_svc, OCEAN_ID, "提交投用")

    entry, msg = _action(commission_svc, OCEAN_ID, "确认复验")
    assert entry is not None, msg
    assert entry["status"] == "待签认"

    voyage = store.find("voyage", VOYAGE_ID)
    assert voyage["status"] == "待签认"
    entry, msg = _action(commission_svc, OCEAN_ID, "确认投用")
    assert entry is not None, msg
    assert entry["status"] == "已投用"


def test_ocean_recheck_confirmation_is_blocked_while_pending():
    commission_svc = CommissionService()
    _action(commission_svc, OCEAN_ID, "提交投用")
    entry, msg = _action(commission_svc, OCEAN_ID, "确认复验")
    assert entry is None, "码头复验未完成时不能确认复验"
    assert "码头复验" in msg


def test_berth_operator_sees_short_move_acceptable_without_ocean_recheck():
    """泊位经办员看到短程申请此刻可受理，而不必等 S8 远洋复验齐备。"""
    CommissionService().run_action(SHORT_ID, "提交投用")
    CommissionService().run_action(SHORT_ID, "送泊位经办员")

    berth_svc = BerthService()
    view = berth_svc.get_entry(BERTH_ID)
    assert view["可受理"] is True
    assert view["需等待远洋复验"] is False
    assert view["等待远洋复验"] == "码头复验"
    assert "短程移泊" in view["投用核验说明"]

    entry, msg = berth_svc.run_action(BERTH_ID, "确认泊位")
    assert entry is not None, msg
    commission = store.find("commission", SHORT_ID)
    assert commission["status"] == "已投用"
    assert commission["已核验项目"] == "冷却检修"


def test_completed_short_move_can_replay_verified_items():
    """已经办成的移泊能回查当时已核验项目，后续保养变化不影响快照。"""
    _accept_short_move()
    commission = CommissionService().get_entry(SHORT_ID)
    assert commission["status"] == "已投用"
    assert commission["已核验项目"] == "冷却检修"
    assert commission["已核验项目明细"] == ["冷却检修"]
    assert commission["核验快照"] == [
        {"保养项目": "冷却检修", "核验时间": "2026-11-28"}
    ]
    # 即便冷却检修后来被调整回待核验，快照仍保留。
    MaintenanceService().run_action(4, "调整周期")
    assert CommissionService().get_entry(SHORT_ID)["已核验项目明细"] == ["冷却检修"]


def test_same_vessel_commission_cannot_overlap():
    """同船两项投用安排不能在同一时段重复确认。"""
    ocean = store.find("commission", OCEAN_ID)
    ocean["计划开始"] = "2026-11-28"
    ocean["计划结束"] = "2026-11-29"
    ocean["status"] = "待签认"

    ok, msg = check_commission_conflict(store.find("commission", SHORT_ID))
    assert not ok, "同一时段同船两项投用不应重复确认"
    assert "不能重复确认" in msg

    # 不重叠的时段可以确认。
    ocean["计划开始"] = "2026-12-01"
    ocean["计划结束"] = "2026-12-20"
    ok, _ = check_commission_conflict(store.find("commission", SHORT_ID))
    assert ok


def test_confirm_commission_rejects_overlapping_schedules():
    CommissionService().run_action(SHORT_ID, "提交投用")
    CommissionService().run_action(SHORT_ID, "送泊位经办员")

    ocean = store.find("commission", OCEAN_ID)
    ocean["计划开始"] = "2026-11-28"
    ocean["计划结束"] = "2026-11-29"
    ocean["status"] = "待签认"

    entry, msg = CommissionService().run_action(SHORT_ID, "确认受理")
    assert entry is None, msg
    assert "不能重复确认" in msg


def test_vessel_profile_links_commission_records_to_scope():
    """船舶档案关联到投用核验记录，后续操作据此查到适用范围。"""
    summary = vessel_commission_summary("S8")
    assert summary["关联投用核验"] == "1,2"
    short = [r for r in summary["投用核验记录"] if r["投用核验编号"] == SHORT_ID][0]
    ocean = [r for r in summary["投用核验记录"] if r["投用核验编号"] == OCEAN_ID][0]
    assert short["适用范围"] == "港内短程移泊"
    assert ocean["适用范围"] == "远洋航次"
    assert ocean["可受理"] is False
    assert summary["办理中航次安排"] == ["短程移泊"]


def test_voyage_signoff_blocked_until_ocean_commission_confirmed():
    """远洋投用未满足时不能签认远洋航次。"""
    voyage_svc = VoyageService()
    entry, msg = voyage_svc.run_action(VOYAGE_ID, "签认航次")
    assert entry is None, msg
    assert "远洋复验未齐备" in msg

    MaintenanceService().run_action(5, "核验保养")
    CommissionService().run_action(OCEAN_ID, "提交投用")
    entry, msg = voyage_svc.run_action(VOYAGE_ID, "签认航次")
    assert entry is None, "未确认投用时仍不能签认"
    assert "尚未确认投用" in msg

    CommissionService().run_action(OCEAN_ID, "确认复验")
    assert store.find("voyage", VOYAGE_ID)["status"] == "待签认"
    entry, msg = voyage_svc.run_action(VOYAGE_ID, "签认航次")
    assert entry is None, "复验确认但投用未最终确认时仍不能签认"
    assert "尚未确认投用" in msg

    CommissionService().run_action(OCEAN_ID, "确认投用")
    entry, msg = voyage_svc.run_action(VOYAGE_ID, "签认航次")
    assert entry is not None, msg
    assert entry["status"] == "已签认"


def test_short_commission_ignores_ocean_only_recheck():
    """远洋专属复验不进入短程移泊的依赖范围。"""
    short = evaluate(store.find("commission", SHORT_ID))
    assert short["待核验项目"] == []
    assert short["已核验项目"] == ["冷却检修"]
    ocean = evaluate(store.find("commission", OCEAN_ID))
    assert ocean["待核验项目"] == ["码头复验"]


def test_commission_created_for_vessel_back_links_profile():
    """新登记投用核验记录会回写到船舶档案的关联字段。"""
    commission_svc = CommissionService()
    entry, missing = commission_svc.create_entry({
        "船舶编号": "S8",
        "投用类型": "短程移泊",
        "关联保养": "4",
        "计划开始": "2026-11-30",
        "计划结束": "2026-11-30",
    })
    assert entry is not None, missing
    vessel = store.find("vessel", 4)
    assert str(entry["id"]) in vessel["关联投用核验"]


def test_missing_maintenance_results_cannot_confirm():
    commission_svc = CommissionService()
    entry, _ = commission_svc.create_entry({
        "船舶编号": "S8",
        "投用类型": "远洋航次",
        "关联保养": "5",
        "计划开始": "2027-01-01",
        "计划结束": "2027-01-10",
    })
    assert entry is not None
    result, msg = commission_svc.run_action(entry["id"], "提交投用")
    assert result["status"] == "待复验"
    result, msg = commission_svc.run_action(entry["id"], "确认投用")
    assert result is None, "保养结果未核验不能确认投用"
    assert "码头复验" in msg
    _ok, ready_msg = commission_ready(entry["id"], "远洋航次")
    assert "远洋复验未齐备" in ready_msg
