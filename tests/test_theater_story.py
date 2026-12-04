"""剧团域端到端测试：跨场差异表、一次性试读、开场回执与撤权/撤段。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from forensic_desk import IntakeDesk, ReviewDesk, make_tree_writable
from forensic_desk.authz import WRITE_WORK_COPY
from forensic_desk.theater import EditorialDesk, StageDesk, write_theater_fixtures
from forensic_desk.theater.editorial import (
    APPROVED_AMENDMENT,
    ARCHIVE_ONLY_WORK_PAGE,
    STAGED_ORIGINAL,
)
from forensic_desk.theater.permissions import (
    PERFORM_IN_PUBLIC,
    PUBLISH_EDITORIAL_MATERIAL,
    REHEARSE_ON_STAGE,
)
from forensic_desk.theater.stage import (
    DRILL_PRIVATE_WORK,
    PLAYED_SUBSTITUTE,
    POLICY_DELETE,
    POLICY_SUBSTITUTE,
    SEGMENT_DELETED,
)


class TheaterStoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="theater-test-"))
        self.disks = write_theater_fixtures(self.tmp / "disks")
        self.cases = self.tmp / "cases"
        self.cases.mkdir()

    def tearDown(self) -> None:
        for child in self.cases.glob("*") if self.cases.exists() else []:
            make_tree_writable(child)
        make_tree_writable(self.tmp)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _intake_cow(self, name: str, disk_key: str, *, blocks, pages):
        case_dir = self.cases / name
        IntakeDesk(case_dir).receive(
            self.disks[disk_key],
            case_id=name.upper(),
            source=f"虚构剧本盘 {name}",
            generation="G1 接盘快照",
            signed_by="保全员；委托人签署唯一交接书",
            collection_mode="custodian_cow",
            readable_blocks=blocks,
            page_ranges=pages,
        )
        return case_dir

    # ------------------------------------------------------------------
    # 周末场：差异表 -> 演练/一次性试读 -> 两种政策 -> 开场回执 -> 演后审计
    # ------------------------------------------------------------------

    def test_weekend_show_full_run(self) -> None:
        case_dir = self._intake_cow(
            "weekend",
            "weekend_show",
            blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK010", "BLK020", "BLK021", "BLK030"],
            pages=["P010", "P020", "P022", "P030"],
        )
        road_case = self._intake_cow(
            "road",
            "road_troupe",
            blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK101"],
            pages=["P101"],
        )
        intake = IntakeDesk(case_dir)
        intake.amend_authorization(
            target_investigator="editor-a",
            authorized_by="保全员",
            reason="编校席出具差异表与公开练习单",
            add_permissions=[PUBLISH_EDITORIAL_MATERIAL],
        )

        # 1. 编校席跨场差异表：原词 / 获准补记替词 / 只留馆工作页 三类齐全。
        editorial = EditorialDesk(case_dir, "editor-a")
        diff = editorial.build_diff_table()
        categories = {row["entry_id"]: row["category"] for row in diff["diff_table"]["rows"]}
        self.assertEqual(categories["T001"], STAGED_ORIGINAL)
        self.assertEqual(categories["T002"], STAGED_ORIGINAL)
        # 同名台词“巷口重逢”在不同卷代各成一行，互不覆盖。
        self.assertEqual(categories["T002B"], APPROVED_AMENDMENT)
        self.assertEqual(categories["T003"], APPROVED_AMENDMENT)

        # 编校材料里必须保留版权许可与卷代。
        t002b = next(row for row in diff["diff_table"]["rows"] if row["entry_id"] == "T002B")
        self.assertEqual(t002b["generation"], "G2")
        self.assertEqual(t002b["license"], "周末场替词专项许可")

        # 2. 舞台席与演员授权。
        stage = StageDesk(case_dir, "stage-mgr")
        lead, understudy = "actor-lead", "actor-understudy"
        stage.grant_actor_permission(lead, REHEARSE_ON_STAGE, authorized_by="剧团", reason="原班排练")
        stage.grant_actor_permission(lead, PERFORM_IN_PUBLIC, authorized_by="剧团", reason="原班准演")
        stage.grant_actor_permission(understudy, REHEARSE_ON_STAGE, authorized_by="剧团", reason="替补排练")
        stage.grant_actor_permission(understudy, PERFORM_IN_PUBLIC, authorized_by="剧团", reason="替补准演")

        # 原班只在公演原词 T002（G1）上过台；其余公开段也补实际演练确认。
        self.assertTrue(stage.register_drill(lead, "T002", note="原班排过公演原词")["payload"]["provenance"]["public_eligible"])
        stage.register_drill(lead, "T001", note="原班排过独白")
        stage.register_drill(understudy, "T003", note="替补排过导演补记")

        # 3. 另一个班的同名保密排练：未绑定本卷接盘出处，不得进正式台本。
        # 先在路演班私有 COW 层造出同名保密排练。
        road_intake = IntakeDesk(road_case)
        road_intake.amend_authorization(
            target_investigator="road-private",
            authorized_by="保全员",
            reason="路演班保密排练写入",
            add_permissions=[WRITE_WORK_COPY],
        )
        road_desk = ReviewDesk(road_case, "road-private")
        road_desk.open_legacy()
        road_desk.write_line("T002", "巷口重逢.txt", block_id="BLKPRIV", pages=["P999"])

        foreign = stage.register_drill(
            understudy, "T002", external_case_dir=str(road_case), note="误用别班同名保密排练"
        )
        self.assertEqual(
            foreign["payload"]["provenance"]["status"],
            "UNBOUND_EXTERNAL_PRIVATE_REHEARSAL",
        )
        self.assertEqual(foreign["payload"]["provenance"]["drill_class"], DRILL_PRIVATE_WORK)
        self.assertFalse(foreign["payload"]["public_eligible"])

        # 即使显式绑定外卷并指定其调查员身份，其私有 COW 工作产品仍不能证成本场可公演。
        stage.bind_external_case(road_case, label="路演班卷", external_investigator_id="road-private")
        foreign_through = stage.occupy_read_through(
            "SLOT-误用外卷", understudy, "T002",
            external_case_dir=str(road_case), note="占用一次试读但来源是别班私有排练",
        )
        self.assertFalse(foreign_through["refused"])
        self.assertFalse(foreign_through["record"]["payload"]["provenance"]["public_eligible"])
        self.assertEqual(
            foreign_through["record"]["payload"]["provenance"]["status"],
            "INVESTIGATOR_WORK_PRODUCT",
        )

        # 4. 新稿出来后只够一次现场试读：经办人实际占用，重复占用被拒。
        first = stage.occupy_read_through("SLOT-周末-唯一试读", understudy, "T002B", note="替补现场试读新词")
        self.assertFalse(first["refused"])
        self.assertTrue(first["record"]["payload"]["provenance"]["public_eligible"])
        again = stage.occupy_read_through("SLOT-周末-唯一试读", lead, "T002B")
        self.assertTrue(again["refused"])
        self.assertEqual(again["record"]["id"], first["record"]["id"])

        # 5. 公开练习单：获准段可入单；只留馆工作页若出现必须排除。
        slip = editorial.build_public_rehearsal_slip()
        included_ids = {row["entry_id"] for row in slip["slip"]["included_entries"]}
        self.assertIn("T002B", included_ids)
        self.assertIn("T001", included_ids)

        # 6. 两种政策：删节政策不能拿替词；替词政策须有新版本现场过台。
        substitute_ok = stage.validate_rehearsal_slip(
            slip["record"]["id"],
            policy=POLICY_SUBSTITUTE,
            actor_assignments={"T001": lead, "T002": lead, "T002B": understudy, "T003": understudy},
        )
        self.assertTrue(substitute_ok["validation"]["overall_ok"])

        # 原班没有在新版本 T002B 上过台：替词政策下不能由他播新词。
        lead_new_version = stage.validate_rehearsal_slip(
            slip["record"]["id"],
            policy=POLICY_SUBSTITUTE,
            actor_assignments={"T002B": lead},
        )
        self.assertFalse(lead_new_version["validation"]["overall_ok"])

        # 删节政策：替词条目不在售票承诺内，该段不能按替词内容过台。
        delete_check = stage.validate_rehearsal_slip(
            slip["record"]["id"],
            policy=POLICY_DELETE,
            actor_assignments={"T001": lead, "T002": lead, "T002B": understudy, "T003": understudy},
        )
        t002b_line = next(
            item for item in delete_check["validation"]["line_results"] if item["entry_id"] == "T002B"
        )
        self.assertFalse(t002b_line["ok"])

        # 7. 开场回执：替补演新词，原班改任后场提示；凭原订单可回查。
        receipt = stage.open_show_receipt(
            show_id="SHOW-周末场",
            order_ref="ORDER-周末-001",
            policy=POLICY_SUBSTITUTE,
            performance={
                "T002B": PLAYED_SUBSTITUTE,
                "T002B::actor": understudy,
                "T002": SEGMENT_DELETED,
            },
            deferred_tasks=[
                {"actor_id": lead, "entry_id": "T002", "task": "改任后场提示；其 G1 原词演练保留，未在 G2 上过台"}
            ],
        )
        looked = stage.lookup_by_order("ORDER-周末-001")
        self.assertEqual(looked["id"], receipt["id"])
        played = next(line for line in looked["payload"]["lines"] if line["entry_id"] == "T002B")
        self.assertEqual(played["actor_id"], understudy)
        self.assertEqual(played["disposition"], PLAYED_SUBSTITUTE)
        deleted = next(line for line in looked["payload"]["lines"] if line["entry_id"] == "T002")
        self.assertEqual(deleted["disposition"], SEGMENT_DELETED)
        self.assertEqual(looked["payload"]["deferred_tasks"][0]["actor_id"], lead)

        # 无准演许可的演员不能开出回执。
        with self.assertRaises(Exception):
            stage.open_show_receipt(
                show_id="SHOW-X",
                order_ref="ORDER-X",
                policy=POLICY_SUBSTITUTE,
                performance={"T002B": PLAYED_SUBSTITUTE, "T002B::actor": "actor-stranger"},
            )

        # 8. 演后审计：别班同名私有排练只留缺证，不自动证成可公演。
        audit_foreign = stage.audit_read_through(foreign_through["record"]["id"])
        self.assertFalse(audit_foreign["audit"]["auto_cleared_for_public"])
        self.assertEqual(
            audit_foreign["audit"]["status"], "EVIDENCE_GAP_PRIVATE_REHEARSAL_NOT_PUBLIC"
        )
        audit_ok = stage.audit_read_through(first["record"]["id"])
        self.assertTrue(audit_ok["audit"]["auto_cleared_for_public"])

        self.assertTrue(stage.ledger.verify_chain()["ok"])

    # ------------------------------------------------------------------
    # 老师的公开合成剧本：私有工作页撤段；撤演员许可后版本证据不能替他开场
    # ------------------------------------------------------------------

    def test_class_play_withdrawal_and_revoked_performer(self) -> None:
        case_dir = self._intake_cow(
            "classplay",
            "public_class_play",
            blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK201", "BLK202B", "BLK203"],
            pages=["P201", "P204", "P203"],
        )
        intake = IntakeDesk(case_dir)
        intake.amend_authorization(
            target_investigator="teacher-editor",
            authorized_by="保全员",
            reason="老师编校公开练习单",
            add_permissions=[PUBLISH_EDITORIAL_MATERIAL, WRITE_WORK_COPY],
        )

        # 老师把本场用的 C002 置为原卷私有工作页（只留馆，未公开）。
        teacher = ReviewDesk(case_dir, "teacher-editor")
        teacher.open_legacy()
        teacher.write_line("C002", "课堂双人对白.txt", block_id="BLKPRIV", pages=["P999"])

        editorial = EditorialDesk(case_dir, "teacher-editor")
        diff_before = editorial.build_diff_table(title="含私有工作页的差异表")
        cats = {row["entry_id"]: row["category"] for row in diff_before["diff_table"]["rows"]}
        self.assertEqual(cats["C002"], ARCHIVE_ONLY_WORK_PAGE)
        self.assertEqual(cats["C002B"], APPROVED_AMENDMENT)

        # 来源是私有工作页：编校材料必须撤掉那段。
        editorial.withdraw_segment("C002", reason="该段来源置为原卷私有工作页，许可不覆盖公开演出")
        slip = editorial.build_public_rehearsal_slip()
        self.assertNotIn("C002", {row["entry_id"] for row in slip["slip"]["included_entries"]})
        excluded = next(row for row in slip["slip"]["excluded_entries"] if row["entry_id"] == "C002")
        self.assertIn("撤段", excluded["exclusion_reason"])

        # 恢复已获准出处 C002B：重新出差异表，该段以获准补记身份回到可公开材料。
        diff_after = editorial.build_diff_table(title="恢复获准出处后的差异表")
        cats_after = {row["entry_id"]: row["category"] for row in diff_after["diff_table"]["rows"]}
        self.assertEqual(cats_after["C002B"], APPROVED_AMENDMENT)
        slip2 = editorial.build_public_rehearsal_slip()
        self.assertIn("C002B", {row["entry_id"] for row in slip2["slip"]["included_entries"]})

        # 演员拿到准演并在获准版本上过台，正常可开演。
        stage = StageDesk(case_dir, "teacher-stage")
        student = "student-b"
        stage.grant_actor_permission(student, REHEARSE_ON_STAGE, authorized_by="老师", reason="课堂排练")
        stage.grant_actor_permission(student, PERFORM_IN_PUBLIC, authorized_by="老师", reason="课堂准演")
        drill = stage.register_drill(student, "C002B", note="在获准替词版本上过台")
        self.assertTrue(drill["payload"]["provenance"]["public_eligible"])

        # 单撤本场演员的准演许可：已有版本证据仍不能替他开场。
        stage.revoke_actor_permission(student, PERFORM_IN_PUBLIC, authorized_by="老师", reason="本场撤准演")
        self.assertIsNone(stage._actor_grant(student, PERFORM_IN_PUBLIC))
        validation = stage.validate_rehearsal_slip(
            slip2["record"]["id"], policy=POLICY_SUBSTITUTE, actor_assignments={"C002B": student}
        )
        self.assertFalse(validation["validation"]["overall_ok"])
        c002b_line = next(
            item for item in validation["validation"]["line_results"] if item["entry_id"] == "C002B"
        )
        self.assertEqual(c002b_line["reason"], "演员无公开准演许可")

        with self.assertRaises(Exception):
            stage.open_show_receipt(
                show_id="SHOW-课堂",
                order_ref="ORDER-课堂-001",
                policy=POLICY_SUBSTITUTE,
                performance={"C002B": PLAYED_SUBSTITUTE, "C002B::actor": student},
            )

        # 旧撤段结论仍在台账中且哈希链完好（结论只追加不覆盖）。
        withdrawals = stage.ledger.find("EDITORIAL_WITHDRAWAL")
        self.assertTrue(any(w["payload"]["entry_id"] == "C002" for w in withdrawals))
        self.assertTrue(stage.ledger.verify_chain()["ok"])


if __name__ == "__main__":
    unittest.main()
