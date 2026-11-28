"""航次编排领域服务：跨模块业务链路（船舶+航线→航次、租船合约→航次、航次→货物/舱单）校验。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.cross_module import (
    charter_active_for_vessel,
    route_confirmed,
    vessel_confirmed,
)
from app.store import store


class VoyageService(BaseModuleService):
    MODULE = "voyage"
    ENTITY = "航次"
    OPERATION_TERM = "签认航次"
    LIST_FIELDS = ["船舶编号", "航线编号", "计划离港", "计划到港", "实际离港", "实际到港", "航次状态", "投用核验编号", "备注说明"]
    REQUIRED_FIELDS = ["船舶编号", "航线编号", "计划离港"]
    STATUS_ORDER = ["草稿", "待复验", "待签认", "已签认", "已完成"]
    ACTION_RULES = {"签认航次": "已签认", "推迟离港": "待签认", "标记完成": "已完成"}
    NEGATIVE_ACTIONS = []

    def decorate(self, entry: dict[str, Any]) -> dict[str, Any]:
        """航次详情带出投用核验的适用范围，未满足远洋要求时说明卡点。"""
        from app.services.commission import OCEAN_TYPE, evaluate_commission

        view = dict(entry)
        commission_id = str(entry.get("投用核验编号") or "")
        if not commission_id:
            return view
        result = evaluate_commission(commission_id) or {}
        view["投用核验记录"] = commission_id
        view["投用核验状态"] = result.get("说明", f"投用核验记录 {commission_id} 不存在")
        view["可继续航次安排"] = "、".join(result.get("可继续航次安排", []))
        view["远洋投用可确认"] = OCEAN_TYPE in result.get("可继续航次安排", [])
        view["等待远洋复验"] = "、".join(result.get("等待远洋复验", []))
        return view

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self.decorate(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        return self.decorate(entry) if entry is not None else None

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]] | tuple[dict[str, Any] | None, str]:
        # 基础必填校验
        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing

        # 跨模块校验：船舶必须已确认
        vessel_id = values.get("船舶编号", "")
        ok, msg = vessel_confirmed(vessel_id)
        if not ok:
            return None, f"创建航次失败：{msg}"

        # 跨模块校验：航线必须已确认
        route_id = values.get("航线编号", "")
        ok, msg = route_confirmed(route_id)
        if not ok:
            return None, f"创建航次失败：{msg}"

        # 跨模块校验：租船合约必须有效
        ok, msg = charter_active_for_vessel(vessel_id)
        if not ok:
            return None, f"创建航次失败：{msg}"

        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 签认远洋航次前确认：关联的投用核验必须已满足远洋要求
        voyage = store.find(self.MODULE, entry_id)
        if voyage is not None and action == "签认航次":
            commission_id = str(voyage.get("投用核验编号") or "")
            if commission_id:
                from app.services.commission import OCEAN_TYPE, commission_ready
                ok, msg = commission_ready(commission_id, OCEAN_TYPE, require_confirmed=True)
                if not ok:
                    return None, f"签认航次失败：{msg}"

        # 标记完成时触发舱单待签发
        result, msg = super().run_action(entry_id, action)
        if result is not None and action == "标记完成":
            from app.services.cross_module import voyage_complete_triggers_manifest
            voyage = store.find("voyage", entry_id)
            if voyage and voyage_complete_triggers_manifest(entry_id):
                msg = f"航次已完成，请关注舱单编制"
        return result, msg
