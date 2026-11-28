"""泊位安排领域服务：跨模块业务链路（投用核验→泊位受理）校验。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.commission import (
    SHORT_TYPE,
    commission_ready,
    evaluate_commission,
)
from app.store import store


class BerthService(BaseModuleService):
    MODULE = "berth"
    ENTITY = "泊位安排"
    OPERATION_TERM = "确认泊位"
    LIST_FIELDS = ["港口名称", "泊位编号", "靠泊船舶", "计划靠泊", "计划离泊", "实际靠泊", "实际离泊", "投用核验编号", "备注说明"]
    REQUIRED_FIELDS = ["港口名称", "泊位编号", "靠泊船舶"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已完成"]
    ACTION_RULES = {"确认泊位": "已确认", "调整时间": "待确认", "标记完成": "已完成"}
    NEGATIVE_ACTIONS = []

    def decorate(self, entry: dict[str, Any]) -> dict[str, Any]:
        """泊位经办员视角：这条安排此刻能否受理，卡在哪项复验。"""
        commission_id = str(entry.get("投用核验编号") or "")
        view = dict(entry)
        if not commission_id:
            view["可受理"] = True
            view["需等待远洋复验"] = False
            view["等待远洋复验"] = ""
            view["投用核验说明"] = "未关联投用核验记录，按普通泊位安排受理"
            return view
        result = evaluate_commission(commission_id) or {}
        view["投用核验记录"] = commission_id
        view["可受理"] = bool(result.get("可受理"))
        view["投用核验说明"] = result.get("说明", f"投用核验记录 {commission_id} 不存在")
        view["等待远洋复验"] = "、".join(result.get("等待远洋复验", []))
        # 短程移泊不依赖远洋复验；远洋安排未齐备时泊位经办员必须等复验。
        view["需等待远洋复验"] = bool(
            result.get("投用类型") == "远洋航次" and not result.get("可受理")
        )
        view["适用范围"] = result.get("适用范围")
        return view

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self.decorate(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        return self.decorate(entry) if entry is not None else None

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        commission_id = str(entry.get("投用核验编号") or "")
        if action == "确认泊位" and commission_id:
            ok, msg = commission_ready(commission_id, SHORT_TYPE)
            if not ok:
                return None, f"确认泊位失败：{msg}"

        result, message = super().run_action(entry_id, action)

        # 泊位经办员确认泊位即完成短程移泊投用，回填当时已核验项目。
        if result is not None and action == "确认泊位" and commission_id:
            from app.services.commission import CommissionService

            commission = store.find("commission", int(commission_id))
            if commission is not None and commission.get("status") == "待受理":
                confirmed, commission_msg = CommissionService().run_action(
                    int(commission_id), "确认受理"
                )
                if confirmed is None:
                    return None, f"确认泊位失败：{commission_msg}"
                message = f"{message}；{commission_msg}"
        return result, message
