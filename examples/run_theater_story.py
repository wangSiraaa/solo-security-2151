#!/usr/bin/env python3
"""剧团叙事端到端示例。

对应题面两条主线：

1. 周末场：旧档两份署名都对，编校席凭接盘证据出跨场差异表；舞台席处理
   “沿用公演版删节”与“采纳获准替词重新过台”两种预约，实际占用唯一一次
   现场试读，产出观众可读练习单与开场回执，并证明别班同名保密排练不能
   自动证成可公演。
2. 老师的公开合成剧本：一段来源被置为原卷私有工作页时编校材料必须撤段；
   恢复获准出处后，单撤本场演员准演许可，已有版本证据仍不能替他开场。

运行：python3 examples/run_theater_story.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forensic_desk import IntakeDesk, ReviewDesk, make_tree_writable  # noqa: E402
from forensic_desk.authz import WRITE_WORK_COPY  # noqa: E402
from forensic_desk.theater import EditorialDesk, StageDesk, write_theater_fixtures  # noqa: E402
from forensic_desk.theater.permissions import (  # noqa: E402
    PERFORM_IN_PUBLIC,
    PUBLISH_EDITORIAL_MATERIAL,
    REHEARSE_ON_STAGE,
)
from forensic_desk.theater.stage import (  # noqa: E402
    PLAYED_SUBSTITUTE,
    POLICY_DELETE,
    POLICY_SUBSTITUTE,
    SEGMENT_DELETED,
)


def line(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def show(label: str, value: object) -> None:
    print(f"{label}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")


def main() -> int:
    run_root = ROOT / "runs" / "theater"
    if run_root.exists():
        make_tree_writable(run_root)
        shutil.rmtree(run_root)
    disks = write_theater_fixtures(run_root / "disks")

    # ------------------------------------------------------------------
    line("主线一·1 受理周末场与路演班两个卷（COW，卷留委托方）")
    weekend_case = run_root / "cases" / "weekend"
    IntakeDesk(weekend_case).receive(
        disks["weekend_show"],
        case_id="WEEKEND-SHOW",
        source="鸿云小剧团合成剧本盘",
        generation="G1 接盘快照",
        signed_by="保全员；委托人签署唯一交接书",
        collection_mode="custodian_cow",
        readable_blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK010", "BLK020", "BLK021", "BLK030"],
        page_ranges=["P010", "P020", "P022", "P030"],
    )
    road_case = run_root / "cases" / "road"
    IntakeDesk(road_case).receive(
        disks["road_troupe"],
        case_id="ROAD-TROUPE",
        source="路演班剧本盘",
        generation="G1 接盘快照",
        signed_by="保全员；路演班委托人",
        collection_mode="custodian_cow",
        readable_blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK101"],
        page_ranges=["P101"],
    )
    IntakeDesk(weekend_case).amend_authorization(
        target_investigator="editor-a",
        authorized_by="保全员",
        reason="编校席出具跨场差异表与公开练习单",
        add_permissions=[PUBLISH_EDITORIAL_MATERIAL],
    )

    line("主线一·2 编校席跨场差异表（已公演原词/获准补记替词/只留馆工作页）")
    editorial = EditorialDesk(weekend_case, "editor-a")
    diff = editorial.build_diff_table()
    for row in diff["diff_table"]["rows"]:
        print(f"  {row['entry_id']:>5} {row['title']:<18} {row['generation']:<8} "
              f"{row['category_label']}（{row['category']}）")

    line("主线一·3 舞台席授权演员，登记台侧演练")
    stage = StageDesk(weekend_case, "stage-mgr")
    lead, understudy = "actor-lead", "actor-understudy"
    for actor, why in ((lead, "原班"), (understudy, "替补")):
        stage.grant_actor_permission(actor, REHEARSE_ON_STAGE, authorized_by="剧团", reason=f"{why}排练资格")
        stage.grant_actor_permission(actor, PERFORM_IN_PUBLIC, authorized_by="剧团", reason=f"{why}准演")
    stage.register_drill(lead, "T002", note="原班只排过公演原词 G1")
    stage.register_drill(lead, "T001")
    stage.register_drill(understudy, "T003")

    line("主线一·4 别班同名保密排练：未绑定先被挡，绑定后仍是私有工作页")
    IntakeDesk(road_case).amend_authorization(
        target_investigator="road-private",
        authorized_by="保全员",
        reason="路演班保密排练",
        add_permissions=[WRITE_WORK_COPY],
    )
    road = ReviewDesk(road_case, "road-private")
    road.open_legacy()
    road.write_line("T002", "巷口重逢.txt", block_id="BLKPRIV", pages=["P999"])
    unbound = stage.register_drill(understudy, "T002", external_case_dir=str(road_case))
    show("未绑定外卷的同名排练", unbound["payload"]["provenance"]["status"])
    stage.bind_external_case(road_case, label="路演班卷", external_investigator_id="road-private")
    misread = stage.occupy_read_through("SLOT-误用外卷", understudy, "T002", external_case_dir=str(road_case))
    show("绑定后该来源仍不可公开", misread["record"]["payload"]["provenance"]["status"])

    line("主线一·5 唯一一次现场试读：替补实际占用，重复占用被拒")
    first = stage.occupy_read_through("SLOT-周末-唯一试读", understudy, "T002B", note="替补在 G2 新词上过台")
    show("首次占用被接受", not first["refused"])
    again = stage.occupy_read_through("SLOT-周末-唯一试读", lead, "T002B")
    show("重复占用被拒绝", again["refused"])

    line("主线一·6 观众可读的公开练习单与两种政策校验")
    slip = editorial.build_public_rehearsal_slip()
    print("  入单条目:", [r["entry_id"] for r in slip["slip"]["included_entries"]])
    print("  排除条目:", [(r["entry_id"], r["exclusion_reason"]) for r in slip["slip"]["excluded_entries"]])
    assign = {"T001": lead, "T002": lead, "T002B": understudy, "T003": understudy}
    sub_check = stage.validate_rehearsal_slip(slip["record"]["id"], policy=POLICY_SUBSTITUTE, actor_assignments=assign)
    del_check = stage.validate_rehearsal_slip(slip["record"]["id"], policy=POLICY_DELETE, actor_assignments=assign)
    show("替词政策能否过台", sub_check["validation"]["overall_ok"])
    t002b = next(x for x in del_check["validation"]["line_results"] if x["entry_id"] == "T002B")
    show("删节政策下替词条目", t002b["ok"])

    line("主线一·7 开场回执：替补演新词、原词段按合约删去、原班转后场")
    receipt = stage.open_show_receipt(
        show_id="SHOW-周末场",
        order_ref="ORDER-周末-001",
        policy=POLICY_SUBSTITUTE,
        performance={"T002B": PLAYED_SUBSTITUTE, "T002B::actor": understudy, "T002": SEGMENT_DELETED},
        deferred_tasks=[{"actor_id": lead, "entry_id": "T002", "task": "改任后场提示，未在 G2 上过台"}],
    )
    looked = stage.lookup_by_order("ORDER-周末-001")
    for item in looked["payload"]["lines"]:
        print(" ", item)
    print("  暂缓/转岗任务:", looked["payload"]["deferred_tasks"])

    line("主线一·8 演后审计：私有同名排练只留缺证，不自动证成可公演")
    gap = stage.audit_read_through(misread["record"]["id"])
    ok = stage.audit_read_through(first["record"]["id"])
    show("误用外卷试读审计", gap["audit"]["status"])
    show("本卷获准试读审计", ok["audit"]["status"])

    # ------------------------------------------------------------------
    line("主线二·1 老师受理另一个公开合成剧本")
    class_case = run_root / "cases" / "classplay"
    IntakeDesk(class_case).receive(
        disks["public_class_play"],
        case_id="PUBLIC-CLASS-PLAY",
        source="公开教学合成剧本盘",
        generation="G1 接盘快照",
        signed_by="保全员；教学委托人",
        collection_mode="custodian_cow",
        readable_blocks=["DIRECTORY", "JOURNAL", "LAYOUT", "BLK201", "BLK202B", "BLK203"],
        page_ranges=["P201", "P204", "P203"],
    )
    IntakeDesk(class_case).amend_authorization(
        target_investigator="teacher-editor",
        authorized_by="保全员",
        reason="老师编校并在私有工作层试写",
        add_permissions=[PUBLISH_EDITORIAL_MATERIAL, WRITE_WORK_COPY],
    )
    teacher = ReviewDesk(class_case, "teacher-editor")
    teacher.open_legacy()
    teacher.write_line("C002", "课堂双人对白.txt", block_id="BLKPRIV", pages=["P999"])

    line("主线二·2 该段来源为私有工作页：编校材料撤段")
    class_editor = EditorialDesk(class_case, "teacher-editor")
    class_editor.build_diff_table(title="含私有工作页的差异表")
    class_editor.withdraw_segment("C002", reason="来源置为原卷私有工作页，许可不覆盖公开演出")
    slip_priv = class_editor.build_public_rehearsal_slip()
    print("  入单:", [r["entry_id"] for r in slip_priv["slip"]["included_entries"]])
    print("  撤下:", [(r["entry_id"], r["exclusion_reason"]) for r in slip_priv["slip"]["excluded_entries"]])

    line("主线二·3 恢复获准出处 C002B；撤学生准演，版本证据不能替他开场")
    class_editor.build_diff_table(title="恢复获准出处后的差异表")
    slip_ok = class_editor.build_public_rehearsal_slip()
    class_stage = StageDesk(class_case, "teacher-stage")
    student = "student-b"
    class_stage.grant_actor_permission(student, REHEARSE_ON_STAGE, authorized_by="老师", reason="课堂排练")
    class_stage.grant_actor_permission(student, PERFORM_IN_PUBLIC, authorized_by="老师", reason="课堂准演")
    class_stage.register_drill(student, "C002B", note="在获准替词版本上过台")
    class_stage.revoke_actor_permission(student, PERFORM_IN_PUBLIC, authorized_by="老师", reason="本场撤准演")
    verdict = class_stage.validate_rehearsal_slip(
        slip_ok["record"]["id"], policy=POLICY_SUBSTITUTE, actor_assignments={"C002B": student}
    )
    line_item = next(x for x in verdict["validation"]["line_results"] if x["entry_id"] == "C002B")
    show("撤准演后校验", line_item["reason"])

    line("台账完整性")
    show("周末场哈希链", StageDesk(weekend_case, "stage-mgr").ledger.verify_chain())
    show("课堂场哈希链", class_stage.ledger.verify_chain())
    print("\n全部产物位于", run_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
