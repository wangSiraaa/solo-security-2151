"""编校席：跨场差异表与可公开练习单。

编校席不另造证据，而是逐条调用阅卷台 :class:`~forensic_desk.review.ReviewDesk`
取出来源分类，再按剧团域三分类标注：

- ``STAGED_ORIGINAL``：已公演原词（物理目录接盘行，或已签认的公演版本）；
- ``APPROVED_AMENDMENT``：已获准的补记/替词（日志重放可解释且许可到位）；
- ``ARCHIVE_ONLY_WORK_PAGE``：只留馆的未公开工作页（私有 COW 工作产品），
  不得进入公开练习单。

所有结论与撤回动作都追加到同一只追加、哈希链台账，旧结论不被覆盖。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..ledger import Ledger
from ..review import ReviewDesk
from .permissions import PUBLISH_EDITORIAL_MATERIAL

# 剧团域三分类（对外标签同时给中文说明）。
STAGED_ORIGINAL = "STAGED_ORIGINAL"
APPROVED_AMENDMENT = "APPROVED_AMENDMENT"
ARCHIVE_ONLY_WORK_PAGE = "ARCHIVE_ONLY_WORK_PAGE"

CATEGORY_LABEL = {
    STAGED_ORIGINAL: "已公演原词",
    APPROVED_AMENDMENT: "已获准的补记/替词",
    ARCHIVE_ONLY_WORK_PAGE: "只留馆的未公开工作页",
}

# 阅卷台结论状态 -> 剧团域三分类。
_STATUS_TO_CATEGORY = {
    "PHYSICAL_PRESENT_AT_INTAKE": STAGED_ORIGINAL,
    "REPLAYED_PRESENT": APPROVED_AMENDMENT,
    "INVESTIGATOR_WORK_PRODUCT": ARCHIVE_ONLY_WORK_PAGE,
    "INVESTIGATOR_FIRST_WRITE_PROVENANCED": ARCHIVE_ONLY_WORK_PAGE,
}


class EditorialError(RuntimeError):
    pass


class EditorialDesk:
    def __init__(self, case_dir: str | Path, editor_id: str):
        self.case_dir = Path(case_dir)
        self.editor_id = editor_id
        self.ledger = Ledger(self.case_dir)
        self.review = ReviewDesk(case_dir, editor_id)
        self.notes_path = self.case_dir / "vault" / "stage_notes.json"

    # ------------------------------------------------------------------
    # 授权辅助
    # ------------------------------------------------------------------

    def _theater_permissions(self) -> set[str]:
        grant = self.review.grant
        granted: set[str] = set()
        for record in self.ledger.find("AUTHORIZATION_AMENDMENT"):
            payload = record.get("payload", {})
            target = payload.get("target_investigator", "*")
            if target not in {"*", self.editor_id}:
                continue
            granted.update(payload.get("add_permissions", []))
            for perm in payload.get("revoke_permissions", []):
                granted.discard(perm)
        # 交接书直接授予的权限也算数。
        granted.update(grant.permissions)
        return granted

    def _require_editorial_permission(self) -> None:
        if PUBLISH_EDITORIAL_MATERIAL not in self._theater_permissions():
            raise EditorialError(
                f"编校席 {self.editor_id} 缺少 {PUBLISH_EDITORIAL_MATERIAL} 授权，"
                "须由受理端追加 AUTHORIZATION_AMENDMENT"
            )

    # ------------------------------------------------------------------
    # 卷内说明（许可/卷代），只读取接盘清单内的物理文件
    # ------------------------------------------------------------------

    def stage_notes(self) -> Dict[str, Any]:
        if not self.notes_path.is_file():
            return {"lines": {}}
        return json.loads(self.notes_path.read_text(encoding="utf-8"))

    def _classify_status(self, status: str) -> str:
        try:
            return _STATUS_TO_CATEGORY[status]
        except KeyError as exc:  # pragma: no cover - 未知状态显式失败
            raise EditorialError(f"阅卷台返回了剧团域无法归类的状态: {status}") from exc

    # ------------------------------------------------------------------
    # 跨场差异表
    # ------------------------------------------------------------------

    def build_diff_table(self, *, title: str = "跨场差异表") -> Dict[str, Any]:
        """对卷内每段台词取一条来源结论，产出跨场差异表并入台账。"""
        self._require_editorial_permission()
        notes = self.stage_notes()
        line_notes: Dict[str, Dict[str, Any]] = notes.get("lines", {})

        rows: List[Dict[str, Any]] = []
        # 以卷内说明登记的条目为准，逐条向阅卷台求证；同名台词各自成行。
        for entry_id, note in sorted(line_notes.items()):
            name = note.get("title")
            response = self.review.request_entry(entry_id=entry_id, name=name)
            conclusion = response["conclusion"]
            status = conclusion["payload"]["status"]
            if status == "ABSENT_IN_AUTHORIZED_SCOPE":
                raise EditorialError(
                    f"条目 {entry_id}（{name}）在授权范围内缺证，不能编入差异表"
                )
            if status == "AUTHORIZATION_REQUIRED":
                raise EditorialError(
                    f"条目 {entry_id}（{name}）授权不足："
                    f"{conclusion['payload']['result'].get('reason')}"
                )
            category = self._classify_status(status)
            rows.append(
                {
                    "entry_id": entry_id,
                    "title": name,
                    "generation": note.get("generation"),
                    "license": note.get("license"),
                    "category": category,
                    "category_label": CATEGORY_LABEL[category],
                    "review_status": status,
                    "conclusion_record_id": conclusion["id"],
                    "staged_before": bool(note.get("staged")),
                    "substitute_for": note.get("substitute_for"),
                    "evidence_refs": conclusion["payload"].get("evidence_refs", []),
                }
            )

        payload = {
            "kind": "cross_scene_diff_table",
            "title": title,
            "troupe": notes.get("troupe"),
            "editor_id": self.editor_id,
            "intake_record_id": self.review.intake_record["id"],
            "rows": rows,
            "withdrawal_record_ids": [
                r["id"] for r in self.ledger.find("EDITORIAL_WITHDRAWAL")
            ],
        }
        record = self.ledger.append("EDITORIAL_DIFF_TABLE", payload, actor=self.editor_id)
        return {"record": record, "diff_table": payload}

    # ------------------------------------------------------------------
    # 撤段：来源变为私有工作页 / 许可撤回
    # ------------------------------------------------------------------

    def withdraw_segment(
        self,
        entry_id: str,
        *,
        reason: str,
        replacement_source_entry_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """把一段从公开编校材料撤下；旧差异表结论保留，只追加撤回记录。"""
        self._require_editorial_permission()
        notes = self.stage_notes()
        line_notes: Dict[str, Dict[str, Any]] = notes.get("lines", {})
        if entry_id not in line_notes:
            raise EditorialError(f"卷内没有条目 {entry_id}，无可撤段落")

        payload = {
            "kind": "segment_withdrawal",
            "entry_id": entry_id,
            "title": line_notes[entry_id].get("title"),
            "editor_id": self.editor_id,
            "reason": reason,
            "withdrawn_from_public_material": True,
            "replacement_source_entry_id": replacement_source_entry_id,
            "intake_record_id": self.review.intake_record["id"],
        }
        record = self.ledger.append("EDITORIAL_WITHDRAWAL", payload, actor=self.editor_id)
        return record

    def withdrawn_entry_ids(self) -> List[str]:
        ids: List[str] = []
        for record in self.ledger.find("EDITORIAL_WITHDRAWAL"):
            ids.append(record["payload"]["entry_id"])
        return ids

    # ------------------------------------------------------------------
    # 公开练习单：只含可公开段，并显式标出被撤/只留馆段
    # ------------------------------------------------------------------

    def build_public_rehearsal_slip(self, *, diff_table_record_id: Optional[str] = None) -> Dict[str, Any]:
        """凭差异表排一份真能过台的公开练习单。"""
        self._require_editorial_permission()
        source_diff_id = diff_table_record_id or self._latest_diff_table_id()
        if source_diff_id is None:
            raise EditorialError("尚无跨场差异表，无法排练习单")
        diff = self.ledger.require(source_diff_id)["payload"]
        withdrawn = set(self.withdrawn_entry_ids())

        included: List[Dict[str, Any]] = []
        excluded: List[Dict[str, Any]] = []
        for row in diff["rows"]:
            entry_id = row["entry_id"]
            if entry_id in withdrawn:
                excluded.append({**row, "exclusion_reason": "编校席已撤段（来源/许可不再可公开）"})
            elif row["category"] == ARCHIVE_ONLY_WORK_PAGE:
                excluded.append({**row, "exclusion_reason": "只留馆的未公开工作页，不得进公开练习单"})
            else:
                included.append(row)

        payload = {
            "kind": "public_rehearsal_slip",
            "editor_id": self.editor_id,
            "source_diff_table_record_id": source_diff_id,
            "intake_record_id": self.review.intake_record["id"],
            "included_entries": included,
            "excluded_entries": excluded,
            "audience_readable": True,
        }
        record = self.ledger.append("PUBLIC_REHEARSAL_SLIP", payload, actor=self.editor_id)
        return {"record": record, "slip": payload}

    def _latest_diff_table_id(self) -> Optional[str]:
        records = self.ledger.find("EDITORIAL_DIFF_TABLE")
        return records[-1]["id"] if records else None

    def _latest_diff_table(self, record_id: Optional[str] = None) -> Dict[str, Any]:
        if record_id is not None:
            return self.ledger.require(record_id)["payload"]
        records = self.ledger.find("EDITORIAL_DIFF_TABLE")
        if not records:
            raise EditorialError("尚无跨场差异表，无法排练习单")
        return records[-1]["payload"]
