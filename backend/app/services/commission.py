"""投用核验领域服务：根据保养/复验结果恢复船舶投用，并限定可继续的航次安排。

一条投用核验记录对应一次“恢复投用”的办理。短程移泊只需要港内保养结果；
远洋航次必须等全部影响远洋的复验项目齐备。办理完成时冻结当时的已核验项目，
供泊位经办员、调度员和船舶档案回查。同一船舶的两项投用安排不能在同一时段
重复确认。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

SHORT_TYPE = "短程移泊"
OCEAN_TYPE = "远洋航次"
SCOPE_SHORT = "港内短程移泊"
SCOPE_OCEAN = "远洋航次"
OCEAN_SCOPES = ("远洋", OCEAN_TYPE, "全部", "远洋及短程")
CONFIRMED_STATUSES = ("已投用", "待签认")

# 动作别名：调度员、泊位经办员从不同入口触发时都落到同一套办理规则。
ACTION_ALIASES = {
    "提交投用": "提交投用",
    "提交投用申请": "提交投用",
    "提交投用请求": "提交投用",
    "送泊位经办员": "送泊位经办员",
    "送泊位": "送泊位经办员",
    "提交泊位经办员": "送泊位经办员",
    "确认复验": "确认复验",
    "远洋复验确认": "确认复验",
    "确认远洋复验": "确认复验",
    "确认受理": "确认受理",
    "受理投用": "确认受理",
    "确认投用": "确认投用",
    "确认远洋投用": "确认投用",
    "确认短程移泊投用": "确认投用",
    "退回补正": "退回补正",
    "退回": "退回补正",
}


def _split_ids(value: Any) -> list[str]:
    return [
        part.strip()
        for part in str(value or "")
        .replace("、", ",")
        .replace("；", ",")
        .replace(";", ",")
        .split(",")
        if part.strip()
    ]


def _item_ids(entry: dict[str, Any]) -> list[int]:
    return [int(part) for part in _split_ids(entry.get("关联保养")) if part.isdigit()]


def resolve_vessel(value: str | int) -> dict[str, Any] | None:
    """按编号或船名找到船舶，兼容 S8 这类船名。"""
    text = str(value or "").strip()
    for row in store.rows("vessel"):
        if str(row.get("id")) == text or str(row.get("船名")) == text:
            return row
    return None


def vessel_aliases(value: str | int) -> set[str]:
    vessel = resolve_vessel(value)
    aliases = {str(value).strip()} if str(value).strip() else set()
    if vessel is not None:
        aliases.add(str(vessel.get("id")))
        aliases.add(str(vessel.get("船名")))
    return aliases


def same_vessel(left: str | int, right: str | int) -> bool:
    return bool(vessel_aliases(left) & vessel_aliases(right))


def _applies_to(item: dict[str, Any], commission_type: str) -> bool:
    scope = str(item.get("影响范围") or "")
    if commission_type == SHORT_TYPE:
        # 只影响远洋的复验项目不阻挡短程移泊。
        return scope not in (OCEAN_TYPE, "远洋")
    return scope in ("", *OCEAN_SCOPES)


def required_items(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """这条投用记录在当前投用类型下真正依赖的保养/复验项目。"""
    vessel_value = str(entry.get("船舶编号") or "")
    ids = _item_ids(entry)
    rows = [
        row for row in store.rows("maintenance")
        if same_vessel(row.get("船舶编号"), vessel_value)
        and (not ids or int(row.get("id", 0)) in ids)
    ]
    return [row for row in rows if _applies_to(row, str(entry.get("投用类型") or ""))]


def pending_ocean_items(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """同船尚未完成、且会影响远洋投用的复验项目。"""
    vessel_value = str(entry.get("船舶编号") or "")
    return [
        row for row in store.rows("maintenance")
        if same_vessel(row.get("船舶编号"), vessel_value)
        and str(row.get("影响范围") or "") in OCEAN_SCOPES
        and row.get("status") != "已核验"
    ]


def item_names(items: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("保养项目") or f"保养记录{item.get('id')}") for item in items]


def _frozen_names(entry: dict[str, Any]) -> list[str]:
    snapshot = entry.get("核验快照")
    if isinstance(snapshot, list):
        names = [
            str(item.get("保养项目"))
            for item in snapshot
            if isinstance(item, dict) and item.get("保养项目")
        ]
        if names:
            return names
    return [name for name in _split_ids(entry.get("已核验项目")) if name]


def evaluate(entry: dict[str, Any]) -> dict[str, Any]:
    """计算这条投用记录此刻能否受理，以及可以继续哪种航次安排。"""
    commission_type = str(entry.get("投用类型") or SHORT_TYPE)
    frozen = entry.get("status") == "已投用"
    items = required_items(entry)
    verified = [item for item in items if item.get("status") == "已核验"]
    missing = [item for item in items if item.get("status") != "已核验"]
    ocean_pending = pending_ocean_items(entry)

    if frozen:
        verified_names = _frozen_names(entry)
        missing = []
        acceptable = bool(verified_names)
    else:
        verified_names = item_names(verified)
        acceptable = bool(items) and not missing

    allowed = [commission_type] if acceptable else []

    if frozen:
        explanation = f"{commission_type}投用已办成，已核验项目按办理时快照保留"
    elif not items:
        explanation = "未关联保养结果，不能确认投用"
    elif acceptable and commission_type == OCEAN_TYPE:
        explanation = "远洋复验已齐备，可确认远洋投用"
    elif acceptable:
        explanation = "短程移泊所需保养结果已核验，无需等待远洋复验"
    elif commission_type == OCEAN_TYPE:
        explanation = (
            f"远洋复验未齐备（待确认：{'、'.join(item_names(missing))}），暂不能确认远洋投用"
        )
    else:
        explanation = f"短程移泊所需保养结果未核验（待确认：{'、'.join(item_names(missing))}）"

    return {
        "投用核验编号": entry.get("id"),
        "投用类型": commission_type,
        "适用范围": SCOPE_SHORT if commission_type == SHORT_TYPE else SCOPE_OCEAN,
        "可受理": acceptable,
        "可继续航次安排": allowed,
        "已核验项目": verified_names,
        "待核验项目": item_names(missing),
        "等待远洋复验": item_names(ocean_pending),
        "说明": explanation,
    }


def evaluate_commission(entry_id: str | int) -> dict[str, Any] | None:
    for row in store.rows("commission"):
        if str(row.get("id")) == str(entry_id):
            return evaluate(row)
    return None


def commission_ready(
    entry_id: str | int,
    commission_type: str,
    require_confirmed: bool = False,
) -> tuple[bool, str]:
    """给航次/泊位等后续操作使用的适用范围校验。"""
    entry = None
    for row in store.rows("commission"):
        if str(row.get("id")) == str(entry_id):
            entry = row
            break
    if entry is None:
        return False, f"投用核验记录 {entry_id} 不存在"
    if str(entry.get("投用类型")) != commission_type:
        return False, f"投用核验记录 {entry_id} 不适用于{commission_type}"
    if entry.get("status") == "已退回":
        return False, f"投用核验记录 {entry_id} 已退回补正"
    if require_confirmed and entry.get("status") != "已投用":
        result = evaluate(entry)
        if not result["可受理"]:
            return False, result["说明"]
        return False, (
            f"投用核验记录 {entry_id} 当前状态为「{entry.get('status')}」，尚未确认投用"
        )
    result = evaluate(entry)
    if not result["可受理"]:
        return False, result["说明"]
    return True, ""


def _overlaps(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    try:
        a_start = date.fromisoformat(start_a)
        a_end = date.fromisoformat(end_a)
        b_start = date.fromisoformat(start_b)
        b_end = date.fromisoformat(end_b)
    except (ValueError, TypeError):
        return False
    return a_start <= b_end and a_end >= b_start


def check_commission_conflict(entry: dict[str, Any]) -> tuple[bool, str]:
    """同一船舶的两项投用安排不能在同一时段重复确认。"""
    start = str(entry.get("计划开始") or "")
    end = str(entry.get("计划结束") or "")
    for other in store.rows("commission"):
        if int(other.get("id", 0)) == int(entry.get("id", 0)):
            continue
        if not same_vessel(other.get("船舶编号"), entry.get("船舶编号")):
            continue
        if other.get("status") not in CONFIRMED_STATUSES:
            continue
        if _overlaps(start, end, str(other.get("计划开始") or ""), str(other.get("计划结束") or "")):
            return False, (
                f"船舶 {entry.get('船舶编号')} 的投用安排 {other.get('id')}"
                f"（{other.get('投用类型', '')}）已占用 {other.get('计划开始')} 至 "
                f"{other.get('计划结束')}，同一时段不能重复确认"
            )
    return True, ""


def find_linked_voyage(entry: dict[str, Any]) -> dict[str, Any] | None:
    entry_id = str(entry.get("id", ""))
    arrangement = str(entry.get("航次安排") or "")
    for voyage in store.rows("voyage"):
        if str(voyage.get("投用核验编号") or "") == entry_id:
            return voyage
    if arrangement.isdigit():
        return store.find("voyage", int(arrangement))
    return None


def find_linked_berth(entry: dict[str, Any]) -> dict[str, Any] | None:
    entry_id = str(entry.get("id", ""))
    berth_id = str(entry.get("关联泊位") or "")
    for berth in store.rows("berth"):
        if str(berth.get("投用核验编号") or "") == entry_id:
            return berth
    if berth_id.isdigit():
        return store.find("berth", int(berth_id))
    return None


def commission_for_vessel(vessel_value: str | int) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("commission")
        if same_vessel(row.get("船舶编号"), vessel_value)
    ]


def commission_summaries(vessel_value: str | int, exclude_id: int | None = None) -> list[dict[str, Any]]:
    summaries = []
    for row in commission_for_vessel(vessel_value):
        if exclude_id is not None and int(row.get("id", 0)) == int(exclude_id):
            continue
        result = evaluate(row)
        summaries.append({
            "投用核验编号": row.get("id"),
            "投用类型": row.get("投用类型"),
            "status": row.get("status"),
            "适用范围": result["适用范围"],
            "可受理": result["可受理"],
            "说明": result["说明"],
            "计划开始": row.get("计划开始"),
            "计划结束": row.get("计划结束"),
        })
    return summaries


def vessel_commission_summary(vessel_value: str | int) -> dict[str, Any]:
    """船舶档案上的投用核验关联：后续操作可据此查到适用范围。"""
    records = []
    confirmed: list[str] = []
    pending: list[str] = []
    for row in commission_for_vessel(vessel_value):
        result = evaluate(row)
        stage = "已投用" if row.get("status") == "已投用" else (
            "已退回" if row.get("status") == "已退回" else "办理中"
        )
        records.append({
            "投用核验编号": row.get("id"),
            "投用类型": row.get("投用类型"),
            "status": row.get("status"),
            "阶段": stage,
            "适用范围": result["适用范围"],
            "可受理": result["可受理"],
            "说明": result["说明"],
        })
        bucket = confirmed if stage == "已投用" else pending
        for item in result["可继续航次安排"]:
            if item not in bucket:
                bucket.append(item)
    ids = [str(row.get("id")) for row in commission_for_vessel(vessel_value)]
    return {
        "关联投用核验": ",".join(ids),
        "投用核验记录": records,
        "可继续航次安排": confirmed,
        "办理中航次安排": pending,
    }


def _fill_verified_snapshot(entry: dict[str, Any]) -> list[str]:
    """办成投用时冻结当时的核验项目，后续保养状态变化也能回查。"""
    result = evaluate(entry)
    names = result["已核验项目"]
    entry["已核验项目"] = "、".join(names)
    entry["核验快照"] = [
        {"保养项目": name, "核验时间": date.today().isoformat()}
        for name in names
    ]
    entry["投用确认时间"] = date.today().isoformat()
    return names


def _cascade_voyage(entry: dict[str, Any], from_status: str, to_status: str) -> str:
    voyage = find_linked_voyage(entry)
    if voyage is None:
        return ""
    if voyage.get("status") == from_status:
        voyage["status"] = to_status
        voyage["pending"] = to_status != "已完成"
        if to_status == "待签认":
            voyage["航次状态"] = "远洋出航申请待签认"
        return f"航次 {voyage.get('id')} 已由{from_status}切换为{to_status}"
    return ""


def _cascade_berth(entry: dict[str, Any]) -> str:
    berth = find_linked_berth(entry)
    if berth is None:
        return ""
    if berth.get("status") in ("草稿", "待确认"):
        berth["status"] = "已确认"
        berth["pending"] = False
        return f"泊位安排 {berth.get('id')} 已受理"
    return ""


class CommissionService(BaseModuleService):
    MODULE = "commission"
    ENTITY = "投用核验记录"
    OPERATION_TERM = "确认投用"
    LIST_FIELDS = [
        "船舶编号", "投用类型", "航次安排", "关联保养", "核验项目",
        "已核验项目", "计划开始", "计划结束", "关联泊位", "备注说明",
    ]
    REQUIRED_FIELDS = ["船舶编号", "投用类型", "关联保养"]
    STATUS_ORDER = ["草稿", "待复验", "待送泊位", "待受理", "待签认", "已退回", "已投用"]
    ACTION_RULES = {
        "提交投用": "待复验",
        "送泊位经办员": "待受理",
        "确认复验": "待签认",
        "确认受理": "已投用",
        "确认投用": "已投用",
        "退回补正": "已退回",
    }
    NEGATIVE_ACTIONS = ["退回补正"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]] | tuple[dict[str, Any] | None, str]:
        commission_type = str(values.get("投用类型") or "").strip()
        if commission_type not in (SHORT_TYPE, OCEAN_TYPE):
            return None, f"投用类型必须是「{SHORT_TYPE}」或「{OCEAN_TYPE}」"

        vessel_value = str(values.get("船舶编号") or "").strip()
        vessel = resolve_vessel(vessel_value)
        if vessel is None:
            return None, f"船舶 {vessel_value} 不存在"

        # 未显式关联保养时默认取该船全部保养记录，影响范围由各条保养记录决定。
        if not _split_ids(values.get("关联保养")):
            maintenance_ids = [
                row.get("id") for row in store.rows("maintenance")
                if same_vessel(row.get("船舶编号"), vessel_value)
            ]
            values["关联保养"] = ",".join(str(item) for item in maintenance_ids if item is not None)

        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing

        # 船舶档案和泊位安排反向关联这条投用核验记录，后续操作才查得到适用范围。
        vessel["关联投用核验"] = ",".join(
            str(row.get("id")) for row in commission_for_vessel(vessel_value)
        )
        berth_id = str(entry.get("关联泊位") or "")
        if berth_id.isdigit():
            berth = store.find("berth", int(berth_id))
            if berth is not None:
                berth["投用核验编号"] = entry.get("id")
        return entry, []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        return self.decorate(entry)

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self.decorate(row) for row in rows], total

    def decorate(self, entry: dict[str, Any]) -> dict[str, Any]:
        result = evaluate(entry)
        view = dict(entry)
        # 列表字段保持后端原始字符串，派生信息放到单独键上，导出和筛选不受影响。
        view.update({
            "投用核验编号": result["投用核验编号"],
            "适用范围": result["适用范围"],
            "可受理": result["可受理"],
            "可继续航次安排": "、".join(result["可继续航次安排"]),
            "待核验项目": "、".join(result["待核验项目"]),
            "等待远洋复验": "、".join(result["等待远洋复验"]),
            "投用说明": result["说明"],
            "已核验项目明细": result["已核验项目"],
            "评估明细": result,
        })
        view["同船投用记录"] = commission_summaries(
            entry.get("船舶编号"), exclude_id=int(entry.get("id", 0))
        )
        voyage = find_linked_voyage(entry)
        view["关联航次"] = (
            {
                "id": voyage.get("id"),
                "status": voyage.get("status"),
                "计划离港": voyage.get("计划离港"),
                "投用核验编号": voyage.get("投用核验编号"),
            }
            if voyage is not None else None
        )
        berth = find_linked_berth(entry)
        view["关联泊位安排"] = (
            {
                "id": berth.get("id"),
                "status": berth.get("status"),
                "泊位编号": berth.get("泊位编号"),
                "投用核验编号": berth.get("投用核验编号"),
            }
            if berth is not None else None
        )
        return view

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        action = ACTION_ALIASES.get(action.strip(), action.strip())

        if action == "退回补正":
            result, message = self._set_status(
                entry, "已退回", abnormal=True, message="投用核验已退回补正"
            )
        elif action == "提交投用":
            result, message = self._submit(entry)
        elif action == "送泊位经办员":
            result, message = self._send_to_berth(entry)
        elif action == "确认复验":
            result, message = self._confirm_recheck(entry)
        elif action in ("确认受理", "确认投用"):
            result, message = self._confirm_commission(entry, action)
        else:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if result is None:
            return None, message
        return self.decorate(result), message

    def _set_status(
        self,
        entry: dict[str, Any],
        status: str,
        *,
        abnormal: bool = False,
        pending: bool | None = None,
        message: str = "",
    ) -> tuple[dict[str, Any], str]:
        entry["status"] = status
        entry["pending"] = pending if pending is not None else status != "已投用"
        entry["abnormal"] = abnormal
        return entry, message

    def _submit(self, entry: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if entry.get("status") != "草稿":
            return entry, f"投用请求已提交，当前状态为「{entry.get('status')}」"
        result = evaluate(entry)
        entry["核验项目"] = "、".join(result["已核验项目"] + result["待核验项目"])
        entry["已核验项目"] = "、".join(result["已核验项目"])
        commission_type = str(entry.get("投用类型"))

        if result["可受理"]:
            if commission_type == OCEAN_TYPE:
                cascade = _cascade_voyage(entry, "待复验", "待签认")
                message = "远洋投用请求已提交，远洋复验已齐备，可继续远洋航次安排"
                if cascade:
                    message = f"{message}；{cascade}"
                return self._set_status(entry, "待签认", pending=True, message=message)
            return self._set_status(
                entry, "待送泊位", pending=True,
                message="短程移泊投用请求已提交，可送泊位经办员受理",
            )

        # 远洋复验未齐备的申请留在等待，不提前放行远洋航次。
        self._set_status(entry, "待复验", abnormal=True, pending=True)
        entry["适用范围"] = result["适用范围"]
        return entry, f"{commission_type}投用请求已提交，复验未齐备，留在等待：{result['说明']}"

    def _send_to_berth(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("投用类型") != SHORT_TYPE:
            return None, "只有短程移泊申请可以送泊位经办员"
        if entry.get("status") != "待送泊位":
            # 远洋复验未齐备时仍允许送短程申请；其他状态按流程拒收。
            result = evaluate(entry)
            if entry.get("status") == "待复验" and result["可受理"]:
                return self._set_status(
                    entry, "待受理", pending=True,
                    message=f"短程移泊申请已送泊位经办员（投用核验 {entry.get('id')}）",
                )
            return None, f"当前状态「{entry.get('status')}」不能送泊位经办员"
        return self._set_status(
            entry, "待受理", pending=True,
            message=f"短程移泊申请已送泊位经办员（投用核验 {entry.get('id')}）",
        )

    def _confirm_recheck(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("投用类型") != OCEAN_TYPE:
            return None, "只有远洋航次投用需要确认复验"
        if entry.get("status") != "待复验":
            return entry, f"当前状态「{entry.get('status')}」无需确认复验"
        result = evaluate(entry)
        if not result["可受理"]:
            entry["abnormal"] = True
            return None, f"复验确认失败：{result['说明']}"

        # 复验确认只放行远洋航次到待签认，真正占用投用时段在确认投用时才校验，
        # 这样同船的短程移泊与远洋复验可以并行办理。
        entry["已核验项目"] = "、".join(result["已核验项目"])
        self._set_status(entry, "待签认", pending=True)
        cascade = _cascade_voyage(entry, "待复验", "待签认")
        message = "远洋复验已确认，投用核验进入待签认"
        return entry, f"{message}；{cascade}" if cascade else message

    def _confirm_commission(
        self, entry: dict[str, Any], action: str
    ) -> tuple[dict[str, Any] | None, str]:
        commission_type = str(entry.get("投用类型"))
        expected = "待受理" if commission_type == SHORT_TYPE else "待签认"
        if entry.get("status") != expected:
            if entry.get("status") == "待复验":
                result = evaluate(entry)
                return None, f"投用确认失败：复验未齐备（待确认：{'、'.join(result['待核验项目'])}）"
            return None, f"当前状态「{entry.get('status')}」不能确认{commission_type}投用"
        result = evaluate(entry)
        if not result["可受理"]:
            entry["abnormal"] = True
            return None, f"投用确认失败：{result['说明']}"
        ok, msg = check_commission_conflict(entry)
        if not ok:
            entry["abnormal"] = True
            return None, f"投用确认失败：{msg}"

        names = _fill_verified_snapshot(entry)
        self._set_status(entry, "已投用", pending=False)
        cascade = _cascade_berth(entry) if commission_type == SHORT_TYPE else ""
        message = f"{commission_type}投用已确认，核验项目：{'、'.join(names)}"
        return entry, f"{message}；{cascade}" if cascade else message

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["short_ready"] = sum(
            1 for row in rows
            if row.get("投用类型") == SHORT_TYPE and evaluate(row)["可受理"]
        )
        base["ocean_ready"] = sum(
            1 for row in rows
            if row.get("投用类型") == OCEAN_TYPE and evaluate(row)["可受理"]
        )
        return base
