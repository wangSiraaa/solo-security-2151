"""舞台席：演员任务、台侧演练、一次性试读与开场回执。

舞台席在阅卷台证据分类之上做"能不能上台"的判定，核心规则：

1. 演员同名不等于证据同源：另一个班（另一卷）的同名保密排练是别人私有 COW
   工作产品，没有绑定本卷接盘记录的来源，一律不能写进本班正式台本。
2. 旧版删节政策只允许已公演原词；新版替词政策必须证明现场演员在新版本上
   实际过台（登记的台侧演练引用的是本卷获准出处）。
3. 新稿出来后只够一次现场试读（一次性席位），经办人必须实际占用它；重复
   占用同一席位被拒绝。
4. 试读若对应早前的同名私有排练，只能留缺证记录，原试读不得自动证成可公演。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from ..ledger import Ledger
from ..review import ReviewDesk
from .editorial import APPROVED_AMENDMENT, ARCHIVE_ONLY_WORK_PAGE, STAGED_ORIGINAL
from .permissions import PERFORM_IN_PUBLIC, REHEARSE_ON_STAGE

# 两种处理同一批预约的政策。
POLICY_DELETE = "staged_version_with_deletions"  # 沿用以前获准的公演版组织删节
POLICY_SUBSTITUTE = "substitute_new_reading"  # 采纳新获准替词重新过台

# 台侧演练的来源性质。
DRILL_PUBLIC_EVIDENCE = "PUBLIC_EVIDENCE_DRILL"
DRILL_PRIVATE_WORK = "PRIVATE_WORK_DRILL"

# 开场回执里该段的实际处置（三态：演原词/演替词/按合约删段）。
PLAYED_STAGED = "PLAYED_STAGED_ORIGINAL"
PLAYED_SUBSTITUTE = "PLAYED_APPROVED_SUBSTITUTE"
SEGMENT_DELETED = "SEGMENT_DELETED_PER_CONTRACT"
OPENING_DISPOSITIONS = {PLAYED_STAGED, PLAYED_SUBSTITUTE, SEGMENT_DELETED}


class StageError(RuntimeError):
    pass


class StageDesk:
    def __init__(self, case_dir: str | Path, stage_manager_id: str):
        self.case_dir = Path(case_dir)
        self.manager_id = stage_manager_id
        self.ledger = Ledger(self.case_dir)
        self.review = ReviewDesk(case_dir, stage_manager_id)
        # 绑定到本卷接盘记录的外部卷引用；未登记的外卷同名排练不予采信。
        self._bound_cases = self._load_bound_cases()

    # ------------------------------------------------------------------
    # 授权
    # ------------------------------------------------------------------

    def _actor_grant(self, actor_id: str, permission: str) -> Optional[Dict[str, Any]]:
        """演员准演以 ACTOR_GRANT 记录为准；撤销记录/授权修订同样生效。"""
        revoked_by_amendment = set()
        for record in self.ledger.find("AUTHORIZATION_AMENDMENT"):
            payload = record.get("payload", {})
            target = payload.get("target_investigator", "*")
            if target in {"*", actor_id}:
                revoked_by_amendment.update(payload.get("revoke_permissions", []))
        if permission in revoked_by_amendment:
            return None
        # 撤销是只追加的独立记录；存在针对该演员+权限的撤销即视为已撤。
        for revocation in self.ledger.find("ACTOR_GRANT_REVOCATION"):
            payload = revocation["payload"]
            if payload.get("actor_id") == actor_id and payload.get("permission") == permission:
                return None
        for record in self.ledger.find("ACTOR_GRANT"):
            payload = record["payload"]
            if payload.get("actor_id") != actor_id:
                continue
            if payload.get("permission") != permission:
                continue
            if payload.get("revoked"):
                return None
            return record
        return None

    def grant_actor_permission(
        self, actor_id: str, permission: str, *, authorized_by: str, reason: str
    ) -> Dict[str, Any]:
        if permission not in {REHEARSE_ON_STAGE, PERFORM_IN_PUBLIC}:
            raise StageError(f"未知的演员准演权限: {permission}")
        payload = {
            "kind": "actor_permission_grant",
            "actor_id": actor_id,
            "permission": permission,
            "authorized_by": authorized_by,
            "reason": reason,
            "revoked": False,
            "intake_record_id": self.review.intake_record["id"],
        }
        return self.ledger.append("ACTOR_GRANT", payload, actor=authorized_by)

    def revoke_actor_permission(
        self, actor_id: str, permission: str, *, authorized_by: str, reason: str
    ) -> Dict[str, Any]:
        grant = self._actor_grant(actor_id, permission)
        if grant is None:
            raise StageError(f"演员 {actor_id} 没有可撤的 {permission} 授权")
        payload = {
            "kind": "actor_permission_revocation",
            "actor_id": actor_id,
            "permission": permission,
            "authorized_by": authorized_by,
            "reason": reason,
            "revoked_grant_record_id": grant["id"],
            "intake_record_id": self.review.intake_record["id"],
        }
        return self.ledger.append("ACTOR_GRANT_REVOCATION", payload, actor=authorized_by)

    def _require_actor(self, actor_id: str, permission: str) -> None:
        if self._actor_grant(actor_id, permission) is None:
            raise StageError(f"演员 {actor_id} 缺少 {permission}，任务不能登记/上台")

    # ------------------------------------------------------------------
    # 跨卷引用登记：只有显式绑定接盘记录的外卷才可作为出处
    # ------------------------------------------------------------------

    def bind_external_case(
        self,
        external_case_dir: str | Path,
        *,
        label: str,
        external_investigator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """登记一个外卷引用，并指定以哪个调查员身份查看其工作层。

        COW 按调查员隔离；不绑定的外卷同名排练在本席授权范围内视同缺证。
        绑定后即使能看见外卷指定调查员的私有 COW 层，其工作产品仍被归为
        私有材料，不能证成本场可公演。
        """
        external = Path(external_case_dir)
        external_ledger = Ledger(external)
        intake = external_ledger.latest("INTAKE")
        if intake is None:
            raise StageError(f"外卷 {external} 没有 INTAKE 交接记录，不能绑定")
        payload = {
            "kind": "external_case_binding",
            "label": label,
            "case_dir": str(external),
            "external_investigator_id": external_investigator_id or self.manager_id,
            "external_intake_record_id": intake["id"],
            "external_source": intake["payload"]["handoff"]["source"],
            "external_generation": intake["payload"]["handoff"]["generation"],
            "bound_to_intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("EXTERNAL_CASE_BINDING", payload, actor=self.manager_id)
        self._bound_cases = self._load_bound_cases()
        return record

    def _load_bound_cases(self) -> Dict[str, Dict[str, Any]]:
        bound: Dict[str, Dict[str, Any]] = {}
        for record in self.ledger.find("EXTERNAL_CASE_BINDING"):
            payload = record["payload"]
            bound[payload["case_dir"]] = payload
        return bound

    # ------------------------------------------------------------------
    # 台侧演练 / 试读登记
    # ------------------------------------------------------------------

    def _verify_line_provenance(
        self, entry_id: str, *, external_case_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """向阅卷台求证一段词的来源，返回可判定的来源结论。"""
        if external_case_dir is not None:
            if external_case_dir not in self._bound_cases:
                # 未绑定本卷接盘记录的外卷同名排练：别人的私有保密材料。
                return {
                    "status": "UNBOUND_EXTERNAL_PRIVATE_REHEARSAL",
                    "drill_class": DRILL_PRIVATE_WORK,
                    "public_eligible": False,
                    "reason": "另一班/另一卷的同名排练未绑定本卷接盘出处，不得写入正式台本",
                    "external_case_dir": external_case_dir,
                }
            binding = self._bound_cases[external_case_dir]
            desk = ReviewDesk(
                external_case_dir, binding.get("external_investigator_id", self.manager_id)
            )
            response = desk.request_entry(entry_id=entry_id)
        else:
            response = self.review.request_entry(entry_id=entry_id)

        status = response["conclusion"]["payload"]["status"]
        result = response["conclusion"]["payload"]["result"]
        if status in {"INVESTIGATOR_WORK_PRODUCT", "INVESTIGATOR_FIRST_WRITE_PROVENANCED"}:
            return {
                "status": status,
                "drill_class": DRILL_PRIVATE_WORK,
                "public_eligible": False,
                "reason": result.get("warning", "私有 COW 工作产品，不能沿用接盘原始存在证明"),
                "conclusion_record_id": response["conclusion"]["id"],
            }
        if status in {"PHYSICAL_PRESENT_AT_INTAKE", "REPLAYED_PRESENT"}:
            return {
                "status": status,
                "drill_class": DRILL_PUBLIC_EVIDENCE,
                "public_eligible": True,
                "category": (
                    STAGED_ORIGINAL if status == "PHYSICAL_PRESENT_AT_INTAKE" else APPROVED_AMENDMENT
                ),
                "conclusion_record_id": response["conclusion"]["id"],
                "evidence_refs": response["conclusion"]["payload"].get("evidence_refs", []),
            }
        # ABSENT_IN_AUTHORIZED_SCOPE（含别人私有 COW 层本席不可见）同样不能支撑公开上台。
        return {
            "status": status,
            "drill_class": DRILL_PRIVATE_WORK,
            "public_eligible": False,
            "reason": (
                result.get("warning")
                or f"来源结论 {status} 不足以支撑公开上台；同名不等于同源"
            ),
            "conclusion_record_id": response["conclusion"]["id"],
        }

    def register_drill(
        self,
        actor_id: str,
        entry_id: str,
        *,
        external_case_dir: Optional[str] = None,
        note: str = "",
    ) -> Dict[str, Any]:
        """登记一次实际台侧演练；演员须有台侧演练资格。"""
        self._require_actor(actor_id, REHEARSE_ON_STAGE)
        provenance = self._verify_line_provenance(
            entry_id, external_case_dir=external_case_dir
        )
        payload = {
            "kind": "stage_drill",
            "actor_id": actor_id,
            "entry_id": entry_id,
            "external_case_dir": external_case_dir,
            "note": note,
            "provenance": provenance,
            "public_eligible": provenance["public_eligible"],
            "intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("STAGE_DRILL", payload, actor=self.manager_id)
        return record

    def occupy_read_through(
        self,
        slot_id: str,
        actor_id: str,
        entry_id: str,
        *,
        external_case_dir: Optional[str] = None,
        note: str = "",
    ) -> Dict[str, Any]:
        """占用唯一一次现场试读席位；同席位只准占用一次，且须实际过台。"""
        existing = [
            r
            for r in self.ledger.find("READ_THROUGH")
            if r["payload"].get("slot_id") == slot_id
        ]
        if existing:
            record = existing[0]
            return {
                "record": record,
                "refused": True,
                "reason": f"试读席位 {slot_id} 已被 {record['payload']['actor_id']} 占用，一次性席位不可重复占用",
            }
        self._require_actor(actor_id, REHEARSE_ON_STAGE)
        provenance = self._verify_line_provenance(
            entry_id, external_case_dir=external_case_dir
        )
        payload = {
            "kind": "one_shot_read_through",
            "slot_id": slot_id,
            "actor_id": actor_id,
            "entry_id": entry_id,
            "external_case_dir": external_case_dir,
            "note": note,
            "provenance": provenance,
            "occupied": True,
            "intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("READ_THROUGH", payload, actor=self.manager_id)
        return {"record": record, "refused": False}

    # ------------------------------------------------------------------
    # 练习单可过台性校验
    # ------------------------------------------------------------------

    def _drills_for(self, actor_id: str, entry_id: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for record in self.ledger.find("STAGE_DRILL"):
            payload = record["payload"]
            if payload.get("actor_id") == actor_id and payload.get("entry_id") == entry_id:
                out.append(record)
        for record in self.ledger.find("READ_THROUGH"):
            payload = record["payload"]
            if payload.get("actor_id") == actor_id and payload.get("entry_id") == entry_id:
                out.append(record)
        return out

    def validate_rehearsal_slip(
        self, slip_record_id: str, *, policy: str, actor_assignments: Dict[str, str]
    ) -> Dict[str, Any]:
        """凭公开练习单校验一场公开练习是否真能过台。

        ``actor_assignments`` 为 ``entry_id -> actor_id``。旧版删节政策只接受
        已公演原词；替词政策要求该演员在新版本上有合格的现场过台记录。
        """
        slip = self.ledger.require(slip_record_id)["payload"]
        if slip.get("kind") != "public_rehearsal_slip":
            raise StageError(f"{slip_record_id} 不是公开练习单记录")
        if policy not in {POLICY_DELETE, POLICY_SUBSTITUTE}:
            raise StageError(f"未知政策: {policy}")

        line_results: List[Dict[str, Any]] = []
        overall_ok = True
        for row in slip["included_entries"]:
            entry_id = row["entry_id"]
            actor_id = actor_assignments.get(entry_id)
            item: Dict[str, Any] = {
                "entry_id": entry_id,
                "title": row["title"],
                "category": row["category"],
                "assigned_actor": actor_id,
            }
            if actor_id is None:
                item.update(ok=False, reason="没有指派演员")
                overall_ok = False
                line_results.append(item)
                continue
            if self._actor_grant(actor_id, PERFORM_IN_PUBLIC) is None:
                item.update(ok=False, reason="演员无公开准演许可")
                overall_ok = False
                line_results.append(item)
                continue

            drills = self._drills_for(actor_id, entry_id)
            eligible_drills = [
                d
                for d in drills
                if d["payload"].get("provenance", {}).get("public_eligible")
            ]
            if policy == POLICY_DELETE:
                if row["category"] != STAGED_ORIGINAL:
                    item.update(
                        ok=False,
                        reason="删节政策只售票已公演原词；获准补记/替词不在售票承诺内",
                    )
                    overall_ok = False
                elif not eligible_drills:
                    item.update(ok=False, reason="演员没有该公演原词的实际台侧演练确认")
                    overall_ok = False
                else:
                    item.update(ok=True, reason="已公演原词且有合格演练，可按合约删节演出")
            else:  # POLICY_SUBSTITUTE
                if not eligible_drills:
                    item.update(ok=False, reason="替词政策须证明现场演员在新版本上实际过台")
                    overall_ok = False
                elif row["category"] == ARCHIVE_ONLY_WORK_PAGE:
                    item.update(ok=False, reason="私有工作页不能作为替词版本")
                    overall_ok = False
                else:
                    item.update(ok=True, reason="新版本上有合格现场过台记录，可播新词")
            line_results.append(item)

        payload = {
            "kind": "rehearsal_slip_validation",
            "slip_record_id": slip_record_id,
            "policy": policy,
            "actor_assignments": actor_assignments,
            "line_results": line_results,
            "overall_ok": overall_ok,
            "intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("SLIP_VALIDATION", payload, actor=self.manager_id)
        return {"record": record, "validation": payload}

    # ------------------------------------------------------------------
    # 开场回执：实际所演、所用版本、删段与另一位演员的任务
    # ------------------------------------------------------------------

    def open_show_receipt(
        self,
        *,
        show_id: str,
        order_ref: str,
        policy: str,
        performance: Dict[str, str],
        deferred_tasks: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """出具开场回执。

        ``performance`` 为 ``entry_id -> 处置``，处置取 PLAYED_* / SEGMENT_DELETED，
        并以 ``"<entry_id>::actor"`` 键给出实际登台演员。
        """
        if policy not in {POLICY_DELETE, POLICY_SUBSTITUTE}:
            raise StageError(f"未知政策: {policy}")
        actors = {
            key[: -len("::actor")]: value
            for key, value in performance.items()
            if key.endswith("::actor")
        }
        dispositions = {
            key: value for key, value in performance.items() if not key.endswith("::actor")
        }

        lines: List[Dict[str, Any]] = []
        for entry_id, disposition in dispositions.items():
            if disposition not in OPENING_DISPOSITIONS:
                raise StageError(f"未知开场处置 {disposition}（{entry_id}）")
            actor_id = actors.get(entry_id)
            item = {
                "entry_id": entry_id,
                "disposition": disposition,
                "actor_id": actor_id,
            }
            if disposition == SEGMENT_DELETED:
                item["note"] = "按观众合约以既有版删去该段"
            elif actor_id is not None:
                if self._actor_grant(actor_id, PERFORM_IN_PUBLIC) is None:
                    raise StageError(f"开场回执拒绝：{actor_id} 无 {entry_id} 的公开准演许可")
                eligible = [
                    d
                    for d in self._drills_for(actor_id, entry_id)
                    if d["payload"].get("provenance", {}).get("public_eligible")
                ]
                if not eligible:
                    raise StageError(
                        f"开场回执拒绝：{actor_id} 未在 {entry_id} 的实际演出版本上合格过台"
                    )
                item["based_on_drill_record_ids"] = [d["id"] for d in eligible]
            lines.append(item)

        payload = {
            "kind": "opening_receipt",
            "show_id": show_id,
            "order_ref": order_ref,
            "policy": policy,
            "lines": lines,
            "deferred_tasks": deferred_tasks or [],
            "intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("OPENING_RECEIPT", payload, actor=self.manager_id)
        return record

    def lookup_by_order(self, order_ref: str) -> Dict[str, Any]:
        """凭原订单查开场时由谁演、用哪版/是否删段、另一位演员任务去向。"""
        for record in reversed(self.ledger.find("OPENING_RECEIPT")):
            if record["payload"].get("order_ref") == order_ref:
                return record
        raise StageError(f"查无订单 {order_ref} 的开场回执")

    # ------------------------------------------------------------------
    # 演后审计：试读若对应早前同名私有排练，只能留缺证记录
    # ------------------------------------------------------------------

    def audit_read_through(self, read_through_record_id: str) -> Dict[str, Any]:
        record = self.ledger.require(read_through_record_id)
        if record["type"] != "READ_THROUGH":
            raise StageError(f"{read_through_record_id} 不是试读记录")
        provenance = record["payload"]["provenance"]
        if provenance.get("public_eligible"):
            status = "READ_THROUGH_SUPPORTED_BY_PUBLIC_EVIDENCE"
            finding = "试读来源为本卷获准出处，可作为公开过台证据"
            auto_cleared = True
        else:
            status = "EVIDENCE_GAP_PRIVATE_REHEARSAL_NOT_PUBLIC"
            finding = (
                "试读对应的是早前同名私有排练/未绑定外卷材料；只留缺证记录，"
                "原试读不得自动证成可公演"
            )
            auto_cleared = False
        payload = {
            "kind": "read_through_audit",
            "read_through_record_id": read_through_record_id,
            "actor_id": record["payload"]["actor_id"],
            "entry_id": record["payload"]["entry_id"],
            "source_status": provenance.get("status"),
            "status": status,
            "finding": finding,
            "auto_cleared_for_public": auto_cleared,
            "intake_record_id": self.review.intake_record["id"],
        }
        audit = self.ledger.append("READ_THROUGH_AUDIT", payload, actor=self.manager_id)
        return {"audit_record": audit, "audit": payload}
